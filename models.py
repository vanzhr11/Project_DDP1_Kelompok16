"""
ClearSpend — model tabel database (SQLAlchemy ORM).

Tabel:
- users         : akun (login Google) + satu akun "tamu" untuk mode tanpa login
- settings      : pengaturan per akun (batas jajan, tanggal kiriman, limit adaptif, jam rawan)
- transactions  : semua uang masuk & keluar
- bills         : tagihan mendatang (kos, WiFi, kas himpunan, langganan)
- presets       : tombol 1-tap untuk pengeluaran rutin
"""
import datetime as dt

from sqlalchemy import Boolean, Column, Date, DateTime, Integer, String, Text

from database import Base

GUEST_SUB = "local-guest"  # penanda akun tamu (mode tanpa login)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    google_sub = Column(String(64), nullable=False, unique=True, index=True)  # ID unik dari Google
    email = Column(String(120), nullable=True)
    name = Column(String(120), nullable=True)
    picture = Column(String(300), nullable=True)
    created_at = Column(DateTime, nullable=False, default=dt.datetime.now)
    last_login = Column(DateTime, nullable=True)


class Setting(Base):
    __tablename__ = "settings"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=True, index=True)
    user_name = Column(String(60), nullable=False, default="Mahasiswa")
    daily_limit = Column(Integer, nullable=False, default=50000)
    monthly_allowance = Column(Integer, nullable=False, default=2000000)
    payday_day = Column(Integer, nullable=False, default=1)  # tanggal kiriman/uang saku masuk
    adaptive_limit = Column(Boolean, nullable=False, default=True)  # limit harian menyesuaikan saldo
    night_guard = Column(Boolean, nullable=False, default=True)  # peringatan jam rawan


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=True, index=True)
    date = Column(Date, nullable=False, index=True, default=dt.date.today)
    title = Column(String(120), nullable=False)
    amount = Column(Integer, nullable=False)  # Rupiah, selalu positif
    type = Column(String(10), nullable=False, default="expense")  # expense | income
    category = Column(String(40), nullable=False, default="Lainnya", index=True)
    mood = Column(String(40), nullable=True)  # Butuh, Lapar Mata, dst.
    source = Column(String(20), nullable=False, default="manual")  # manual|preset|voice|quickbar|scan|bill
    note = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=dt.datetime.now)  # jam transaksi dicatat


class Bill(Base):
    __tablename__ = "bills"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=True, index=True)
    name = Column(String(80), nullable=False)
    amount = Column(Integer, nullable=False)
    due_date = Column(Date, nullable=False, index=True)
    category = Column(String(40), nullable=False, default="Langganan")
    is_recurring = Column(Boolean, nullable=False, default=True)
    is_paid = Column(Boolean, nullable=False, default=False)
    paid_at = Column(DateTime, nullable=True)
    transaction_id = Column(Integer, nullable=True)


class Preset(Base):
    __tablename__ = "presets"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=True, index=True)
    label = Column(String(40), nullable=False)
    emoji = Column(String(8), nullable=False, default="✨")
    amount = Column(Integer, nullable=False)
    category = Column(String(40), nullable=False, default="Lainnya")
    mood = Column(String(40), nullable=True)
    sort_order = Column(Integer, nullable=False, default=0)
