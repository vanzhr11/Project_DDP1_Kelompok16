"""
ClearSpend — logika bisnis: data per akun, seeding, Limit Adaptif, analisis
jam rawan, parser input cepat (Ctrl+K & suara), tagihan, OCR struk/QRIS, dan insight.

Hampir semua fungsi menerima argumen `uid` (id akun). uid=None berarti
"tanpa filter akun" (kompatibel dengan versi lama sebelum ada login).
"""
import calendar
import csv
import datetime as dt
import io
import random
import re

from sqlalchemy.orm import Session

from models import GUEST_SUB, Bill, Preset, Setting, Transaction, User

# ---------------------------------------------------------------------------
# Konstanta
# ---------------------------------------------------------------------------
EXPENSE_CATEGORIES = [
    "Kos",
    "Makan",
    "Kopi & Nongkrong",
    "Transportasi",
    "Tugas & Print",
    "Langganan",
    "Belanja",
    "Hiburan",
    "Tabungan",
    "Lainnya",
]
INCOME_CATEGORIES = ["Uang Saku", "Part-time", "Beasiswa", "Pemasukan Lain"]
MOODS = ["Butuh", "Lapar Mata", "Nugas di Kafe", "Traktir/Nongkrong", "Stres Tugas"]

CATEGORY_EMOJI = {
    "Kos": "🏠",
    "Makan": "🍛",
    "Kopi & Nongkrong": "☕",
    "Transportasi": "🛵",
    "Tugas & Print": "🖨️",
    "Langganan": "🎧",
    "Belanja": "🛍️",
    "Hiburan": "🎬",
    "Tabungan": "🏦",
    "Lainnya": "✨",
    "Uang Saku": "💌",
    "Part-time": "💼",
    "Beasiswa": "🎓",
    "Pemasukan Lain": "💰",
}

# Kategori yang TIDAK dihitung sebagai "jajan harian"
NON_DAILY_CATEGORIES = {"Kos", "Tabungan", "Langganan"}

# Jam rawan belanja impulsif: 22.00 – 04.59
NIGHT_START_HOUR = 22
NIGHT_END_HOUR = 5
IMPULSE_CATEGORIES = {"Belanja", "Hiburan"}
IMPULSE_MOODS = {"Lapar Mata", "Stres Tugas"}

BULAN_ID = [
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]
HARI_ID = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]


# ---------------------------------------------------------------------------
# Helper umum
# ---------------------------------------------------------------------------
def format_rupiah(value) -> str:
    """12500 -> 'Rp 12.500' (negatif -> '-Rp 12.500')."""
    try:
        n = int(round(float(value or 0)))
    except (TypeError, ValueError):
        n = 0
    sign = "-" if n < 0 else ""
    return f"{sign}Rp {abs(n):,}".replace(",", ".")


def format_tanggal(d: dt.date) -> str:
    return f"{d.day} {BULAN_ID[d.month]} {d.year}"


def format_tanggal_pendek(d: dt.date) -> str:
    return f"{d.day} {BULAN_ID[d.month][:3]}"


def add_months(d: dt.date, months: int) -> dt.date:
    """Tambah/kurangi bulan, tanggal otomatis disesuaikan (31 Jan + 1 = 28/29 Feb)."""
    total = d.month - 1 + months
    year = d.year + total // 12
    month = total % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return dt.date(year, month, day)


def month_bounds(year: int, month: int):
    """Kembalikan (tanggal_awal, tanggal_awal_bulan_berikutnya)."""
    start = dt.date(year, month, 1)
    return start, add_months(start, 1)


def parse_month(value) -> tuple:
    """'2026-12' -> (2026, 12). Nilai kosong/salah -> bulan ini."""
    today = dt.date.today()
    if value:
        m = re.fullmatch(r"(\d{4})-(\d{1,2})", str(value).strip())
        if m and 1 <= int(m.group(2)) <= 12:
            return int(m.group(1)), int(m.group(2))
    return today.year, today.month


def month_label(year: int, month: int) -> str:
    return f"{BULAN_ID[month]} {year}"


def next_occurrence(day_of_month: int, today: dt.date) -> dt.date:
    """Tanggal jatuh tempo berikutnya (>= hari ini) untuk tagihan bulanan."""
    last = calendar.monthrange(today.year, today.month)[1]
    candidate = dt.date(today.year, today.month, min(day_of_month, last))
    if candidate >= today:
        return candidate
    return add_months(candidate, 1)


def next_payday(day_of_month: int, today: dt.date) -> dt.date:
    """Tanggal kiriman berikutnya, SETELAH hari ini (kalau hari ini tanggal kiriman -> bulan depan)."""
    day_of_month = min(max(int(day_of_month or 1), 1), 28)
    candidate = dt.date(today.year, today.month, day_of_month)
    return candidate if candidate > today else add_months(candidate, 1)


def is_night(moment) -> bool:
    """True jika jam berada di rentang jam rawan (22.00–04.59)."""
    if moment is None:
        return False
    return moment.hour >= NIGHT_START_HOUR or moment.hour < NIGHT_END_HOUR


def scoped(db: Session, model, uid=None):
    """Query yang otomatis difilter per akun (uid=None -> semua data, mode lama)."""
    q = db.query(model)
    if uid is not None:
        q = q.filter(model.user_id == uid)
    return q


# ---------------------------------------------------------------------------
# Akun & pengaturan
# ---------------------------------------------------------------------------
def get_guest_user(db: Session) -> User:
    guest = db.query(User).filter(User.google_sub == GUEST_SUB).first()
    if guest is None:
        guest = User(google_sub=GUEST_SUB, name="Tamu", email=None)
        db.add(guest)
        db.commit()
        db.refresh(guest)
    return guest


def get_settings(db: Session, uid=None) -> Setting:
    """Pengaturan milik akun. Dibuat otomatis (beserta preset default) jika belum ada."""
    settings = scoped(db, Setting, uid).first()
    if settings is None:
        settings = Setting(user_id=uid, user_name="Mahasiswa", daily_limit=50000, monthly_allowance=2000000,
                           payday_day=1, adaptive_limit=True, night_guard=True)
        db.add(settings)
        if scoped(db, Preset, uid).first() is None:
            db.add_all(_build_seed_presets(uid))
        db.commit()
        db.refresh(settings)
    return settings


def settings_to_dict(s: Setting) -> dict:
    return {
        "user_name": s.user_name,
        "daily_limit": s.daily_limit,
        "monthly_allowance": s.monthly_allowance,
        "payday_day": s.payday_day or 1,
        "adaptive_limit": bool(s.adaptive_limit) if s.adaptive_limit is not None else True,
        "night_guard": bool(s.night_guard) if s.night_guard is not None else True,
    }


def claim_guest_data(db: Session, new_uid: int) -> int:
    """Pindahkan semua data akun tamu ke akun Google pertama yang login di laptop ini."""
    guest = db.query(User).filter(User.google_sub == GUEST_SUB).first()
    if guest is None:
        return 0
    moved = 0
    for model in (Transaction, Bill, Preset, Setting):
        for row in db.query(model).filter(model.user_id == guest.id).all():
            row.user_id = new_uid
            moved += 1
    db.commit()
    return moved


# ---------------------------------------------------------------------------
# Setup database (dijalankan otomatis saat server menyala)
# ---------------------------------------------------------------------------
def seed_database(db: Session) -> bool:
    """Siapkan database: migrasi kolom baru, akun tamu, pengaturan & preset default.

    Transaksi dan tagihan sengaja DIKOSONGKAN, jadi saldo mulai dari Rp 0 dan
    pengguna mengisi sendiri. Data contoh untuk demo bisa diisi lewat
    Pengaturan -> "Isi Data Contoh".
    Data lama (sebelum ada fitur login) otomatis menjadi milik akun tamu.
    """
    import database

    database.migrate()
    guest = get_guest_user(db)
    adopted = 0
    for model in (Setting, Transaction, Bill, Preset):
        for row in db.query(model).filter(model.user_id.is_(None)).all():
            row.user_id = guest.id
            adopted += 1
    if adopted:
        db.commit()
    created = scoped(db, Setting, guest.id).first() is None
    get_settings(db, guest.id)
    return created


def _build_seed_bills(today: dt.date, uid=None) -> list:
    return [
        Bill(user_id=uid, name="Bayar Kos Bulanan", amount=850000, due_date=next_occurrence(2, today),
             category="Kos", is_recurring=True),
        Bill(user_id=uid, name="Patungan WiFi Kos", amount=50000, due_date=next_occurrence(5, today),
             category="Langganan", is_recurring=True),
        Bill(user_id=uid, name="Spotify Premium Student", amount=34990, due_date=next_occurrence(10, today),
             category="Langganan", is_recurring=True),
        Bill(user_id=uid, name="iCloud+ 50GB", amount=15000, due_date=next_occurrence(20, today),
             category="Langganan", is_recurring=True),
        Bill(user_id=uid, name="Uang Kas Himpunan", amount=25000, due_date=today + dt.timedelta(days=9),
             category="Lainnya", is_recurring=False),
        Bill(user_id=uid, name="Iuran Kas Kelas", amount=10000, due_date=today - dt.timedelta(days=2),
             category="Lainnya", is_recurring=False),
    ]


