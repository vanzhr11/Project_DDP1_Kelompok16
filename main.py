"""
ClearSpend — Personal Finance Web App untuk Mahasiswa.

Jalankan:  uvicorn main:app --reload
Buka:      http://127.0.0.1:8000
"""
import datetime as dt
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import auth
import utils
from database import Base, SessionLocal, engine, get_db
from models import Bill, Preset, Transaction, User

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.filters["rupiah"] = utils.format_rupiah


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Buat tabel, migrasi kolom baru, siapkan akun tamu + pengaturan default
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        utils.seed_database(db)
    finally:
        db.close()
    yield


app = FastAPI(title="ClearSpend", version="2.0.0", lifespan=lifespan)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Akun yang sedang login (Google) atau akun tamu."""
    return auth.user_from_request(request, db)


def _owned(db: Session, model, obj_id: int, user: User, label: str):
    """Ambil data milik akun aktif; akun lain tidak boleh mengakses."""
    obj = db.get(model, obj_id)
    if obj is None or obj.user_id != user.id:
        raise HTTPException(status_code=404, detail=f"{label} tidak ditemukan")
    return obj


# ---------------------------------------------------------------------------
# Halaman (Jinja2)
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def landing(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return templates.TemplateResponse(request, "landing.html", {"page": "landing", "me": auth.user_to_dict(user)})


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    settings = utils.get_settings(db, user.id)
    today = dt.date.today()
    context = {
        "page": "dashboard",
        "settings": settings,
        "me": auth.user_to_dict(user),
        "today_label": f"{utils.HARI_ID[today.weekday()]}, {utils.format_tanggal(today)}",
        "expense_categories": utils.EXPENSE_CATEGORIES,
        "income_categories": utils.INCOME_CATEGORIES,
        "moods": utils.MOODS,
        "category_emoji": utils.CATEGORY_EMOJI,
    }
    return templates.TemplateResponse(request, "dashboard.html", context)


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "ClearSpend", "time": dt.datetime.now().isoformat(timespec="seconds")}


# ---------------------------------------------------------------------------
# Login Google
# ---------------------------------------------------------------------------
@app.get("/auth/google/login")
def google_login(request: Request):
    if not auth.google_configured():
        return RedirectResponse("/dashboard?login=unconfigured", status_code=303)
    state = secrets.token_urlsafe(24)
    response = RedirectResponse(auth.build_login_url(request, state), status_code=303)
    response.set_cookie(auth.STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax")
    return response


@app.get("/auth/google/callback")
def google_callback(request: Request, code: Optional[str] = None, state: Optional[str] = None,
                    error: Optional[str] = None, db: Session = Depends(get_db)):
    if error or not code:
        return RedirectResponse("/dashboard?login=cancelled", status_code=303)
    expected = request.cookies.get(auth.STATE_COOKIE, "")
    if not state or not expected or not secrets.compare_digest(state, expected):
        return RedirectResponse("/dashboard?login=invalid", status_code=303)
    try:
        profile = auth.exchange_code_for_profile(request, code)
    except RuntimeError:
        return RedirectResponse("/dashboard?login=failed", status_code=303)
    user, first_google = auth.upsert_google_user(db, profile)
    if first_google:
        # Akun Google pertama di laptop ini mewarisi data yang dicatat sebelum login
        utils.claim_guest_data(db, user.id)
    utils.get_settings(db, user.id)
    response = RedirectResponse("/dashboard?login=success", status_code=303)
    response.set_cookie(auth.SESSION_COOKIE, auth.make_session_token(user.id),
                        max_age=auth.SESSION_DAYS * 86400, httponly=True, samesite="lax")
    response.delete_cookie(auth.STATE_COOKIE)
    return response


@app.get("/auth/logout")
def logout():
    response = RedirectResponse("/dashboard?login=logout", status_code=303)
    response.delete_cookie(auth.SESSION_COOKIE)
    return response


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return auth.user_to_dict(user)


# ---------------------------------------------------------------------------
# Skema request (Pydantic)
# ---------------------------------------------------------------------------
class TransactionIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    amount: int = Field(..., gt=0, le=1_000_000_000)
    type: str = "expense"
    category: str = "Lainnya"
    mood: Optional[str] = None
    source: str = "manual"
    note: Optional[str] = None
    date: Optional[dt.date] = None


class SettingsIn(BaseModel):
    user_name: Optional[str] = Field(None, max_length=60)
    daily_limit: Optional[int] = Field(None, gt=0, le=100_000_000)
    monthly_allowance: Optional[int] = Field(None, ge=0, le=1_000_000_000)
    payday_day: Optional[int] = Field(None, ge=1, le=28)
    adaptive_limit: Optional[bool] = None
    night_guard: Optional[bool] = None


class ResetIn(BaseModel):
    with_demo: bool = False


def _create_transaction(db: Session, data: TransactionIn, user: User) -> dict:
    type_ = data.type if data.type in ("expense", "income") else "expense"
    allowed = utils.INCOME_CATEGORIES if type_ == "income" else utils.EXPENSE_CATEGORIES
    category = data.category if data.category in allowed else allowed[-1]
    mood = data.mood if data.mood in utils.MOODS else None
    source = data.source if data.source in ("manual", "preset", "voice", "quickbar", "scan", "bill") else "manual"
    trx = Transaction(
        user_id=user.id,
        date=data.date or dt.date.today(),
        title=data.title.strip()[:120] or category,
        amount=int(data.amount),
        type=type_,
        category=category,
        mood=mood if type_ == "expense" else None,
        source=source,
        note=(data.note or "").strip() or None,
        created_at=dt.datetime.now(),
    )
    db.add(trx)
    db.commit()
    db.refresh(trx)
    settings = utils.get_settings(db, user.id)
    return {
        "transaction": utils.transaction_to_dict(trx),
        "daily": utils.daily_status(db, uid=user.id),
        "night_warning": utils.night_warning_for(trx, settings),
    }


# ---------------------------------------------------------------------------
# API: pengaturan, budget harian, transaksi, ringkasan bulanan
# ---------------------------------------------------------------------------
@app.get("/api/settings")
def read_settings(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return utils.settings_to_dict(utils.get_settings(db, user.id))


@app.put("/api/settings")
def update_settings(payload: SettingsIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    s = utils.get_settings(db, user.id)
    if payload.user_name is not None and payload.user_name.strip():
        s.user_name = payload.user_name.strip()
    if payload.daily_limit is not None:
        s.daily_limit = payload.daily_limit
    if payload.monthly_allowance is not None:
        s.monthly_allowance = payload.monthly_allowance
    if payload.payday_day is not None:
        s.payday_day = payload.payday_day
    if payload.adaptive_limit is not None:
        s.adaptive_limit = payload.adaptive_limit
    if payload.night_guard is not None:
        s.night_guard = payload.night_guard
    db.commit()
    result = utils.settings_to_dict(s)
    result["daily"] = utils.daily_status(db, uid=user.id)
    return result


@app.post("/api/reset")
def reset_all_data(payload: ResetIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Kosongkan semua transaksi & tagihan (atau isi ulang data contoh) milik akun aktif."""
    result = utils.reset_data(db, with_demo=payload.with_demo, uid=user.id)
    result["daily"] = utils.daily_status(db, uid=user.id)
    return result


