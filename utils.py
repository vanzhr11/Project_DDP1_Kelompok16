"""
ClearSpend — logika bisnis: seeding data, analitik budget, parser
input cepat (Ctrl+K & suara), tagihan, OCR struk/QRIS, dan insight.
"""
import calendar
import csv
import datetime as dt
import io
import random
import re

from sqlalchemy.orm import Session

from models import Bill, Preset, Setting, Transaction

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


def get_settings(db: Session) -> Setting:
    settings = db.query(Setting).first()
    if settings is None:
        settings = Setting(user_name="Mahasiswa", daily_limit=50000, monthly_allowance=2000000)
        db.add(settings)
        db.commit()
        db.refresh(settings)
    return settings


# ---------------------------------------------------------------------------
# Seeding data dummy (dijalankan otomatis saat database masih kosong)
# ---------------------------------------------------------------------------
def seed_database(db: Session) -> bool:
    """Siapkan database baru: pengaturan default + tombol preset 1-tap.

    Transaksi dan tagihan sengaja DIKOSONGKAN, jadi saldo mulai dari Rp 0 dan
    pengguna mengisi sendiri. Data contoh untuk demo bisa diisi lewat
    Pengaturan -> "Isi Data Contoh".
    """
    if db.query(Setting).first() is not None:
        return False
    db.add(Setting(user_name="Mahasiswa", daily_limit=50000, monthly_allowance=2000000))
    db.add_all(_build_seed_presets())
    db.commit()
    return True


def _build_seed_bills(today: dt.date) -> list:
    return [
        Bill(name="Bayar Kos Bulanan", amount=850000, due_date=next_occurrence(2, today),
             category="Kos", is_recurring=True),
        Bill(name="Patungan WiFi Kos", amount=50000, due_date=next_occurrence(5, today),
             category="Langganan", is_recurring=True),
        Bill(name="Spotify Premium Student", amount=34990, due_date=next_occurrence(10, today),
             category="Langganan", is_recurring=True),
        Bill(name="iCloud+ 50GB", amount=15000, due_date=next_occurrence(20, today),
             category="Langganan", is_recurring=True),
        Bill(name="Uang Kas Himpunan", amount=25000, due_date=today + dt.timedelta(days=9),
             category="Lainnya", is_recurring=False),
        Bill(name="Iuran Kas Kelas", amount=10000, due_date=today - dt.timedelta(days=2),
             category="Lainnya", is_recurring=False),
    ]


def _build_seed_presets() -> list:
    return [
        Preset(label="Kopi", emoji="☕", amount=18000, category="Kopi & Nongkrong", sort_order=1),
        Preset(label="Makan Kantin", emoji="🍛", amount=15000, category="Makan", mood="Butuh", sort_order=2),
        Preset(label="Ojek Online", emoji="🛵", amount=12000, category="Transportasi", mood="Butuh", sort_order=3),
        Preset(label="Parkir", emoji="🅿️", amount=2000, category="Transportasi", mood="Butuh", sort_order=4),
        Preset(label="Print Tugas", emoji="🖨️", amount=5000, category="Tugas & Print", mood="Butuh", sort_order=5),
        Preset(label="Es Teh", emoji="🧋", amount=5000, category="Makan", sort_order=6),
    ]