def _build_seed_presets(uid=None) -> list:
    return [
        Preset(user_id=uid, label="Kopi", emoji="☕", amount=18000, category="Kopi & Nongkrong", sort_order=1),
        Preset(user_id=uid, label="Makan Kantin", emoji="🍛", amount=15000, category="Makan", mood="Butuh",
               sort_order=2),
        Preset(user_id=uid, label="Ojek Online", emoji="🛵", amount=12000, category="Transportasi", mood="Butuh",
               sort_order=3),
        Preset(user_id=uid, label="Parkir", emoji="🅿️", amount=2000, category="Transportasi", mood="Butuh",
               sort_order=4),
        Preset(user_id=uid, label="Print Tugas", emoji="🖨️", amount=5000, category="Tugas & Print", mood="Butuh",
               sort_order=5),
        Preset(user_id=uid, label="Es Teh", emoji="🧋", amount=5000, category="Makan", sort_order=6),
    ]


def _build_seed_transactions(today: dt.date, uid=None) -> list:
    rng = random.Random(2026)
    start = add_months(today.replace(day=1), -2)
    rows = []

    def tx(day, title, amount, category, mood=None, type_="expense", source="manual", hours=None):
        hour = rng.choice(hours) if hours else rng.randint(7, 21)
        rows.append(
            Transaction(
                user_id=uid, date=day, title=title, amount=int(amount), type=type_, category=category,
                mood=mood, source=source,
                created_at=dt.datetime.combine(day, dt.time(hour, rng.randint(0, 59))),
            )
        )

    sarapan = [("Nasi uduk + teh manis", 13000), ("Bubur ayam", 12000), ("Roti + susu Indomaret", 11000),
               ("Lontong sayur", 10000)]
    siang = [("Makan kantin (nasi + ayam)", 15000), ("Ayam geprek level 3", 17000), ("Nasi padang", 20000),
             ("Mie ayam bakso", 15000), ("Warteg 3 lauk", 13000), ("Soto ayam", 14000)]
    malam = [("Nasi goreng abang-abang", 15000), ("Indomie telur warmindo", 12000), ("Pecel lele", 18000),
             ("Seblak", 15000), ("Martabak telur patungan", 14000)]
    kopi = [("Es kopi susu gula aren", 20000), ("Americano", 18000), ("Matcha latte", 24000),
            ("Kopi sachet + gorengan", 6000)]
    nongkrong = [("Nongkrong di kafe bareng teman", 55000), ("Traktir teman ulang tahun", 85000),
                 ("Karaoke patungan", 45000), ("Nonton bioskop", 50000)]
    belanja = [("Checkout kaos oversize", 129000), ("Skincare promo tanggal kembar", 98000),
               ("Gantungan kunci lucu", 35000), ("Case HP baru", 65000)]
    stres = [("Snack & coklat minimarket", 27000), ("Boba pas deadline", 28000), ("Mie instan stok begadang", 22000)]
    LATE = [22, 23, 23, 0, 1]  # checkout tengah malam

    day = start
    while day < today:
        dom = day.day
        weekend = day.weekday() >= 5

        if dom == 1:
            tx(day, "Kiriman uang saku dari Ortu", 2000000, "Uang Saku", type_="income", hours=[8, 9, 10])
        if dom == 15:
            tx(day, "Gaji part-time barista", 750000, "Part-time", type_="income", hours=[16, 17])
        if dom == 2:
            tx(day, "Bayar Kos Bulanan", 850000, "Kos", mood="Butuh", source="bill", hours=[9, 10])
        if dom == 5:
            tx(day, "Patungan WiFi Kos", 50000, "Langganan", mood="Butuh", source="bill")
        if dom == 10:
            tx(day, "Spotify Premium Student", 34990, "Langganan", mood="Butuh", source="bill")
        if dom == 20:
            tx(day, "iCloud+ 50GB", 15000, "Langganan", mood="Butuh", source="bill")
        if dom == 25:
            tx(day, "Setor tabungan darurat", 150000, "Tabungan", mood="Butuh")

        if rng.random() < 0.45:
            t, a = rng.choice(sarapan)
            tx(day, t, a, "Makan", "Butuh", hours=[7, 8, 9])
        t, a = rng.choice(siang)
        tx(day, t, a, "Makan", rng.choice(["Butuh", "Butuh", "Lapar Mata"]), hours=[11, 12, 13])
        if rng.random() < 0.6:
            t, a = rng.choice(malam)
            tx(day, t, a, "Makan", rng.choice(["Butuh", "Lapar Mata", "Stres Tugas"]), hours=[18, 19, 20, 21, 22])
        if rng.random() < 0.35:
            t, a = rng.choice(kopi)
            tx(day, t, a, "Kopi & Nongkrong", rng.choice(["Nugas di Kafe", "Nugas di Kafe", "Lapar Mata"]),
               hours=[10, 14, 15, 16, 20])
        if rng.random() < 0.30:
            tx(day, rng.choice(["Gojek ke kampus", "Grab pulang malam", "Maxim ke perpus kota"]),
               rng.choice([10000, 12000, 15000, 18000]), "Transportasi", "Butuh")
        if rng.random() < 0.45:
            tx(day, "Parkir motor kampus", 2000, "Transportasi", "Butuh", hours=[7, 8, 13])
        if not weekend and rng.random() < 0.20:
            tx(day, rng.choice(["Print laporan praktikum", "Fotokopi modul", "Jilid makalah"]),
               rng.choice([3000, 5000, 8000, 12000]), "Tugas & Print", "Butuh")
        if weekend and rng.random() < 0.45:
            t, a = rng.choice(nongkrong)
            tx(day, t, a, "Hiburan" if "Nonton" in t or "Karaoke" in t else "Kopi & Nongkrong",
               "Traktir/Nongkrong", hours=[16, 19, 20, 21])
        if rng.random() < 0.08:
            t, a = rng.choice(belanja)
            tx(day, t, a, "Belanja", "Lapar Mata", hours=LATE)
        if rng.random() < 0.08:
            t, a = rng.choice(stres)
            tx(day, t, a, "Makan", "Stres Tugas", hours=LATE)
        if rng.random() < 0.04:
            tx(day, "Isi bensin motor", 25000, "Transportasi", "Butuh")

        day += dt.timedelta(days=1)

    # Transaksi hari ini dibuat tetap supaya demo notifikasi langsung terasa.
    if today.day == 1:
        tx(today, "Kiriman uang saku dari Ortu", 2000000, "Uang Saku", type_="income", hours=[8])
    if today.day == 15:
        tx(today, "Gaji part-time barista", 750000, "Part-time", type_="income", hours=[16])
    tx(today, "Nasi uduk + teh manis", 13000, "Makan", "Butuh", hours=[7])
    tx(today, "Es kopi susu gula aren", 20000, "Kopi & Nongkrong", "Nugas di Kafe", hours=[10])
    return rows


# ---------------------------------------------------------------------------
# Transaksi, Limit Adaptif & ringkasan bulanan
# ---------------------------------------------------------------------------
def transaction_to_dict(t: Transaction) -> dict:
    created = t.created_at
    return {
        "id": t.id,
        "date": t.date.isoformat(),
        "date_label": f"{t.date.day} {BULAN_ID[t.date.month][:3]}",
        "time": created.strftime("%H.%M") if created else None,
        "is_night": is_night(created),
        "title": t.title,
        "amount": t.amount,
        "type": t.type,
        "category": t.category,
        "emoji": CATEGORY_EMOJI.get(t.category, "✨"),
        "mood": t.mood,
        "source": t.source,
        "note": t.note,
    }


def is_daily_spend(t: Transaction) -> bool:
    """Pengeluaran yang dihitung ke 'jatah jajan harian'."""
    return t.type == "expense" and t.category not in NON_DAILY_CATEGORIES and t.source != "bill"


def is_impulsive(t) -> bool:
    return t.type == "expense" and (t.category in IMPULSE_CATEGORIES or (t.mood or "") in IMPULSE_MOODS)


def get_month_transactions(db: Session, year: int, month: int, uid=None) -> list:
    start, end = month_bounds(year, month)
    return (
        scoped(db, Transaction, uid)
        .filter(Transaction.date >= start, Transaction.date < end)
        .order_by(Transaction.date.desc(), Transaction.id.desc())
        .all()
    )


