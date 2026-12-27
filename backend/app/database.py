"""SQLAlchemy database engine and session management."""

from __future__ import annotations

from typing import Any, Dict, Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker, Session
from sqlalchemy.pool import NullPool

from app.config import settings

is_sqlite = settings.DATABASE_URL.startswith("sqlite")


def build_engine_kwargs(database_url: str, is_vercel: bool = False) -> Dict[str, Any]:
    """Build SQLAlchemy create_engine kwargs for SQLite, Docker Postgres, or Vercel + Supabase Pooler."""
    sqlite_mode = database_url.startswith("sqlite")
    kwargs: Dict[str, Any] = {"future": True}

    if sqlite_mode:
        kwargs["pool_pre_ping"] = False
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
        return kwargs

    uses_transaction_pooler = ":6543" in database_url or is_vercel
    if uses_transaction_pooler:
        # Vercel serverless + Supabase Transaction Pooler (port 6543):
        # NullPool avoids holding connections across frozen lambdas;
        # prepare_threshold=None disables psycopg3 prepared statements for Supavisor/PgBouncer.
        kwargs["poolclass"] = NullPool
        kwargs["pool_pre_ping"] = False
        kwargs["connect_args"] = {"prepare_threshold": None}
    else:
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = 10
        kwargs["max_overflow"] = 20

    return kwargs


engine_kwargs = build_engine_kwargs(settings.DATABASE_URL, is_vercel=settings.IS_VERCEL)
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
