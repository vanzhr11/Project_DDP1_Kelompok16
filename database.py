"""
ClearSpend — konfigurasi database.

Memakai SQLite (file `clearspend.db` di folder proyek) + SQLAlchemy,
sehingga tidak perlu memasang server database apa pun.
"""
import sqlite3
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "clearspend.db"
DATABASE_URL = f"sqlite:///{DB_PATH.as_posix()}"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},  # wajib untuk SQLite + FastAPI
    echo=False,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False)

Base = declarative_base()


def get_db():
    """Dependency FastAPI: buka sesi database per request lalu tutup lagi."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Migrasi ringan: menambah kolom baru ke database lama tanpa menghapus data.
# (Base.metadata.create_all hanya membuat TABEL baru, tidak menambah KOLOM.)
# ---------------------------------------------------------------------------
MIGRATIONS = {
    "settings": [
        ("user_id", "INTEGER"),
        ("payday_day", "INTEGER NOT NULL DEFAULT 1"),
        ("adaptive_limit", "BOOLEAN NOT NULL DEFAULT 1"),
        ("night_guard", "BOOLEAN NOT NULL DEFAULT 1"),
    ],
    "transactions": [("user_id", "INTEGER")],
    "bills": [("user_id", "INTEGER")],
    "presets": [("user_id", "INTEGER")],
}


def migrate(db_path: Path = DB_PATH) -> list:
    """Tambahkan kolom yang belum ada. Aman dijalankan berkali-kali.

    Return daftar kolom yang baru ditambahkan, mis. ['transactions.user_id'].
    """
    added = []
    if not Path(db_path).exists():
        return added
    con = sqlite3.connect(str(db_path))
    try:
        for table, columns in MIGRATIONS.items():
            existing = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
            if not existing:  # tabel belum ada -> nanti dibuat lengkap oleh create_all
                continue
            for name, ddl in columns:
                if name not in existing:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
                    added.append(f"{table}.{name}")
        con.commit()
    finally:
        con.close()
    return added
