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
