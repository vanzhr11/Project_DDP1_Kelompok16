"""
ClearSpend — Personal Finance Web App untuk Mahasiswa.

Jalankan:  uvicorn main:app --reload
Buka:      http://127.0.0.1:8000
"""
import datetime as dt
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

import utils
from database import Base, SessionLocal, engine, get_db
from models import Transaction
from fastapi import HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.filters["rupiah"] = utils.format_rupiah


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Buat tabel + isi data dummy otomatis saat pertama kali dijalankan
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        utils.seed_database(db)
    finally:
        db.close()
    yield


app = FastAPI(title="ClearSpend", version="1.0.0", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Halaman (Jinja2)
# ---------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    return templates.TemplateResponse(request, "landing.html", {"page": "landing"})


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    settings = utils.get_settings(db)
    today = dt.date.today()
    context = {
        "page": "dashboard",
        "settings": settings,
        "today_label": f"{utils.HARI_ID[today.weekday()]}, {utils.format_tanggal(today)}",
        "expense_categories": utils.EXPENSE_CATEGORIES,
        "income_categories": utils.INCOME_CATEGORIES,
        "moods": utils.MOODS,
        "category_emoji": utils.CATEGORY_EMOJI,
    }
    rows = db.query(Transaction).order_by(Transaction.date.desc(), Transaction.id.desc()).limit(8).all()
    today_spent = sum(
        t.amount for t in db.query(Transaction).filter(Transaction.date == today).all()
        if t.type == "expense" and t.category not in utils.NON_DAILY_CATEGORIES
    )
    context.update({"recent": rows, "today_spent": today_spent})
    return templates.TemplateResponse(request, "dashboard.html", context)


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "ClearSpend", "time": dt.datetime.now().isoformat(timespec="seconds")}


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


def _create_transaction(db: Session, data: TransactionIn) -> dict:
    type_ = data.type if data.type in ("expense", "income") else "expense"
    allowed = utils.INCOME_CATEGORIES if type_ == "income" else utils.EXPENSE_CATEGORIES
    category = data.category if data.category in allowed else allowed[-1]
    mood = data.mood if data.mood in utils.MOODS else None
    source = data.source if data.source in ("manual", "preset", "voice", "quickbar", "scan", "bill") else "manual"
    trx = Transaction(
        date=data.date or dt.date.today(),
        title=data.title.strip()[:120] or category,
        amount=int(data.amount),
        type=type_,
        category=category,
        mood=mood if type_ == "expense" else None,
        source=source,
        note=(data.note or "").strip() or None,
    )
    db.add(trx)
    db.commit()
    db.refresh(trx)
    return {"transaction": utils.transaction_to_dict(trx), "daily": utils.daily_status(db)}


# ---------------------------------------------------------------------------
# API: pengaturan, budget harian, transaksi, ringkasan bulanan
# ---------------------------------------------------------------------------
@app.get("/api/settings")
def read_settings(db: Session = Depends(get_db)):
    s = utils.get_settings(db)
    return {"user_name": s.user_name, "daily_limit": s.daily_limit, "monthly_allowance": s.monthly_allowance}


@app.put("/api/settings")
def update_settings(payload: SettingsIn, db: Session = Depends(get_db)):
    s = utils.get_settings(db)
    if payload.user_name is not None and payload.user_name.strip():
        s.user_name = payload.user_name.strip()
    if payload.daily_limit is not None:
        s.daily_limit = payload.daily_limit
    if payload.monthly_allowance is not None:
        s.monthly_allowance = payload.monthly_allowance
    db.commit()
    return {"user_name": s.user_name, "daily_limit": s.daily_limit, "monthly_allowance": s.monthly_allowance,
            "daily": utils.daily_status(db)}


class ResetIn(BaseModel):
    with_demo: bool = False


@app.post("/api/reset")
def reset_all_data(payload: ResetIn, db: Session = Depends(get_db)):
    """Kosongkan semua transaksi & tagihan (atau isi ulang data contoh)."""
    result = utils.reset_data(db, with_demo=payload.with_demo)
    result["daily"] = utils.daily_status(db)
    return result


@app.get("/api/daily-status")
def read_daily_status(db: Session = Depends(get_db)):
    return utils.daily_status(db)


@app.get("/api/overview")
def overview(db: Session = Depends(get_db)):
    today = dt.date.today()
    s = utils.get_settings(db)
    recent = db.query(Transaction).order_by(Transaction.date.desc(), Transaction.id.desc()).limit(8).all()
    return {
        "settings": {"user_name": s.user_name, "daily_limit": s.daily_limit,
                     "monthly_allowance": s.monthly_allowance},
        "daily": utils.daily_status(db),
        "month": utils.monthly_summary(db, today.year, today.month),
        "recent": [utils.transaction_to_dict(t) for t in recent],
    }


@app.get("/api/months")
def months(db: Session = Depends(get_db)):
    return utils.available_months(db)


@app.get("/api/transactions")
def list_transactions(
    month: Optional[str] = Query(None, description="Format YYYY-MM"),
    category: Optional[str] = None,
    mood: Optional[str] = None,
    type: Optional[str] = None,
    q: Optional[str] = None,
    db: Session = Depends(get_db),
):
    year, mon = utils.parse_month(month)
    rows = utils.filter_transactions(utils.get_month_transactions(db, year, mon), category, mood, type, q)
    return {
        "month": f"{year:04d}-{mon:02d}",
        "label": utils.month_label(year, mon),
        "count": len(rows),
        "total_expense": sum(t.amount for t in rows if t.type == "expense"),
        "total_income": sum(t.amount for t in rows if t.type == "income"),
        "items": [utils.transaction_to_dict(t) for t in rows],
    }


@app.post("/api/transactions", status_code=201)
def create_transaction(payload: TransactionIn, db: Session = Depends(get_db)):
    return _create_transaction(db, payload)


@app.delete("/api/transactions/{tx_id}")
def delete_transaction(tx_id: int, db: Session = Depends(get_db)):
    trx = db.get(Transaction, tx_id)
    if trx is None:
        raise HTTPException(status_code=404, detail="Transaksi tidak ditemukan")
    db.delete(trx)
    db.commit()
    return {"deleted": tx_id, "daily": utils.daily_status(db)}


@app.get("/api/monthly-summary")
def read_monthly_summary(month: Optional[str] = None, db: Session = Depends(get_db)):
    year, mon = utils.parse_month(month)
    return utils.monthly_summary(db, year, mon)


@app.get("/api/export/csv")
def export_csv(
    month: Optional[str] = None,
    category: Optional[str] = None,
    mood: Optional[str] = None,
    type: Optional[str] = None,
    q: Optional[str] = None,
    db: Session = Depends(get_db),
):
    year, mon = utils.parse_month(month)
    rows = utils.filter_transactions(utils.get_month_transactions(db, year, mon), category, mood, type, q)
    content = "﻿" + utils.build_csv(rows)  # BOM agar Excel membaca UTF-8 dengan benar
    filename = f"clearspend-{year:04d}-{mon:02d}.csv"
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