@app.get("/api/daily-status")
def read_daily_status(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return utils.daily_status(db, uid=user.id)


@app.get("/api/overview")
def overview(db: Session = Depends(get_db), user: User = Depends(current_user)):
    today = dt.date.today()
    s = utils.get_settings(db, user.id)
    recent = (utils.scoped(db, Transaction, user.id)
              .order_by(Transaction.date.desc(), Transaction.id.desc()).limit(8).all())
    return {
        "settings": utils.settings_to_dict(s),
        "me": auth.user_to_dict(user),
        "daily": utils.daily_status(db, uid=user.id),
        "month": utils.monthly_summary(db, today.year, today.month, user.id),
        "recent": [utils.transaction_to_dict(t) for t in recent],
    }


@app.get("/api/months")
def months(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return utils.available_months(db, user.id)


@app.get("/api/transactions")
def list_transactions(
    month: Optional[str] = Query(None, description="Format YYYY-MM"),
    category: Optional[str] = None,
    mood: Optional[str] = None,
    type: Optional[str] = None,
    q: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    year, mon = utils.parse_month(month)
    rows = utils.filter_transactions(utils.get_month_transactions(db, year, mon, user.id), category, mood, type, q)
    return {
        "month": f"{year:04d}-{mon:02d}",
        "label": utils.month_label(year, mon),
        "count": len(rows),
        "total_expense": sum(t.amount for t in rows if t.type == "expense"),
        "total_income": sum(t.amount for t in rows if t.type == "income"),
        "items": [utils.transaction_to_dict(t) for t in rows],
    }


@app.post("/api/transactions", status_code=201)
def create_transaction(payload: TransactionIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _create_transaction(db, payload, user)


@app.delete("/api/transactions/{tx_id}")
def delete_transaction(tx_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    trx = _owned(db, Transaction, tx_id, user, "Transaksi")
    linked = db.query(Bill).filter(Bill.transaction_id == tx_id).first()
    if linked is not None:
        linked.transaction_id = None
    db.delete(trx)
    db.commit()
    return {"deleted": tx_id, "daily": utils.daily_status(db, uid=user.id)}


@app.get("/api/monthly-summary")
def read_monthly_summary(month: Optional[str] = None, db: Session = Depends(get_db),
                         user: User = Depends(current_user)):
    year, mon = utils.parse_month(month)
    return utils.monthly_summary(db, year, mon, user.id)


@app.get("/api/export/csv")
def export_csv(
    month: Optional[str] = None,
    category: Optional[str] = None,
    mood: Optional[str] = None,
    type: Optional[str] = None,
    q: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    year, mon = utils.parse_month(month)
    rows = utils.filter_transactions(utils.get_month_transactions(db, year, mon, user.id), category, mood, type, q)
    content = "﻿" + utils.build_csv(rows)  # BOM agar Excel membaca UTF-8 dengan benar
    filename = f"clearspend-{year:04d}-{mon:02d}.csv"
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# API: input cepat (preset 1-tap, Quick-Bar Ctrl+K, voice) & tagihan
# ---------------------------------------------------------------------------
class TextIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=300)


class PresetIn(BaseModel):
    label: str = Field(..., min_length=1, max_length=40)
    emoji: str = Field("✨", max_length=8)
    amount: int = Field(..., gt=0, le=100_000_000)
    category: str = "Lainnya"
    mood: Optional[str] = None


class BillIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    amount: int = Field(..., gt=0, le=1_000_000_000)
    due_date: dt.date
    category: str = "Langganan"
    is_recurring: bool = True


@app.get("/api/presets")
def list_presets(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = utils.scoped(db, Preset, user.id).order_by(Preset.sort_order.asc(), Preset.id.asc()).all()
    return [utils.preset_to_dict(p) for p in rows]


@app.post("/api/presets", status_code=201)
def create_preset(payload: PresetIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    last = utils.scoped(db, Preset, user.id).order_by(Preset.sort_order.desc()).first()
    preset = Preset(
        user_id=user.id,
        label=payload.label.strip(),
        emoji=(payload.emoji or "✨").strip() or "✨",
        amount=payload.amount,
        category=payload.category if payload.category in utils.EXPENSE_CATEGORIES else "Lainnya",
        mood=payload.mood if payload.mood in utils.MOODS else None,
        sort_order=(last.sort_order + 1) if last else 1,
    )
    db.add(preset)
    db.commit()
    db.refresh(preset)
    return utils.preset_to_dict(preset)


@app.delete("/api/presets/{preset_id}")
def delete_preset(preset_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    preset = _owned(db, Preset, preset_id, user, "Preset")
    db.delete(preset)
    db.commit()
    return {"deleted": preset_id}


@app.post("/api/presets/{preset_id}/use", status_code=201)
def use_preset(preset_id: int, mood: Optional[str] = None, db: Session = Depends(get_db),
               user: User = Depends(current_user)):
    preset = _owned(db, Preset, preset_id, user, "Preset")
    data = TransactionIn(title=preset.label, amount=preset.amount, category=preset.category,
                         mood=mood or preset.mood, source="preset")
    return _create_transaction(db, data, user)


@app.post("/api/parse/quick")
def parse_quick(payload: TextIn):
    return utils.parse_quick_command(payload.text)


@app.post("/api/quick-add", status_code=201)
def quick_add(payload: TextIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    parsed = utils.parse_quick_command(payload.text)
    if not parsed["valid"]:
        raise HTTPException(status_code=422, detail=parsed["message"])
    data = TransactionIn(title=parsed["title"], amount=parsed["amount"], type=parsed["type"],
                         category=parsed["category"], mood=parsed["mood"], source="quickbar")
    result = _create_transaction(db, data, user)
    result["parsed"] = parsed
    return result


@app.post("/api/parse/voice")
def parse_voice(payload: TextIn):
    return utils.parse_voice_text(payload.text)


@app.get("/api/bills")
def list_bills(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return utils.bills_overview(db, user.id)


@app.post("/api/bills", status_code=201)
def create_bill(payload: BillIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    bill = Bill(
        user_id=user.id,
        name=payload.name.strip(),
        amount=payload.amount,
        due_date=payload.due_date,
        category=payload.category if payload.category in utils.EXPENSE_CATEGORIES else "Lainnya",
        is_recurring=payload.is_recurring,
    )
    db.add(bill)
    db.commit()
    db.refresh(bill)
    return utils.bill_to_dict(bill)


@app.post("/api/bills/{bill_id}/pay")
def pay_bill(bill_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    bill = _owned(db, Bill, bill_id, user, "Tagihan")
    if bill.is_paid:
        raise HTTPException(status_code=409, detail="Tagihan ini sudah lunas")
    trx = utils.pay_bill(db, bill)
    return {"transaction": utils.transaction_to_dict(trx), "bills": utils.bills_overview(db, user.id),
            "daily": utils.daily_status(db, uid=user.id)}


@app.delete("/api/bills/{bill_id}")
def delete_bill(bill_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    bill = _owned(db, Bill, bill_id, user, "Tagihan")
    db.delete(bill)
    db.commit()
    return {"deleted": bill_id}


# ---------------------------------------------------------------------------
# API: scan struk/QRIS, cashflow (Sankey), insight, kalkulator checkout
# ---------------------------------------------------------------------------
class CheckoutIn(BaseModel):
    price: int = Field(..., gt=0, le=1_000_000_000)
    item_name: Optional[str] = Field("", max_length=80)


@app.post("/api/scan-receipt")
async def scan_receipt(file: UploadFile = File(...)):
    data = await file.read()
    try:
        return utils.process_receipt(data, file.filename or "")
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.get("/api/cashflow")
def cashflow(month: Optional[str] = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    year, mon = utils.parse_month(month)
    return utils.cashflow_data(db, year, mon, user.id)


@app.get("/api/insights")
def insights(month: Optional[str] = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    year, mon = utils.parse_month(month)
    return utils.generate_insights(db, year, mon, user.id)


@app.post("/api/checkout-calc")
def checkout_calc(payload: CheckoutIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return utils.checkout_calculator(db, payload.price, payload.item_name or "", uid=user.id)
