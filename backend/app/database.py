"""SQLAlchemy database engine and session management."""

from __future__ import annotations

from typing import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker, Session

from app.config import settings

is_sqlite = settings.DATABASE_URL.startswith("sqlite")

engine_kwargs = {
    "future": True,
    "pool_pre_ping": not is_sqlite,
}
if is_sqlite:
    engine_kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
else:
    engine_kwargs["pool_size"] = 10
    engine_kwargs["max_overflow"] = 20

engine = create_engine(settings.DATABASE_URL, **engine_kwargs)

if is_sqlite:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, expire_on_commit=False)
Base = declarative_base()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from sqlalchemy import inspect, text
    from app import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    # Lightweight additive column migration for existing SQLite/Postgres DBs
    insp = inspect(engine)
    blob_type = "BYTEA" if not is_sqlite else "BLOB"
    with engine.begin() as conn:
        if "documents" in insp.get_table_names():
            cols = {c["name"] for c in insp.get_columns("documents")}
            if "file_data" not in cols:
                conn.execute(text(f"ALTER TABLE documents ADD COLUMN file_data {blob_type}"))
        if "document_pages" in insp.get_table_names():
            cols = {c["name"] for c in insp.get_columns("document_pages")}
            if "image_data" not in cols:
                conn.execute(text(f"ALTER TABLE document_pages ADD COLUMN image_data {blob_type}"))
