"""
ClearSpend — Login Google (OAuth 2.0 / OpenID Connect) tanpa library tambahan.

Alur:
1. /auth/google/login     -> diarahkan ke halaman login Google
2. /auth/google/callback  -> Google mengirim `code`, ditukar jadi profil (nama, email, foto)
3. Profil disimpan di tabel `users`, lalu sesi disimpan di cookie yang ditandatangani (HMAC)

Kalau GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET belum diisi di file `.env`,
aplikasi tetap berjalan dalam "mode tamu" (tanpa login).
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from sqlalchemy.orm import Session

from models import GUEST_SUB, User

BASE_DIR = Path(__file__).resolve().parent
SESSION_COOKIE = "cs_session"
STATE_COOKIE = "cs_oauth_state"
SESSION_DAYS = 30

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


# ---------------------------------------------------------------------------
# Konfigurasi dari file .env (tanpa library tambahan)
# ---------------------------------------------------------------------------
def load_env(path: Path = BASE_DIR / ".env") -> None:
    """Baca file .env (format KEY=VALUE) ke environment, jika ada."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()


def google_client_id() -> str:
    return os.environ.get("GOOGLE_CLIENT_ID", "").strip()


def google_client_secret() -> str:
    return os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()


def google_configured() -> bool:
    return bool(google_client_id() and google_client_secret())


def _secret_key() -> bytes:
    """Kunci untuk menandatangani cookie. Dari .env, atau dibuat otomatis sekali."""
    key = os.environ.get("SECRET_KEY", "").strip()
    if key:
        return key.encode()
    key_file = BASE_DIR / ".secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32), encoding="utf-8")
    return key_file.read_text(encoding="utf-8").strip().encode()


# ---------------------------------------------------------------------------
# Cookie sesi yang ditandatangani
# ---------------------------------------------------------------------------
def sign(payload: dict) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(_secret_key(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def unsign(token: str):
    """Kembalikan payload jika tanda tangan valid & belum kedaluwarsa, selain itu None."""
    if not token or "." not in token:
        return None
    body, sig = token.rsplit(".", 1)
    expected = hmac.new(_secret_key(), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, json.JSONDecodeError):
        return None
    if payload.get("exp", 0) < dt.datetime.now().timestamp():
        return None
    return payload


def make_session_token(user_id: int) -> str:
    exp = (dt.datetime.now() + dt.timedelta(days=SESSION_DAYS)).timestamp()
    return sign({"uid": user_id, "exp": exp})


# ---------------------------------------------------------------------------
# Akun aktif
# ---------------------------------------------------------------------------
def get_or_create_guest(db: Session) -> User:
    guest = db.query(User).filter(User.google_sub == GUEST_SUB).first()
    if guest is None:
        guest = User(google_sub=GUEST_SUB, name="Tamu")
        db.add(guest)
        db.commit()
        db.refresh(guest)
    return guest


def user_from_request(request, db: Session) -> User:
    """Akun yang sedang login (dari cookie). Jika tidak ada -> akun tamu."""
    payload = unsign(request.cookies.get(SESSION_COOKIE, ""))
    if payload:
        user = db.get(User, int(payload.get("uid", 0)))
        if user is not None:
            return user
    return get_or_create_guest(db)


def user_to_dict(user: User) -> dict:
    is_guest = user.google_sub == GUEST_SUB
    return {
        "id": user.id,
        "logged_in": not is_guest,
        "name": user.name or ("Tamu" if is_guest else "Pengguna"),
        "email": user.email,
        "picture": user.picture,
        "google_configured": google_configured(),
    }


# ---------------------------------------------------------------------------
# OAuth Google
# ---------------------------------------------------------------------------
def redirect_uri(request) -> str:
    """URL callback. Bisa di-override lewat GOOGLE_REDIRECT_URI di .env."""
    custom = os.environ.get("GOOGLE_REDIRECT_URI", "").strip()
    if custom:
        return custom
    return str(request.base_url).rstrip("/") + "/auth/google/callback"


def build_login_url(request, state: str) -> str:
    params = {
        "client_id": google_client_id(),
        "redirect_uri": redirect_uri(request),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
        "access_type": "online",
    }
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


def _http_json(url: str, data: dict = None, headers: dict = None, timeout: int = 15) -> dict:
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="ignore")[:300]
        raise RuntimeError(f"Google menolak permintaan ({exc.code}): {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Tidak bisa terhubung ke Google: {exc.reason}") from exc


def exchange_code_for_profile(request, code: str) -> dict:
    """Tukar authorization code -> access token -> profil Google (sub, email, name, picture)."""
    token = _http_json(GOOGLE_TOKEN_URL, data={
        "code": code,
        "client_id": google_client_id(),
        "client_secret": google_client_secret(),
        "redirect_uri": redirect_uri(request),
        "grant_type": "authorization_code",
    })
    access_token = token.get("access_token")
    if not access_token:
        raise RuntimeError("Token Google tidak diterima.")
    profile = _http_json(GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
    if not profile.get("sub"):
        raise RuntimeError("Profil Google tidak lengkap.")
    return profile


def upsert_google_user(db: Session, profile: dict):
    """Simpan/perbarui akun. Return (user, is_first_google_account)."""
    first_google = db.query(User).filter(User.google_sub != GUEST_SUB).first() is None
    user = db.query(User).filter(User.google_sub == profile["sub"]).first()
    if user is None:
        user = User(google_sub=profile["sub"])
        db.add(user)
    else:
        first_google = False
    user.email = profile.get("email")
    user.name = profile.get("name") or profile.get("email")
    user.picture = profile.get("picture")
    user.last_login = dt.datetime.now()
    db.commit()
    db.refresh(user)
    return user, first_google