def _build_seed_transactions(today: dt.date) -> list:
    rng = random.Random(2026)
    start = add_months(today.replace(day=1), -2)
    rows = []

    def tx(day, title, amount, category, mood=None, type_="expense", source="manual"):
        rows.append(
            Transaction(
                date=day, title=title, amount=int(amount), type=type_, category=category,
                mood=mood, source=source,
                created_at=dt.datetime.combine(day, dt.time(rng.randint(7, 22), rng.randint(0, 59))),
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

    day = start
    while day < today:
        dom = day.day
        weekend = day.weekday() >= 5

        if dom == 1:
            tx(day, "Kiriman uang saku dari Ortu", 2000000, "Uang Saku", type_="income")
        if dom == 15:
            tx(day, "Gaji part-time barista", 750000, "Part-time", type_="income")
        if dom == 2:
            tx(day, "Bayar Kos Bulanan", 850000, "Kos", mood="Butuh", source="bill")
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
            tx(day, t, a, "Makan", "Butuh")
        t, a = rng.choice(siang)
        tx(day, t, a, "Makan", rng.choice(["Butuh", "Butuh", "Lapar Mata"]))
        if rng.random() < 0.6:
            t, a = rng.choice(malam)
            tx(day, t, a, "Makan", rng.choice(["Butuh", "Lapar Mata", "Stres Tugas"]))
        if rng.random() < 0.35:
            t, a = rng.choice(kopi)
            tx(day, t, a, "Kopi & Nongkrong", rng.choice(["Nugas di Kafe", "Nugas di Kafe", "Lapar Mata"]))
        if rng.random() < 0.30:
            tx(day, rng.choice(["Gojek ke kampus", "Grab pulang malam", "Maxim ke perpus kota"]),
               rng.choice([10000, 12000, 15000, 18000]), "Transportasi", "Butuh")
        if rng.random() < 0.45:
            tx(day, "Parkir motor kampus", 2000, "Transportasi", "Butuh")
        if not weekend and rng.random() < 0.20:
            tx(day, rng.choice(["Print laporan praktikum", "Fotokopi modul", "Jilid makalah"]),
               rng.choice([3000, 5000, 8000, 12000]), "Tugas & Print", "Butuh")
        if weekend and rng.random() < 0.45:
            t, a = rng.choice(nongkrong)
            tx(day, t, a, "Hiburan" if "Nonton" in t or "Karaoke" in t else "Kopi & Nongkrong",
               "Traktir/Nongkrong")
        if rng.random() < 0.06:
            t, a = rng.choice(belanja)
            tx(day, t, a, "Belanja", "Lapar Mata")
        if rng.random() < 0.08:
            t, a = rng.choice(stres)
            tx(day, t, a, "Makan", "Stres Tugas")
        if rng.random() < 0.04:
            tx(day, "Isi bensin motor", 25000, "Transportasi", "Butuh")

        day += dt.timedelta(days=1)

    # Transaksi hari ini dibuat tetap (66% dari batas Rp 50.000) supaya
    # demo notifikasi peringatan & limit langsung terasa.
    if today.day == 1:
        tx(today, "Kiriman uang saku dari Ortu", 2000000, "Uang Saku", type_="income")
    if today.day == 15:
        tx(today, "Gaji part-time barista", 750000, "Part-time", type_="income")
    tx(today, "Nasi uduk + teh manis", 13000, "Makan", "Butuh")
    tx(today, "Es kopi susu gula aren", 20000, "Kopi & Nongkrong", "Nugas di Kafe")
    return rows


# ---------------------------------------------------------------------------
# Transaksi, budget harian & ringkasan bulanan
# ---------------------------------------------------------------------------
def transaction_to_dict(t: Transaction) -> dict:
    return {
        "id": t.id,
        "date": t.date.isoformat(),
        "date_label": f"{t.date.day} {BULAN_ID[t.date.month][:3]}",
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


def get_month_transactions(db: Session, year: int, month: int) -> list:
    start, end = month_bounds(year, month)
    return (
        db.query(Transaction)
        .filter(Transaction.date >= start, Transaction.date < end)
        .order_by(Transaction.date.desc(), Transaction.id.desc())
        .all()
    )


def daily_status(db: Session, day: dt.date = None) -> dict:
    """Status 'Daily Budget Guard' + pesan notifikasi pintar."""
    day = day or dt.date.today()
    settings = get_settings(db)
    limit = max(int(settings.daily_limit or 0), 1)
    rows = db.query(Transaction).filter(Transaction.date == day).all()
    spent = sum(t.amount for t in rows if is_daily_spend(t))
    remaining = limit - spent
    percent = round(spent / limit * 100, 1)

    if percent >= 100:
        level = "over"
        if spent == limit:
            message = f"🚨 Limit Harian Tercapai! Jatah jajanmu hari ini sudah habis ({format_rupiah(limit)})."
        else:
            message = (f"🚨 Limit Harian Terlewati! Pengeluaranmu hari ini lebih {format_rupiah(spent - limit)} "
                       f"dari target {format_rupiah(limit)}.")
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
        "spent": spent,
        "remaining": remaining,
        "percent": percent,
        "level": level,
        "message": message,
        "count": len([t for t in rows if is_daily_spend(t)]),
    }


def monthly_summary(db: Session, year: int, month: int) -> dict:
    settings = get_settings(db)
    rows = get_month_transactions(db, year, month)
    start, end = month_bounds(year, month)
    today = dt.date.today()
    days_in_month = (end - start).days

    income = sum(t.amount for t in rows if t.type == "income")
    expense = sum(t.amount for t in rows if t.type == "expense")

    by_cat = {}
    by_mood = {}
    daily = [0] * days_in_month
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

    summary = {
        "month": f"{year:04d}-{month:02d}",
        "label": month_label(year, month),
        "income": income,
        "expense": expense,
        "balance": income - expense,
        "categories": categories,
        "moods": moods,
        "daily": [{"day": i + 1, "amount": v} for i, v in enumerate(daily)],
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


def available_months(db: Session) -> list:
    today = dt.date.today()
    first = db.query(Transaction).order_by(Transaction.date.asc()).first()
    last = db.query(Transaction).order_by(Transaction.date.desc()).first()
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
    writer.writerow(["Tanggal", "Keterangan", "Jenis", "Kategori", "Mood", "Sumber Input", "Nominal (Rp)"])
    for t in sorted(rows, key=lambda r: (r.date, r.id)):
        writer.writerow([
            t.date.isoformat(),
            t.title,
            "Pemasukan" if t.type == "income" else "Pengeluaran",
            t.category,
            t.mood or "",
            t.source,
            t.amount if t.type == "income" else -t.amount,
        ])
    return buf.getvalue()


def reset_data(db: Session, with_demo: bool = False) -> dict:
    """Hapus semua transaksi & tagihan. Pengaturan dan preset tetap disimpan.

    with_demo=True -> isi ulang dengan data contoh mahasiswa.
    """
    removed = 0
    for model in (Transaction, Bill):
        for row in db.query(model).all():
            db.delete(row)
            removed += 1
    db.commit()
    if with_demo:
        today = dt.date.today()
        db.add_all(_build_seed_transactions(today))
        db.add_all(_build_seed_bills(today))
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


def bills_overview(db: Session) -> dict:
    today = dt.date.today()
    unpaid = db.query(Bill).filter(Bill.is_paid.is_(False)).order_by(Bill.due_date.asc()).all()
    paid = db.query(Bill).filter(Bill.is_paid.is_(True)).order_by(Bill.paid_at.desc()).limit(8).all()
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
        date=today, title=bill.name, amount=bill.amount, type="expense",
        category=bill.category, mood="Butuh", source="bill",
        note=f"Pelunasan tagihan jatuh tempo {format_tanggal(bill.due_date)}",
    )
    db.add(trx)
    db.flush()
    bill.is_paid = True
    bill.paid_at = dt.datetime.now()
    bill.transaction_id = trx.id
    if bill.is_recurring:
        db.add(Bill(name=bill.name, amount=bill.amount, due_date=add_months(bill.due_date, 1),
                    category=bill.category, is_recurring=True))
    db.commit()
    db.refresh(trx)
    return trx


def preset_to_dict(p: Preset) -> dict:
    return {"id": p.id, "label": p.label, "emoji": p.emoji, "amount": p.amount,
            "category": p.category, "mood": p.mood, "sort_order": p.sort_order}
