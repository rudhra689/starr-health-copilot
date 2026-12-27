"""Tests for Evaluation API exact schema, upload validation, officer override, and audit trail."""

import io
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Force isolated test DB before importing app
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["EVAL_ENABLED"] = "true"
os.environ["SOAP_ENABLED"] = "false"
os.environ["QUEUE_BACKEND"] = "none"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Claim
from app.routers import auth
from app.config import settings


@pytest.fixture()
def test_client():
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
    with TestClient(app) as client:
        yield client, TestingSession
    app.dependency_overrides.clear()


def test_eval_api_submit_and_exact_status_schema(test_client):
    client, Session = test_client

    r = client.post(
        "/api/eval/claims",
        json={
            "claim_id": "EVAL-TEST-01",
            "policy_number": "STH2400074",
            "files": ["https://example.com/bill.pdf"],
            "network": False,
        },
    )
    assert r.status_code == 202
    body = r.json()
    assert list(body.keys()) == ["status_url"]
    assert body["status_url"] == "/api/eval/claims/EVAL-TEST-01/status"

    # Initial queued response
    r_q = client.get(body["status_url"])
    assert r_q.status_code == 200
    assert r_q.json() == {"status": "queued"}

    # Simulate ready result and verify EXACT schema keys
    db = Session()
    c = db.query(Claim).filter(Claim.claim_id == "EVAL-TEST-01").first()
    c.status = "ready"
    c.decision = "partial"
    c.payable_amount = 35000
    c.claim_type = "daycare"
    c.patient_name = "Example"
    from datetime import date
    c.admission_date = date(2027, 1, 5)
    c.discharge_date = date(2027, 1, 5)
    c.diagnosis = "Cataract"
    c.total_billed = 50000
    c.fraud_flags_list = []
    db.commit()
    db.close()

    r_ready = client.get(body["status_url"])
    assert r_ready.status_code == 200
    data = r_ready.json()
    assert data == {
        "status": "ready",
        "result": {
            "decision": "partial",
            "payable_amount": 35000,
            "claim_type": "daycare",
            "fields": {
                "patient_name": "Example",
                "admission_date": "2027-01-05",
                "discharge_date": "2027-01-05",
                "diagnosis": "Cataract",
                "total_billed": 50000,
            },
            "fraud_flags": [],
        },
    }


def test_upload_validation_and_multi_file(test_client):
    client, _ = test_client

    # Reject invalid fake file
    bad = client.post(
        "/api/claims/upload",
        data={"claim_id": "BAD-UP"},
        files=[("files", ("evil.exe", b"MZ\x90\x00notapdf", "application/octet-stream"))],
    )
    assert bad.status_code == 400

    # Accept multiple valid PNG/PDF files
    valid_pdf = b"%PDF-1.4\n1 0 obj <<>> endobj\n%%EOF"
    valid_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    ok = client.post(
        "/api/claims/upload",
        data={"claim_id": "UP-MULTI-01", "policy_number": "STH2400074", "network": "true"},
        files=[
            ("files", ("bill.pdf", valid_pdf, "application/pdf")),
            ("files", ("card.png", valid_png, "image/png")),
        ],
    )
    assert ok.status_code == 202
    assert ok.json()["claim_id"] == "UP-MULTI-01"
    assert ok.json()["status"] == "queued"


def test_officer_override_and_audit_trail(test_client):
    client, Session = test_client

    # Seed ready claim
    db = Session()
    from datetime import date
    c = Claim(
        claim_id="OVR-01",
        policy_number="STH2400074",
        policy_plan="Starr Smart Health",
        policy_sum_insured=500000,
        status="ready",
        decision="partial",
        auto_decision="partial",
        payable_amount=40000,
        auto_payable_amount=40000,
        claim_type="inpatient",
        policy_version="2026.1-pre-jan2027",
        admission_date=date(2026, 11, 1),
        discharge_date=date(2026, 11, 4),
        diagnosis="Pneumonia",
        total_billed=50000,
        network=True,
        fraud_flags_list=[],
        line_items_json=[{"name": "Room rent", "amount_str": "15000"}, {"name": "Pharmacy", "amount_str": "35000"}],
    )
    db.add(c)
    db.commit()
    db.close()

    # Override requires authentication
    unauth = client.post("/api/claims/OVR-01/decision", json={"action": "override_amount", "payable_amount": 45000, "reason": "test"})
    assert unauth.status_code == 401

    # Login as officer
    tok_resp = client.post("/api/auth/login", json={"username": "officer", "password": settings.AUTH_DEMO_OFFICER_PASSWORD})
    assert tok_resp.status_code == 200
    headers = {"Authorization": f"Bearer {tok_resp.json()['access_token']}"}

    # Override decision + amount
    ovr = client.post(
        "/api/claims/OVR-01/decision",
        headers=headers,
        json={"action": "override_decision", "decision": "approve", "payable_amount": 48000, "reason": "Medical director exception approved"},
    )
    assert ovr.status_code == 200
    d = ovr.json()
    assert d["decision"] == "approve"
    assert d["payable_amount"] == 48000.0
    assert d["auto_decision"] == "partial"  # Previous automated recommendation preserved!
    assert d["auto_payable_amount"] == 40000.0
    assert d["officer_overridden"] is True
    assert len(d["officer_actions"]) == 1
    assert d["officer_actions"][0]["previous_value"]["payable_amount"] == 40000.0
    assert d["officer_actions"][0]["new_value"]["payable_amount"] == 48000.0

    # Verify audit log recorded it
    audit_resp = client.get("/api/audit?claim_id=OVR-01")
    assert audit_resp.status_code == 200
    events = audit_resp.json()["items"]
    assert any(e["event_type"] == "officer_override_decision" for e in events)
