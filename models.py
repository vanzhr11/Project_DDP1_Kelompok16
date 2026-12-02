"""
ClearSpend — model tabel database (SQLAlchemy ORM).

Tabel:
- settings      : pengaturan pengguna (batas jajan harian, uang saku bulanan)
- transactions  : semua uang masuk & keluar
- bills         : tagihan mendatang (kos, WiFi, kas himpunan, langganan)
- presets       : tombol 1-tap untuk pengeluaran rutin
"""
import datetime as dt

from sqlalchemy import Boolean, Column, Date, DateTime, Integer, String, Text

from database import Base


class Setting(Base):
    __tablename__ = "settings"

    id = Column(Integer, primary_key=True, index=True)
    user_name = Column(String(60), nullable=False, default="Mahasiswa")
    daily_limit = Column(Integer, nullable=False, default=50000)
    monthly_allowance = Column(Integer, nullable=False, default=2000000)


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True, index=True)
    date = Column(Date, nullable=False, index=True, default=dt.date.today)
    title = Column(String(120), nullable=False)
    amount = Column(Integer, nullable=False)  # Rupiah, selalu positif
    type = Column(String(10), nullable=False, default="expense")  # expense | income
    category = Column(String(40), nullable=False, default="Lainnya", index=True)
    mood = Column(String(40), nullable=True)  # Butuh, Lapar Mata, dst.
    source = Column(String(20), nullable=False, default="manual")  # manual|preset|voice|quickbar|scan|bill
    note = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=dt.datetime.now)


class Bill(Base):
    __tablename__ = "bills"

    id = Column(Integer, primary_key=True, index=True)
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
    label = Column(String(40), nullable=False)
    emoji = Column(String(8), nullable=False, default="✨")
    amount = Column(Integer, nullable=False)
    category = Column(String(40), nullable=False, default="Lainnya")
    mood = Column(String(40), nullable=True)
    sort_order = Column(Integer, nullable=False, default=0)
