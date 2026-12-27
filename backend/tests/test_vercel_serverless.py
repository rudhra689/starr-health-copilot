"""Tests for Vercel serverless mode: api/index.py import, serverless queue drain, DB blob persistence."""

import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))


def test_vercel_entrypoint_imports_fastapi_app():
    from api.index import app as vercel_app
    assert vercel_app is not None
    paths = vercel_app.openapi()["paths"]
    assert "/api/health" in paths
    assert "/api/eval/claims" in paths
    assert "/api/eval/claims/{claim_id}/status" in paths


def test_serverless_mode_eval_and_blob_persistence(tmp_path):
    from app.config import settings
    from app.database import Base, get_db
    from app.main import app
    from app.models import Claim, Document
    from app.routers import auth

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
    Base.metadata.create_all(bind=engine)
    db0 = TestingSession()
    auth.seed_default_users(db0)
    db0.close()

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    orig_q = settings.QUEUE_BACKEND
    settings.QUEUE_BACKEND = "serverless"
    try:
        with TestClient(app) as client:
            # 1. Verify upload saves persistent DB blob and serves it even if local file is deleted
            valid_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
            up = client.post(
                "/api/claims/upload",
                data={"claim_id": "VERCEL-UP-01", "policy_number": "STH2400074", "network": "true"},
                files=[("files", ("card.png", valid_png, "image/png"))],
            )
            assert up.status_code == 202

            db = TestingSession()
            doc = db.query(Document).first()
            assert doc is not None and doc.file_data == valid_png
            # Delete local file to simulate serverless cold-start / ephemeral /tmp wipe
            p = Path(doc.storage_path)
            if p.exists():
                p.unlink()
            doc_id = doc.id
            db.close()

            # File endpoint must still serve from DB blob!
            dl = client.get(f"/api/documents/{doc_id}/file")
            assert dl.status_code == 200
            assert dl.content == valid_png

            # 2. Verify Eval API submits async and executes serverless job on status poll
            sub = client.post(
                "/api/eval/claims",
                json={
                    "claim_id": "VERCEL-EVAL-01",
                    "policy_number": "STH2400074",
                    "files": ["https://example.com/missing.pdf"],
                    "network": False,
                },
            )
            assert sub.status_code == 202
            status_url = sub.json()["status_url"]

            with patch("app.services.pipeline.download_remote_file", side_effect=RuntimeError("mock 404")):
                st = client.get(status_url)
                assert st.status_code == 200
                assert st.json()["status"] in ("queued", "failed")
    finally:
        settings.QUEUE_BACKEND = orig_q
        app.dependency_overrides.clear()


def test_vercel_supabase_transaction_pooler_db_config():
    from sqlalchemy.pool import NullPool
    from app.database import build_engine_kwargs

    # Vercel + Supabase Transaction Pooler (port 6543) -> NullPool & prepared statements disabled
    kw_vercel = build_engine_kwargs(
        "postgresql+psycopg://postgres.proj:pw@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require",
        is_vercel=True,
    )
    assert kw_vercel["poolclass"] is NullPool
    assert kw_vercel["pool_pre_ping"] is False
    assert kw_vercel["connect_args"]["prepare_threshold"] is None
    assert "pool_size" not in kw_vercel
    assert "max_overflow" not in kw_vercel

    # Local / Docker PostgreSQL -> standard QueuePool settings preserved
    kw_local = build_engine_kwargs(
        "postgresql+psycopg://starr:pw@db:5432/starr_copilot",
        is_vercel=False,
    )
    assert kw_local["pool_pre_ping"] is True
    assert kw_local["pool_size"] == 10
    assert kw_local["max_overflow"] == 20
    assert "poolclass" not in kw_local
