"""
ClearSpend — konfigurasi database.

Memakai SQLite (file `clearspend.db` di folder proyek) + SQLAlchemy,
sehingga tidak perlu memasang server database apa pun.
"""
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