def adaptive_budget(db: Session, uid=None, today: dt.date = None) -> dict:
    """Limit Adaptif: sesuaikan jatah harian dengan saldo & sisa hari sampai kiriman berikutnya.

    Contoh: saldo aman Rp 240.000, kiriman tgl 1 masih 8 hari lagi -> limit Rp 30.000/hari,
    walaupun target yang disetel Rp 50.000.
    """
    today = today or dt.date.today()
    settings = get_settings(db, uid)
    target = max(int(settings.daily_limit or 0), 1)
    enabled = settings.adaptive_limit is None or bool(settings.adaptive_limit)
    payday_dom = min(max(int(settings.payday_day or 1), 1), 28)
    payday = next_payday(payday_dom, today)
    days_left = max((payday - today).days, 1)

    rows = scoped(db, Transaction, uid).filter(Transaction.date <= today).all()
    has_income = any(t.type == "income" for t in rows)
    before = [t for t in rows if t.date < today]
    today_rows = [t for t in rows if t.date == today]
    balance_before = sum(t.amount if t.type == "income" else -t.amount for t in before)
    today_income = sum(t.amount for t in today_rows if t.type == "income")
    today_fixed = sum(t.amount for t in today_rows if t.type == "expense" and not is_daily_spend(t))
    today_daily = sum(t.amount for t in today_rows if is_daily_spend(t))

    unpaid = scoped(db, Bill, uid).filter(Bill.is_paid.is_(False), Bill.due_date < payday).all()
    reserved = sum(b.amount for b in unpaid)

    # Uang yang boleh dipakai jajan mulai hari ini sampai sehari sebelum kiriman
    available = balance_before + today_income - today_fixed - reserved
    raw_limit = max(available, 0) / days_left
    adaptive_limit = int(raw_limit // 500 * 500)

    active = enabled and has_income
    lowered = active and adaptive_limit < target
    effective = min(target, adaptive_limit) if active else target

    # Prediksi kapan uang habis dengan ritme jajan 14 hari terakhir
    since = today - dt.timedelta(days=14)
    window = [t for t in before if t.date >= since and is_daily_spend(t)]
    first_day = min((t.date for t in rows), default=today)
    window_days = max(min(14, (today - max(first_day, since)).days), 1)
    avg_daily = round(sum(t.amount for t in window) / window_days) if window else 0
    free_now = available - today_daily
    runway_date = None
    shortfall_days = 0
    if active and avg_daily > 0:
        runway_days = max(int(free_now // avg_daily), 0)
        runway_date = today + dt.timedelta(days=runway_days)
        if runway_date < payday:
            shortfall_days = (payday - runway_date).days

    payday_label = format_tanggal_pendek(payday)
    if not enabled:
        message = "Limit adaptif dimatikan. Limit harian memakai target tetap."
    elif not has_income:
        message = "Catat uang masuk (mis. kiriman/uang saku) dulu supaya Limit Adaptif bisa menghitung."
    elif available <= 0:
        message = (f"Saldo aman sudah habis sebelum kiriman {payday_label} ({days_left} hari lagi). "
                   f"Tahan jajan dulu, pakai hanya untuk kebutuhan.")
    elif shortfall_days > 0:
        message = (f"Uangmu diprediksi habis tgl {format_tanggal_pendek(runway_date)}, kiriman tgl {payday_label} "
                   f"→ kurang {shortfall_days} hari. "
                   + (f"Limit harian disesuaikan dari {format_rupiah(target)} ke {format_rupiah(effective)}."
                      if lowered else f"Jaga jajan maksimal {format_rupiah(adaptive_limit)}/hari."))
    elif lowered:
        message = (f"Supaya cukup sampai kiriman tgl {payday_label} ({days_left} hari lagi), "
                   f"limit harian disesuaikan dari {format_rupiah(target)} ke {format_rupiah(effective)}.")
    else:
        message = (f"Aman sampai kiriman tgl {payday_label} ({days_left} hari lagi). "
                   f"Limit tetap {format_rupiah(target)}/hari (batas aman maksimal "
                   f"{format_rupiah(adaptive_limit)}/hari).")

    return {
        "enabled": enabled,
        "active": active,
        "lowered": lowered,
        "target_limit": target,
        "adaptive_limit": adaptive_limit,
        "effective_limit": effective,
        "next_payday": payday.isoformat(),
        "next_payday_label": payday_label,
        "days_to_payday": days_left,
        "available": available,
        "free_now": free_now,
        "reserved_bills": reserved,
        "avg_daily_spend": avg_daily,
        "runway_date": runway_date.isoformat() if runway_date else None,
        "runway_date_label": format_tanggal_pendek(runway_date) if runway_date else None,
        "shortfall_days": shortfall_days,
        "message": message,
    }


def night_status(settings: Setting = None, now: dt.datetime = None) -> dict:
    now = now or dt.datetime.now()
    enabled = settings is None or settings.night_guard is None or bool(settings.night_guard)
    active = enabled and is_night(now)
    return {
        "enabled": enabled,
        "active": active,
        "time": now.strftime("%H.%M"),
        "window": f"{NIGHT_START_HOUR:02d}.00–{NIGHT_END_HOUR:02d}.00",
        "message": (f"🌙 Sekarang jam {now.strftime('%H.%M')}, masuk jam rawan belanja impulsif. "
                    f"Mau checkout? Masukkan keranjang dulu, putuskan besok pagi.") if active else None,
    }


def night_warning_for(t: Transaction, settings: Setting = None, now: dt.datetime = None):
    """Pesan peringatan jika transaksi impulsif/besar dicatat di jam rawan."""
    now = now or dt.datetime.now()
    status = night_status(settings, now)
    if not status["active"] or t.type != "expense":
        return None
    if is_impulsive(t) or t.amount >= 100000:
        return (f"🌙 Transaksi {format_rupiah(t.amount)} ini dicatat jam {status['time']} (jam rawan). "
                f"Lain kali, kalau bukan kebutuhan, tunda dan putuskan besok pagi ya.")
    return None


def daily_status(db: Session, day: dt.date = None, uid=None) -> dict:
    """Status 'Daily Budget Guard' (memakai Limit Adaptif) + pesan notifikasi pintar."""
    day = day or dt.date.today()
    settings = get_settings(db, uid)
    adaptive = adaptive_budget(db, uid, day)
    limit = adaptive["effective_limit"]
    rows = scoped(db, Transaction, uid).filter(Transaction.date == day).all()
    spent = sum(t.amount for t in rows if is_daily_spend(t))
    remaining = limit - spent
    percent = round(spent / limit * 100, 1) if limit > 0 else (100.0 if spent > 0 else 0.0)
    label = "limit adaptif" if adaptive["lowered"] else "target"

    if limit <= 0:
        level = "over"
        message = "🚨 Saldo aman sudah habis sebelum kiriman berikutnya. Jajan hari ini sebaiknya ditahan dulu."
    elif percent >= 100:
        level = "over"
        if spent == limit:
            message = f"🚨 Limit Harian Tercapai! Jatah jajanmu hari ini sudah habis ({format_rupiah(limit)})."
        else:
            message = (f"🚨 Limit Harian Terlewati! Pengeluaranmu hari ini lebih {format_rupiah(spent - limit)} "
                       f"dari {label} {format_rupiah(limit)}.")
    elif percent >= 80:
        level = "warning"
        message = f"⚠️ Hati-hati, jatah jajanmu hari ini tinggal {format_rupiah(remaining)} lagi."
    else:
        level = "safe"
        message = f"✨ Aman. Masih ada {format_rupiah(remaining)} untuk hari ini."

    return {
        "date": day.isoformat(),
        "date_label": f"{HARI_ID[day.weekday()]}, {format_tanggal(day)}",
        "limit": limit,
        "target_limit": adaptive["target_limit"],
        "spent": spent,
        "remaining": remaining,
        "percent": percent,
        "level": level,
        "message": message,
        "count": len([t for t in rows if is_daily_spend(t)]),
        "adaptive": adaptive,
        "night": night_status(settings),
    }


def monthly_summary(db: Session, year: int, month: int, uid=None) -> dict:
    settings = get_settings(db, uid)
    rows = get_month_transactions(db, year, month, uid)
    start, end = month_bounds(year, month)
    today = dt.date.today()
    days_in_month = (end - start).days

    income = sum(t.amount for t in rows if t.type == "income")
    expense = sum(t.amount for t in rows if t.type == "expense")

    by_cat = {}
    by_mood = {}
    daily = [0] * days_in_month
    hours = [0] * 24
    night = {"amount": 0, "count": 0, "impulsive_count": 0, "impulsive_amount": 0}
    for t in rows:
        if t.type != "expense":
            continue
        c = by_cat.setdefault(t.category, {"category": t.category, "amount": 0, "count": 0})
        c["amount"] += t.amount
        c["count"] += 1
        if t.mood:
            m = by_mood.setdefault(t.mood, {"mood": t.mood, "amount": 0, "count": 0})
            m["amount"] += t.amount
            m["count"] += 1
        if is_daily_spend(t):
            daily[t.date.day - 1] += t.amount
        if t.created_at is not None and t.source != "bill" and t.category not in NON_DAILY_CATEGORIES:
            hours[t.created_at.hour] += t.amount
            if is_night(t.created_at):
                night["amount"] += t.amount
                night["count"] += 1
                if is_impulsive(t):
                    night["impulsive_count"] += 1
                    night["impulsive_amount"] += t.amount

    categories = sorted(by_cat.values(), key=lambda x: x["amount"], reverse=True)
    for c in categories:
        c["percent"] = round(c["amount"] / expense * 100, 1) if expense else 0
        c["emoji"] = CATEGORY_EMOJI.get(c["category"], "✨")
    moods = sorted(by_mood.values(), key=lambda x: x["amount"], reverse=True)

    # Hari yang sudah "berjalan" pada bulan tersebut
    if start <= today < end:
        elapsed = today.day
    elif today >= end:
        elapsed = days_in_month
    else:
        elapsed = 0
    limit = settings.daily_limit or 1
    days_over = sum(1 for v in daily[:elapsed] if v > limit)

    flexible = [c for c in categories if c["category"] not in ("Kos", "Tabungan")]
    top = flexible[0] if flexible else (categories[0] if categories else None)
    flexible_total = sum(c["amount"] for c in flexible)
    night["share"] = round(night["amount"] / flexible_total * 100, 1) if flexible_total else 0

    summary = {
        "month": f"{year:04d}-{month:02d}",
        "label": month_label(year, month),
        "income": income,
        "expense": expense,
        "balance": income - expense,
        "categories": categories,
        "moods": moods,
        "daily": [{"day": i + 1, "amount": v} for i, v in enumerate(daily)],
        "hours": [{"hour": h, "amount": v, "is_night": h >= NIGHT_START_HOUR or h < NIGHT_END_HOUR}
                  for h, v in enumerate(hours)],
        "night": night,
        "daily_limit": limit,
        "days_elapsed": elapsed,
        "days_in_month": days_in_month,
        "days_over_limit": days_over,
        "top_category": top,
        "transaction_count": len(rows),
    }
    summary["score"] = financial_score(summary)
    return summary


def financial_score(s: dict) -> dict:
    """Skor kesehatan finansial 0–100 (ditampilkan dengan aksen emas)."""
    income, expense = s["income"], s["expense"]
    if income == 0 and expense == 0:
        return {"value": "–", "label": "Belum ada data"}
    elapsed = max(s["days_elapsed"], 1)

    savings_rate = (income - expense) / income if income else 0
    p_saving = max(0.0, min(savings_rate / 0.2, 1.0)) * 30  # sisa 20% = nilai penuh

    within = elapsed - s["days_over_limit"]
    p_daily = max(0.0, within / elapsed) * 35

    impulsive = sum(m["amount"] for m in s["moods"] if m["mood"] in ("Lapar Mata", "Stres Tugas"))
    share = impulsive / expense if expense else 0
    p_impulse = (1 - min(share / 0.3, 1.0)) * 20

    nabung = next((c["amount"] for c in s["categories"] if c["category"] == "Tabungan"), 0)
    p_tabungan = 15 if nabung > 0 else (7 if savings_rate > 0 else 0)

    score = int(round(p_saving + p_daily + p_impulse + p_tabungan))
    if score >= 80:
        label = "Sangat Sehat"
    elif score >= 60:
        label = "Cukup Aman"
    elif score >= 40:
        label = "Waspada"
    else:
        label = "Rawan Boncos"
    return {"value": score, "label": label}


def available_months(db: Session, uid=None) -> list:
    today = dt.date.today()
    first = scoped(db, Transaction, uid).order_by(Transaction.date.asc()).first()
    last = scoped(db, Transaction, uid).order_by(Transaction.date.desc()).first()
    start = (first.date if first else today).replace(day=1)
    end = max(last.date if last else today, today).replace(day=1)
    months = []
    cur = end
    while cur >= start and len(months) < 36:
        months.append({"value": f"{cur.year:04d}-{cur.month:02d}", "label": month_label(cur.year, cur.month)})
        cur = add_months(cur, -1)
    return months


def filter_transactions(rows: list, category=None, mood=None, type_=None, q=None) -> list:
    out = rows
    if category:
        out = [t for t in out if t.category == category]
    if mood:
        out = [t for t in out if (t.mood or "") == mood]
    if type_ in ("expense", "income"):
        out = [t for t in out if t.type == type_]
    if q:
        needle = q.lower().strip()
        out = [t for t in out if needle in t.title.lower() or needle in (t.note or "").lower()]
    return out


def build_csv(rows: list) -> str:
    """CSV (pemisah titik koma agar langsung rapi di Excel Indonesia)."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["Tanggal", "Jam", "Keterangan", "Jenis", "Kategori", "Mood", "Sumber Input", "Nominal (Rp)"])
    for t in sorted(rows, key=lambda r: (r.date, r.id)):
        writer.writerow([
            t.date.isoformat(),
            t.created_at.strftime("%H:%M") if t.created_at else "",
            t.title,
            "Pemasukan" if t.type == "income" else "Pengeluaran",
            t.category,
            t.mood or "",
            t.source,
            t.amount if t.type == "income" else -t.amount,
        ])
    return buf.getvalue()


def reset_data(db: Session, with_demo: bool = False, uid=None) -> dict:
    """Hapus semua transaksi & tagihan milik akun. Pengaturan dan preset tetap disimpan.

    with_demo=True -> isi ulang dengan data contoh mahasiswa.
    """
    removed = 0
    for model in (Transaction, Bill):
        for row in scoped(db, model, uid).all():
            db.delete(row)
            removed += 1
    db.commit()
    if with_demo:
        today = dt.date.today()
        db.add_all(_build_seed_transactions(today, uid))
        db.add_all(_build_seed_bills(today, uid))
        db.commit()
    return {"removed": removed, "with_demo": with_demo}


# ---------------------------------------------------------------------------
# Parser angka & kalimat (Quick-Bar Ctrl+K dan Voice Input)
# ---------------------------------------------------------------------------
_UNITS = {
    "nol": 0, "kosong": 0, "satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5,
    "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9,
}
_NUMBER_WORDS = set(_UNITS) | {
    "sepuluh", "sebelas", "seratus", "seribu", "sejuta", "setengah",
    "belas", "puluh", "ratus", "ribu", "rb", "juta", "jt", "k",
}
_FILLER_WORDS = {"rp", "rupiah", "idr", "harga", "seharga", "sebesar", "total"}

CATEGORY_TAGS = {
    "makan": "Makan", "makanan": "Makan", "food": "Makan", "jajan": "Makan", "minum": "Makan",
    "kopi": "Kopi & Nongkrong", "ngopi": "Kopi & Nongkrong", "nongkrong": "Kopi & Nongkrong",
    "kafe": "Kopi & Nongkrong", "cafe": "Kopi & Nongkrong",
    "transport": "Transportasi", "transportasi": "Transportasi", "ojol": "Transportasi",
    "bensin": "Transportasi", "parkir": "Transportasi", "ojek": "Transportasi",
    "kos": "Kos", "kost": "Kos", "kosan": "Kos",
    "print": "Tugas & Print", "tugas": "Tugas & Print", "fotokopi": "Tugas & Print", "kuliah": "Tugas & Print",
    "langganan": "Langganan", "subs": "Langganan", "wifi": "Langganan", "pulsa": "Langganan", "kuota": "Langganan",
    "belanja": "Belanja", "shopping": "Belanja", "checkout": "Belanja",
    "hiburan": "Hiburan", "nonton": "Hiburan", "game": "Hiburan",
    "tabungan": "Tabungan", "nabung": "Tabungan", "lainnya": "Lainnya", "lain": "Lainnya",
}
INCOME_TAGS = {
    "uangsaku": "Uang Saku", "kiriman": "Uang Saku", "saku": "Uang Saku",
    "gaji": "Part-time", "parttime": "Part-time", "freelance": "Part-time",
    "beasiswa": "Beasiswa", "pemasukan": "Pemasukan Lain", "income": "Pemasukan Lain", "masuk": "Pemasukan Lain",
}
MOOD_TAGS = {
    "butuh": "Butuh", "perlu": "Butuh", "penting": "Butuh",
    "laparmata": "Lapar Mata", "impulsif": "Lapar Mata", "khilaf": "Lapar Mata",
    "nugas": "Nugas di Kafe", "nugasdikafe": "Nugas di Kafe", "wfc": "Nugas di Kafe",
    "traktir": "Traktir/Nongkrong", "nongkrong": "Traktir/Nongkrong", "traktirnongkrong": "Traktir/Nongkrong",
    "stres": "Stres Tugas", "stress": "Stres Tugas", "strestugas": "Stres Tugas", "deadline": "Stres Tugas",
}
CATEGORY_KEYWORDS = {
    "Kos": ["kos", "kost", "kontrakan", "sewa kamar", "listrik kos", "token listrik"],
    "Kopi & Nongkrong": ["kopi", "coffee", "kafe", "cafe", "latte", "americano", "espresso", "matcha", "starbucks",
                         "janji jiwa", "kenangan", "fore", "tomoro", "point coffee", "nongkrong", "boba", "chatime"],
    "Makan": ["makan", "nasi", "ayam", "geprek", "bakso", "mie", "soto", "padang", "warteg", "seblak", "martabak",
              "sate", "pecel", "lele", "bubur", "gorengan", "roti", "kantin", "warmindo", "indomie", "es teh",
              "teh", "jus", "snack", "pizza", "burger", "kfc", "mcd", "mcdonald", "hokben", "richeese", "gofood",
              "grabfood", "shopeefood", "sarapan", "lauk", "minum", "air mineral", "galon", "bakmi", "dimsum"],
    "Transportasi": ["ojek", "ojol", "gojek", "goride", "grab", "maxim", "gocar", "grabcar", "bensin",
                     "pertalite", "pertamax", "spbu", "parkir", "busway", "transjakarta", "krl", "kereta",
                     "angkot", "bus", "tol", "e-money", "flazz"],
    "Tugas & Print": ["print", "fotokopi", "fotocopy", "jilid", "modul", "buku", "atk", "pulpen", "kertas",
                      "laporan", "praktikum", "makalah", "skripsi", "tinta", "map"],
    "Langganan": ["spotify", "netflix", "youtube", "icloud", "google one", "canva", "chatgpt", "wifi",
                  "internet", "kuota", "pulsa", "paket data", "indihome", "langganan", "disney", "vidio"],
    "Belanja": ["shopee", "tokopedia", "lazada", "tiktok shop", "baju", "kaos", "celana", "sepatu", "skincare",
                "sabun", "shampo", "indomaret", "alfamart", "alfamidi", "minimarket", "checkout", "case hp",
                "deterjen", "laundry", "kosmetik"],
    "Hiburan": ["nonton", "bioskop", "cgv", "xxi", "cinepolis", "karaoke", "game", "steam", "top up",
                "diamond", "konser", "tiket"],
    "Tabungan": ["tabungan", "nabung", "investasi", "reksadana", "deposito", "emas"],
}
_LEADING_VERBS = {"beli", "membeli", "bayar", "bayarin", "jajan", "buat", "untuk", "tadi", "habis", "abis",
                  "aku", "saya", "gue", "gw", "catat", "tolong", "barusan", "pengeluaran", "keluar", "dapat",
                  "dapet", "terima"}


def _to_number(raw: str, suffix: str = "") -> float:
    """Konversi string angka gaya Indonesia: '20.000', '1,5', '20000,00'."""
    s = raw.strip()
    suffix = (suffix or "").lower()
    if suffix:
        if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s):
            s = re.sub(r"[.,]", "", s)
        else:
            s = s.replace(",", ".")
            if s.count(".") > 1:
                s = s.replace(".", "")
        try:
            base = float(s)
        except ValueError:
            return 0
        mult = 1000 if suffix in ("rb", "ribu", "k", "rbu") else 1_000_000
        return base * mult
    # tanpa satuan
    s = re.sub(r"[.,]\d{2}$", "", s) if re.search(r"\d[.,]\d{3}[.,]\d{2}$", s) else s
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s):
        s = re.sub(r"[.,]", "", s)
    s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0


def words_to_number(tokens: list) -> float:
    """['dua','puluh','lima','ribu'] -> 25000. Mendukung digit campuran ('20','ribu')."""
    total = 0.0
    group = 0.0
    small = 0.0
    for tok in tokens:
        w = tok.lower()
        if re.fullmatch(r"\d+(?:[.,]\d+)*", w):
            small = _to_number(w)
        elif w in _UNITS:
            small = _UNITS[w]
        elif w == "setengah":
            small = 0.5
        elif w == "sepuluh":
            group += 10
        elif w == "sebelas":
            group += 11
        elif w == "seratus":
            group += 100
        elif w == "belas":
            group += 10 + small
            small = 0
        elif w == "puluh":
            group += small * 10
            small = 0
        elif w == "ratus":
            group += (small or 1) * 100
            small = 0
        elif w in ("ribu", "rb", "k"):
            total += ((group + small) or 1) * 1000
            group = small = 0
        elif w == "seribu":
            total += 1000
        elif w in ("juta", "jt"):
            total += ((group + small) or 1) * 1_000_000
            group = small = 0
        elif w == "sejuta":
            total += 1_000_000
    return total + group + small


def _tokenize(text: str) -> list:
    # pisahkan '20rb' -> '20','rb' agar seragam
    text = re.sub(r"(\d)\s*(rb|ribu|rbu|k|jt|juta)\b", r"\1 \2", text, flags=re.I)
    return re.findall(r"[#@+]?[\w./,'-]+", text)


def _is_number_token(tok: str) -> bool:
    w = tok.lower().strip(".,")
    return bool(re.fullmatch(r"\d+(?:[.,]\d+)*", w)) or w in _NUMBER_WORDS


def extract_amount(text: str):
    """Cari nominal di kalimat. Return (nilai_int, [indeks_token_yang_dipakai], tokens)."""
    tokens = _tokenize(text)
    spans = []
    i = 0
    while i < len(tokens):
        if _is_number_token(tokens[i]) and not tokens[i].startswith(("#", "@")):
            j = i
            while j < len(tokens) and (_is_number_token(tokens[j]) or tokens[j].lower() in _FILLER_WORDS):
                j += 1
            words = [t.strip(".,").lower() for t in tokens[i:j] if t.lower() not in _FILLER_WORDS]
            # 'k' sendirian / kata satuan tanpa angka bukan nominal
            if any(_is_number_token(w) and w not in ("k", "rb", "jt", "ribu", "juta", "belas", "puluh", "ratus")
                   for w in words):
                value = words_to_number(words)
                spans.append((value, list(range(i, j))))
            i = j
        else:
            i += 1
    # Sertakan kata 'rp' tepat sebelum angka
    if not spans:
        return 0, [], tokens
    value, idx = max(spans, key=lambda s: s[0])
    if idx and idx[0] > 0 and tokens[idx[0] - 1].lower() in _FILLER_WORDS:
        idx = [idx[0] - 1] + idx
    value = int(round(value))
    # Angka kecil tanpa satuan ("parkir 2") dianggap ribuan.
    if 0 < value < 1000:
        value *= 1000
    return value, idx, tokens


def guess_category(text: str, default: str = "Lainnya") -> str:
    t = (text or "").lower()
    best, best_len = default, 0
    for cat, words in CATEGORY_KEYWORDS.items():
        for w in words:
            if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", t) and len(w) > best_len:
                best, best_len = cat, len(w)
    return best


def _clean_title(tokens: list, drop: set) -> str:
    words = [t for k, t in enumerate(tokens) if k not in drop and not t.startswith(("#", "@"))]
    words = [w.lstrip("+") for w in words if w.lstrip("+")]
    while words and words[0].lower() in _LEADING_VERBS:
        words.pop(0)
    while words and words[-1].lower() in {"rp", "rupiah", "seharga", "harga", "sebesar"}:
        words.pop()
    title = " ".join(words).strip(" -,.")
    return (title[:1].upper() + title[1:]) if title else ""


def parse_quick_command(text: str) -> dict:
    """Contoh: 'Ayam geprek 20rb #makan @laparmata' -> transaksi siap simpan."""
    raw = (text or "").strip()
    amount, idx, tokens = extract_amount(raw)
    tags = [t[1:].lower() for t in tokens if t.startswith("#")]
    moods = [t[1:].lower() for t in tokens if t.startswith("@")]

    type_ = "expense"
    category = None
    for tag in tags:
        key = re.sub(r"[^a-z]", "", tag)
        if key in INCOME_TAGS:
            type_, category = "income", INCOME_TAGS[key]
        elif key in CATEGORY_TAGS and category is None:
            category = CATEGORY_TAGS[key]
    low = raw.lower()
    if raw.startswith("+") or re.search(r"\b(gaji|kiriman|uang saku|dapat|dapet|terima|transferan masuk)\b", low):
        type_ = "income"
    if type_ == "income" and category not in INCOME_CATEGORIES:
        if re.search(r"gaji|part.?time|freelance|honor", low):
            category = "Part-time"
        elif "beasiswa" in low:
            category = "Beasiswa"
        elif re.search(r"kiriman|saku|ortu|orang tua|mama|papa|ibu|ayah", low):
            category = "Uang Saku"
        else:
            category = "Pemasukan Lain"

    mood = None
    for m in moods:
        key = re.sub(r"[^a-z]", "", m)
        if key in MOOD_TAGS:
            mood = MOOD_TAGS[key]
            break

    title = _clean_title(tokens, set(idx))
    if category is None:
        category = guess_category(title or raw)
    if not title:
        title = category

    return {
        "title": title,
        "amount": amount,
        "type": type_,
        "category": category,
        "mood": mood,
        "valid": amount > 0,
        "message": None if amount > 0 else "Nominal belum terbaca. Contoh: 'Ayam geprek 20rb #makan @laparmata'",
    }


def parse_voice_text(text: str) -> dict:
    """Ucapan bebas: 'Beli ayam geprek dua puluh ribu' -> 20000, kategori Makan."""
    cleaned = (text or "").strip()
    # Hilangkan kata 'koma' dari hasil dikte -> '1 koma 5 juta' = '1,5 juta'
    cleaned = re.sub(r"(\d)\s+koma\s+(\d)", r"\1,\2", cleaned, flags=re.I)
    result = parse_quick_command(cleaned)
    # Tebak mood dari ucapan
    low = cleaned.lower()
    if result["mood"] is None:
        if re.search(r"lapar mata|khilaf|iseng|diskon|promo", low):
            result["mood"] = "Lapar Mata"
        elif re.search(r"traktir|nongkrong|patungan", low):
            result["mood"] = "Traktir/Nongkrong"
        elif re.search(r"nugas|ngerjain tugas", low):
            result["mood"] = "Nugas di Kafe"
        elif re.search(r"stres|stress|deadline|pusing", low):
            result["mood"] = "Stres Tugas"
    result["transcript"] = text
    if not result["valid"]:
        result["message"] = "Nominal belum terdengar jelas. Coba ucapkan: 'Beli ayam geprek dua puluh ribu'."
    return result


# ---------------------------------------------------------------------------
# Tagihan mendatang
# ---------------------------------------------------------------------------
def bill_to_dict(b: Bill, today: dt.date = None) -> dict:
    today = today or dt.date.today()
    days_left = (b.due_date - today).days
    if b.is_paid:
        countdown, urgency = "Lunas", "paid"
    elif days_left < 0:
        countdown, urgency = f"Terlambat {abs(days_left)} hari", "overdue"
    elif days_left == 0:
        countdown, urgency = "Hari ini", "today"
    else:
        countdown = f"H-{days_left}"
        urgency = "soon" if days_left <= 3 else ("week" if days_left <= 7 else "later")
    return {
        "id": b.id,
        "name": b.name,
        "amount": b.amount,
        "due_date": b.due_date.isoformat(),
        "due_label": format_tanggal(b.due_date),
        "category": b.category,
        "emoji": CATEGORY_EMOJI.get(b.category, "✨"),
        "is_recurring": bool(b.is_recurring),
        "is_paid": bool(b.is_paid),
        "days_left": days_left,
        "countdown": countdown,
        "urgency": urgency,
    }


def bills_overview(db: Session, uid=None) -> dict:
    today = dt.date.today()
    unpaid = scoped(db, Bill, uid).filter(Bill.is_paid.is_(False)).order_by(Bill.due_date.asc()).all()
    paid = scoped(db, Bill, uid).filter(Bill.is_paid.is_(True)).order_by(Bill.paid_at.desc()).limit(8).all()
    horizon = today + dt.timedelta(days=30)
    reserved = sum(b.amount for b in unpaid if b.due_date <= horizon)
    return {
        "upcoming": [bill_to_dict(b, today) for b in unpaid],
        "paid": [bill_to_dict(b, today) for b in paid],
        "reserved_30d": reserved,
        "total_unpaid": sum(b.amount for b in unpaid),
        "overdue_count": sum(1 for b in unpaid if b.due_date < today),
        "due_this_week": sum(1 for b in unpaid if 0 <= (b.due_date - today).days <= 7),
    }


def pay_bill(db: Session, bill: Bill) -> Transaction:
    """Tandai lunas -> catat ke pengeluaran -> buat tagihan bulan depan (jika rutin)."""
    today = dt.date.today()
    trx = Transaction(
        user_id=bill.user_id, date=today, title=bill.name, amount=bill.amount, type="expense",
        category=bill.category, mood="Butuh", source="bill",
        note=f"Pelunasan tagihan jatuh tempo {format_tanggal(bill.due_date)}",
    )
    db.add(trx)
    db.flush()
    bill.is_paid = True
    bill.paid_at = dt.datetime.now()
    bill.transaction_id = trx.id
    if bill.is_recurring:
        db.add(Bill(user_id=bill.user_id, name=bill.name, amount=bill.amount,
                    due_date=add_months(bill.due_date, 1),
                    category=bill.category, is_recurring=True))
    db.commit()
    db.refresh(trx)
    return trx


def preset_to_dict(p: Preset) -> dict:
    return {"id": p.id, "label": p.label, "emoji": p.emoji, "amount": p.amount,
            "category": p.category, "mood": p.mood, "sort_order": p.sort_order}


# ---------------------------------------------------------------------------
# Scan struk & screenshot QRIS (Pillow + Tesseract, fallback simulasi cerdas)
# ---------------------------------------------------------------------------
PROVIDERS = {
    "GoPay": ["gopay", "gojek"],
    "DANA": ["dana"],
    "OVO": ["ovo"],
    "ShopeePay": ["shopeepay", "shopee pay", "shopee"],
    "LinkAja": ["linkaja"],
    "BCA": ["bca", "mybca", "livin by bca"],
    "Mandiri": ["livin", "mandiri"],
    "BRI": ["brimo", "bri"],
    "BNI": ["bni", "wondr"],
    "Bank Jago": ["jago"],
    "SeaBank": ["seabank"],
}
_MONEY_RE = re.compile(r"(?:rp\.?\s*)?(\d{1,3}(?:[.,]\d{3})+|\d{3,9})(?:[.,]\d{2})?(?!\d)", re.I)
_TOTAL_KEYS = [("total bayar", 10), ("total pembayaran", 10), ("grand total", 10), ("total tagihan", 9),
               ("jumlah pembayaran", 9), ("nominal", 8), ("total", 7), ("jumlah", 6), ("amount", 6),
               ("pembayaran berhasil", 5), ("bayar", 4), ("tagihan", 4)]
_EXCLUDE_KEYS = ["kembali", "kembalian", "change", "tunai", "cash", "diskon", "hemat", "saldo", "subtotal",
                 "sub total", "ppn", "pajak", "biaya admin", "no.", "ref", "id transaksi", "telp", "npwp"]
_BULAN_PENDEK = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "mei": 5, "may": 5, "jun": 6, "jul": 7, "agu": 8,
                 "agt": 8, "aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "des": 12, "dec": 12}
SIM_MERCHANTS = {
    "GoPay": ["Kopi Kenangan", "GoFood - Ayam Geprek Bensu", "GoRide"],
    "DANA": ["Warmindo Barokah", "Fotocopy Berkah Jaya", "Indomaret"],
    "OVO": ["Grab", "Janji Jiwa", "Alfamart"],
    "ShopeePay": ["ShopeeFood - Seblak Jeletot", "Shopee", "Mie Gacoan"],
    "Struk Belanja": ["Indomaret", "Alfamart", "Kantin Fakultas", "Fotocopy Berkah Jaya"],
}


def _tesseract():
    """Kembalikan modul pytesseract jika program Tesseract terpasang, selain itu None."""
    try:
        import os
        import pytesseract
    except ImportError:
        return None
    if os.name == "nt":
        for p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                  r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
            if os.path.exists(p):
                pytesseract.pytesseract.tesseract_cmd = p
                break
    try:
        pytesseract.get_tesseract_version()
        return pytesseract
    except Exception:
        return None


def _money_values(line: str) -> list:
    vals = []
    for m in _MONEY_RE.finditer(line):
        num = m.group(1)
        if re.fullmatch(r"\d{3,9}", num) and not m.group(0).lower().startswith("rp") and len(num) < 4:
            continue
        v = int(re.sub(r"[.,]", "", num))
        if 500 <= v <= 50_000_000:
            vals.append(v)
    return vals


def detect_provider(text: str) -> str:
    low = (text or "").lower()
    for name, keys in PROVIDERS.items():
        for k in keys:
            if re.search(r"(?<![a-z])" + re.escape(k) + r"(?![a-z])", low):
                return name
    return "QRIS" if "qris" in low else "Struk Belanja"


def _parse_date(text: str):
    today = dt.date.today()
    candidates = []
    for d, m, y in re.findall(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})\b", text):
        candidates.append((int(d), int(m), int(y)))
    for d, mon, y in re.findall(r"\b(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{4})\b", text):
        if mon.lower()[:3] in _BULAN_PENDEK:
            candidates.append((int(d), _BULAN_PENDEK[mon.lower()[:3]], int(y)))
    for d, m, y in candidates:
        if y < 100:
            y += 2000
        try:
            value = dt.date(y, m, d)
        except ValueError:
            continue
        if today - dt.timedelta(days=90) <= value <= today:
            return value
    return None


def parse_receipt_text(text: str) -> dict:
    """Ekstrak nominal, merchant, provider, dan tanggal dari teks OCR."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    best_amount, best_score = None, -1
    for i, line in enumerate(lines):
        low = line.lower()
        if any(k in low for k in _EXCLUDE_KEYS):
            continue
        for key, weight in _TOTAL_KEYS:
            if key in low:
                vals = _money_values(line)
                if not vals and i + 1 < len(lines) and not any(k in lines[i + 1].lower() for k in _EXCLUDE_KEYS):
                    vals = _money_values(lines[i + 1])
                if vals and weight > best_score:
                    best_amount, best_score = max(vals), weight
                break
    if best_amount is None:
        rp_vals = []
        all_vals = []
        for line in lines:
            low = line.lower()
            if any(k in low for k in _EXCLUDE_KEYS):
                continue
            vals = _money_values(line)
            all_vals += vals
            if "rp" in low:
                rp_vals += vals
        pool = rp_vals or all_vals
        best_amount = max(pool) if pool else None

    provider = detect_provider(text)
    merchant = None
    for i, line in enumerate(lines):
        m = re.search(r"(?:bayar ke|pembayaran ke|transfer ke|dibayar ke|merchant|penerima|nama toko|toko)"
                      r"\s*[:\-]?\s*(.*)", line, re.I)
        if m:
            name = m.group(1).strip(" :-")
            if not name and i + 1 < len(lines):
                name = lines[i + 1]
            if name and re.search(r"[A-Za-z]{3}", name):
                merchant = name
                break
    if merchant is None:
        provider_words = {k for keys in PROVIDERS.values() for k in keys} | {"qris", "struk", "receipt"}
        for line in lines[:6]:
            clean = re.sub(r"[^A-Za-z0-9 &'.-]", "", line).strip()
            if (len(re.findall(r"[A-Za-z]", clean)) >= 3 and clean.lower() not in provider_words
                    and not re.search(r"\d{2}[:/]\d{2}", clean)
                    and not re.search(r"berhasil|sukses|transaksi|pembayaran|total", clean, re.I)):
                merchant = clean
                break
    merchant = (merchant or "").strip()[:60]
    return {
        "amount": best_amount,
        "merchant": merchant or None,
        "provider": provider,
        "date": _parse_date(text or ""),
    }


def _dominant_hue_provider(img) -> str:
    """Tebak e-wallet dari warna dominan screenshot (dipakai saat OCR tidak tersedia)."""
    import colorsys

    small = img.convert("RGB").resize((48, 48))
    buckets = {}
    for r, g, b in small.getdata():
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if s < 0.35 or v < 0.25:
            continue
        deg = int(h * 360)
        if deg < 40 or deg >= 340:
            name = "ShopeePay"
        elif 80 <= deg < 160:
            name = "GoPay"
        elif 160 <= deg < 200:
            name = "GoPay"
        elif 200 <= deg < 240:
            name = "DANA"
        elif 240 <= deg < 300:
            name = "OVO"
        else:
            continue
        buckets[name] = buckets.get(name, 0) + 1
    if not buckets or max(buckets.values()) < 40:
        return "Struk Belanja"
    return max(buckets, key=buckets.get)


def process_receipt(data: bytes, filename: str = "") -> dict:
    """Pipeline scan: validasi gambar -> OCR (jika ada) -> parser -> fallback simulasi."""
    import hashlib

    from PIL import Image, ImageOps, UnidentifiedImageError

    if not data:
        raise ValueError("File kosong. Coba paste (Ctrl+V) atau unggah ulang gambarnya.")
    if len(data) > 10 * 1024 * 1024:
        raise ValueError("Ukuran gambar maksimal 10 MB.")
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError):
        raise ValueError("File bukan gambar yang valid (gunakan JPG/PNG/WebP).")
    img = ImageOps.exif_transpose(img)

    engine = "simulasi"
    raw_text = ""
    parsed = {"amount": None, "merchant": None, "provider": None, "date": None}

    tess = _tesseract()
    if tess is not None:
        try:
            gray = ImageOps.autocontrast(img.convert("L"))
            if gray.width < 1000:
                ratio = 1000 / gray.width
                gray = gray.resize((1000, max(1, int(gray.height * ratio))))
            langs = tess.get_languages(config="")
            lang = "ind+eng" if "ind" in langs else "eng"
            raw_text = tess.image_to_string(gray, lang=lang, timeout=25)
            parsed = parse_receipt_text(raw_text)
            engine = "tesseract"
        except Exception:
            engine = "simulasi"

    # Petunjuk dari nama file, mis. 'qris_gopay_25000.png' atau 'struk-18rb.jpg'
    stem = re.sub(r"\.[A-Za-z0-9]+$", "", filename or "").lower()
    if not parsed["amount"] and stem:
        hint = re.search(r"(\d[\d.,]*)\s*(rb|ribu|k|jt|juta)(?![a-z])", stem)
        rp_hint = re.search(r"rp[\s_-]*(\d[\d.,]*)", stem)
        if hint:
            parsed["amount"] = int(_to_number(hint.group(1), hint.group(2))) or None
        elif rp_hint:
            parsed["amount"] = int(_to_number(rp_hint.group(1))) or None
    if not parsed["provider"] or parsed["provider"] == "Struk Belanja":
        hinted = detect_provider(stem.replace("_", " "))
        parsed["provider"] = hinted if hinted != "Struk Belanja" else _dominant_hue_provider(img)

    simulated_fields = []
    digest = int(hashlib.md5(data).hexdigest(), 16)
    if not parsed["amount"]:
        parsed["amount"] = [12000, 15000, 18000, 20000, 22000, 25000, 27500, 32000, 45000][digest % 9]
        simulated_fields.append("nominal")
    if not parsed["merchant"]:
        pool = SIM_MERCHANTS.get(parsed["provider"], SIM_MERCHANTS["Struk Belanja"])
        parsed["merchant"] = pool[(digest // 7) % len(pool)]
        simulated_fields.append("merchant")

    category = guess_category(f"{parsed['merchant']} {raw_text}", default="Lainnya")
    if category == "Lainnya":
        category = guess_category(parsed["merchant"], default="Makan")
    tx_date = parsed["date"] or dt.date.today()

    if engine == "tesseract" and not simulated_fields:
        confidence, notice = 0.9, "Terbaca otomatis oleh OCR. Cek sekilas lalu simpan."
    elif engine == "tesseract":
        confidence = 0.6
        notice = f"OCR kurang yakin pada: {', '.join(simulated_fields)}. Silakan koreksi sebelum simpan."
    else:
        confidence = 0.35
        notice = ("Mode simulasi cerdas (Tesseract OCR belum terpasang). Nominal & merchant ditebak — "
                  "periksa lalu koreksi sebelum menyimpan.")

    return {
        "title": parsed["merchant"],
        "merchant": parsed["merchant"],
        "amount": int(parsed["amount"]),
        "category": category,
        "provider": parsed["provider"],
        "date": tx_date.isoformat(),
        "engine": engine,
        "confidence": confidence,
        "simulated_fields": simulated_fields,
        "notice": notice,
        "raw_text": raw_text[:1500],
        "image": {"width": img.width, "height": img.height},
    }


# ---------------------------------------------------------------------------
# Peta aliran uang (Sankey), Insight, dan Kalkulator "Sebelum Checkout"
# ---------------------------------------------------------------------------
def cashflow_data(db: Session, year: int, month: int, uid=None) -> dict:
    s = monthly_summary(db, year, month, uid)
    rows = get_month_transactions(db, year, month, uid)
    incomes = {}
    for t in rows:
        if t.type == "income":
            incomes[t.category] = incomes.get(t.category, 0) + t.amount

    labels, colors = [], []
    links = {"source": [], "target": [], "value": [], "color": []}

    def node(label, color):
        labels.append(label)
        colors.append(color)
        return len(labels) - 1

    hub = None
    income_nodes = []
    for cat, amount in sorted(incomes.items(), key=lambda x: -x[1]):
        income_nodes.append((node(f"{CATEGORY_EMOJI.get(cat, '')} {cat}", "#C5A059"), amount))
    deficit = s["expense"] - s["income"]
    if deficit > 0:
        income_nodes.append((node("⚠️ Tekor / Saldo Lama", "#DC2626"), deficit))
    hub = node("💳 Dompet Bulan Ini", "#121316")
    for idx, amount in income_nodes:
        links["source"].append(idx)
        links["target"].append(hub)
        links["value"].append(amount)
        links["color"].append("rgba(197,160,89,0.35)" if labels[idx].find("Tekor") < 0 else "rgba(220,38,38,0.30)")

    top_name = s["top_category"]["category"] if s["top_category"] else None
    for c in s["categories"]:
        is_top = c["category"] == top_name
        color = "#DC2626" if is_top else ("#059669" if c["category"] == "Tabungan" else "#78716C")
        idx = node(f"{c['emoji']} {c['category']}", color)
        links["source"].append(hub)
        links["target"].append(idx)
        links["value"].append(c["amount"])
        links["color"].append("rgba(220,38,38,0.35)" if is_top else
                              ("rgba(5,150,105,0.30)" if c["category"] == "Tabungan" else "rgba(120,113,108,0.22)"))
    if s["balance"] > 0:
        idx = node("✨ Sisa Saldo", "#059669")
        links["source"].append(hub)
        links["target"].append(idx)
        links["value"].append(s["balance"])
        links["color"].append("rgba(5,150,105,0.30)")

    return {
        "month": s["month"],
        "label": s["label"],
        "nodes": {"label": labels, "color": colors},
        "links": links,
        "top_category": s["top_category"],
        "income": s["income"],
        "expense": s["expense"],
        "balance": s["balance"],
        "empty": s["income"] == 0 and s["expense"] == 0,
    }


def generate_insights(db: Session, year: int, month: int, uid=None) -> list:
    s = monthly_summary(db, year, month, uid)
    rows = get_month_transactions(db, year, month, uid)
    insights = []
    flexible_expense = sum(c["amount"] for c in s["categories"] if c["category"] not in ("Kos", "Tabungan"))

    if s["transaction_count"] == 0:
        return [{"tone": "info", "icon": "🌱", "title": "Belum ada data bulan ini",
                 "body": "Catat beberapa transaksi dulu, insight akan muncul otomatis."}]

    leaks = [m for m in s["moods"] if m["mood"] != "Butuh"]
    if leaks and flexible_expense:
        m = leaks[0]
        pct = round(m["amount"] / flexible_expense * 100)
        insights.append({
            "tone": "danger" if pct >= 25 else "warning", "icon": "🕳️",
            "title": f"Kebocoran terbesar: {m['mood']}",
            "body": (f"Pemicu '{m['mood']}' menyedot {format_rupiah(m['amount'])} ({pct}% dari pengeluaran "
                     f"fleksibel) lewat {m['count']} transaksi. Pangkas separuhnya = hemat "
                     f"{format_rupiah(m['amount'] // 2)}."),
        })

    top = s["top_category"]
    if top and flexible_expense:
        pct = round(top["amount"] / flexible_expense * 100)
        insights.append({
            "tone": "warning" if pct >= 35 else "info", "icon": top["emoji"],
            "title": f"Pos paling boros: {top['category']}",
            "body": f"{format_rupiah(top['amount'])} habis di {top['category']} ({pct}% di luar kos & tabungan), "
                    f"total {top['count']} kali transaksi.",
        })

    kopi = [t for t in rows if t.type == "expense" and t.category == "Kopi & Nongkrong"]
    if len(kopi) >= 5:
        total = sum(t.amount for t in kopi)
        insights.append({
            "tone": "info", "icon": "☕", "title": f"{len(kopi)}x ngopi & nongkrong bulan ini",
            "body": f"Totalnya {format_rupiah(total)}. Bawa tumbler & seduh sendiri 2x seminggu bisa "
                    f"menghemat sekitar {format_rupiah(int(total * 0.3))}.",
        })

    weekend, weekday = {}, {}
    for t in rows:
        if is_daily_spend(t):
            bucket = weekend if t.date.weekday() >= 5 else weekday
            bucket[t.date] = bucket.get(t.date, 0) + t.amount
    if weekend and weekday:
        avg_we = sum(weekend.values()) / len(weekend)
        avg_wd = sum(weekday.values()) / len(weekday)
        if avg_we > avg_wd * 1.3:
            insights.append({
                "tone": "warning", "icon": "📅", "title": "Efek akhir pekan",
                "body": f"Rata-rata jajan Sabtu–Minggu {format_rupiah(avg_we)}/hari, "
                        f"{round(avg_we / avg_wd, 1)}x lipat hari kuliah ({format_rupiah(avg_wd)}).",
            })

    if s["days_over_limit"]:
        insights.append({
            "tone": "danger" if s["days_over_limit"] >= 5 else "warning", "icon": "🚨",
            "title": f"{s['days_over_limit']} hari melewati limit",
            "body": f"Dari {s['days_elapsed']} hari berjalan, {s['days_over_limit']} hari jajanmu melewati "
                    f"{format_rupiah(s['daily_limit'])}.",
        })

    night = s["night"]
    if night["count"] and (night["share"] >= 8 or night["impulsive_count"] >= 2):
        insights.append({
            "tone": "danger" if night["impulsive_count"] >= 3 else "warning", "icon": "🌙",
            "title": f"Jam rawan {NIGHT_START_HOUR:02d}.00–{NIGHT_END_HOUR:02d}.00",
            "body": (f"{night['count']} transaksi ({format_rupiah(night['amount'])}, {night['share']}% pengeluaran "
                     f"fleksibel) terjadi larut malam, {night['impulsive_count']} di antaranya belanja impulsif "
                     f"({format_rupiah(night['impulsive_amount'])}). Aturan baru: checkout malam = putuskan besok pagi."),
        })

    today = dt.date.today()
    if (year, month) == (today.year, today.month):
        a = adaptive_budget(db, uid, today)
        if a["active"] and (a["shortfall_days"] > 0 or a["available"] <= 0):
            insights.append({
                "tone": "danger", "icon": "📉", "title": "Prediksi uang habis sebelum kiriman",
                "body": a["message"],
            })
        elif a["active"] and a["lowered"]:
            insights.append({"tone": "warning", "icon": "🎯", "title": "Limit Adaptif aktif", "body": a["message"]})
        elif a["active"]:
            insights.append({"tone": "good", "icon": "🌿", "title": "Aman sampai kiriman berikutnya",
                             "body": a["message"]})

    if not insights:
        insights.append({"tone": "good", "icon": "🌿", "title": "Pola belanjamu sehat",
                         "body": "Belum terlihat kebocoran berarti. Pertahankan!"})
    order = {"danger": 0, "warning": 1, "info": 2, "good": 3}
    insights.sort(key=lambda x: order.get(x["tone"], 9))
    return insights[:6]


def checkout_calculator(db: Session, price: int, item_name: str = "", uid=None, now: dt.datetime = None) -> dict:
    settings = get_settings(db, uid)
    now = now or dt.datetime.now()
    today = dt.date.today()
    s = monthly_summary(db, today.year, today.month, uid)
    adaptive = adaptive_budget(db, uid, today)
    daily_limit = max(adaptive["effective_limit"], 1)
    allowance = max(settings.monthly_allowance or 0, s["income"], 1)

    since = today - dt.timedelta(days=30)
    makan = scoped(db, Transaction, uid).filter(Transaction.date >= since, Transaction.type == "expense",
                                                Transaction.category == "Makan").all()
    avg_food = round(sum(t.amount for t in makan) / 30) if makan else int(daily_limit * 0.6)
    avg_food = max(avg_food, 1)

    if adaptive["active"]:
        reserved = adaptive["reserved_bills"]
        safe_to_spend = adaptive["free_now"]
    else:
        unpaid = scoped(db, Bill, uid).filter(Bill.is_paid.is_(False),
                                              Bill.due_date <= today + dt.timedelta(days=30)).all()
        reserved = sum(b.amount for b in unpaid)
        safe_to_spend = s["balance"] - reserved

    days_budget = price / daily_limit
    days_food = price / avg_food
    pct_allowance = price / allowance * 100

    def fmt_days(x):
        return f"{x:.1f}".replace(".", ",").replace(",0", "") if x < 10 else str(int(round(x)))

    if price > safe_to_spend:
        level, verdict = "danger", "Tunda dulu"
        advice = ("Harga ini melebihi saldo aman setelah dikurangi tagihan. Membeli sekarang berarti memakai "
                  "uang kos/tagihan.")
    elif pct_allowance >= 30:
        level, verdict = "danger", "Sangat berat"
        advice = "Pakai aturan 7 hari: masukkan ke wishlist, kalau minggu depan masih ingin, baru pertimbangkan."
    elif pct_allowance >= 15:
        level, verdict = "warning", "Pikirkan lagi"
        advice = "Terapkan aturan 72 jam dan cek apakah ada alternatif lebih murah / bekas."
    elif pct_allowance >= 5:
        level, verdict = "info", "Masih wajar"
        advice = "Boleh, asal sudah masuk rencana dan bukan karena lapar mata."
    else:
        level, verdict = "good", "Ringan"
        advice = "Aman untuk dompet. Tetap catat ya!"

    night = night_status(settings, now)
    if night["active"]:
        if level in ("good", "info"):
            level = "warning"
        verdict = "Putuskan besok pagi"
        advice = (f"Sekarang jam {night['time']} (jam rawan {night['window']}). Keputusan belanja malam hari "
                  f"lebih sering impulsif. Simpan di keranjang dulu, cek lagi besok pagi. " + advice)

    name = item_name.strip() or "barang"
    return {
        "price": price,
        "item_name": name,
        "headline": f"Harga {name} {format_rupiah(price)} ini setara dengan {fmt_days(days_budget)} hari "
                    f"jatah jajanmu!",
        "days_of_daily_budget": round(days_budget, 1),
        "days_of_food": round(days_food, 1),
        "avg_food_per_day": avg_food,
        "percent_of_allowance": round(pct_allowance, 1),
        "allowance": allowance,
        "daily_limit": daily_limit,
        "equivalents": [
            {"emoji": "🍛", "label": "porsi makan kantin", "count": round(price / 15000, 1)},
            {"emoji": "☕", "label": "gelas kopi susu", "count": round(price / 18000, 1)},
            {"emoji": "🛵", "label": "kali naik ojol", "count": round(price / 12000, 1)},
        ],
        "safe_to_spend": safe_to_spend,
        "after_purchase": safe_to_spend - price,
        "reserved_bills": reserved,
        "level": level,
        "verdict": verdict,
        "advice": advice,
        "night": night,
        "adaptive_lowered": adaptive["lowered"],
        "target_limit": adaptive["target_limit"],
    }
