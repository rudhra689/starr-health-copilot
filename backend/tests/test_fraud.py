"""Tests for all four fraud & document quality signals (M4)."""

from datetime import date
from decimal import Decimal
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import Base
from app.models import Claim, Document
from app.services.fraud import detect_fraud_signals


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, future=True)
    s = Session()
    try:
        yield s
    finally:
        s.close()


def test_duplicate_bill_cross_claim(db_session):
    c1 = Claim(
        claim_id="CLM-A",
        bill_number="APO/2026/99901",
        hospital_name="Apollo Lite Clinic",
        patient_name="Rohan Verma",
        admission_date=date(2026, 11, 1),
        total_billed=Decimal("45000.00"),
    )
    c2 = Claim(
        claim_id="CLM-B",
        bill_number="APO/2026/99901",
        hospital_name="Apollo Lite Clinic",
        patient_name="Rohan Verma",
        admission_date=date(2026, 11, 1),
        total_billed=Decimal("45000.00"),
    )
    db_session.add_all([c1, c2])
    db_session.commit()

    flags = detect_fraud_signals(
        db=db_session,
        claim=c2,
        bill_records=[],
        doc_observations=[],
        doc_hashes=[],
        page_hashes=[],
        printed_total=None,
        line_items=[],
    )
    assert any(f["flag_type"] == "duplicate_bill" for f in flags)


def test_unrelated_same_amount_not_flagged_duplicate(db_session):
    c1 = Claim(
        claim_id="CLM-C",
        bill_number="APO/2026/10001",
        hospital_name="Apollo Lite Clinic",
        patient_name="Asha Rao",
        admission_date=date(2026, 11, 1),
        total_billed=Decimal("40000.00"),
    )
    c2 = Claim(
        claim_id="CLM-D",
        bill_number="SUN/2026/20002",
        hospital_name="Sunrise Hospital",
        patient_name="Vikram Shah",
        admission_date=date(2026, 11, 5),
        total_billed=Decimal("40000.00"),
    )
    db_session.add_all([c1, c2])
    db_session.commit()

    flags = detect_fraud_signals(
        db=db_session, claim=c2, bill_records=[], doc_observations=[],
        doc_hashes=[], page_hashes=[], printed_total=None, line_items=[],
    )
    assert not any(f["flag_type"] == "duplicate_bill" for f in flags)


def test_impossible_dates(db_session):
    c = Claim(
        claim_id="CLM-DATE",
        admission_date=date(2026, 10, 16),
        discharge_date=date(2026, 10, 14),
    )
    db_session.add(c)
    db_session.commit()

    flags = detect_fraud_signals(
        db=db_session, claim=c, bill_records=[], doc_observations=[],
        doc_hashes=[], page_hashes=[], printed_total=None, line_items=[],
    )
    assert any(f["flag_type"] == "impossible_dates" for f in flags)


def test_total_mismatch_and_tolerance(db_session):
    c = Claim(claim_id="CLM-TOT")
    db_session.add(c)
    db_session.commit()

    # Large mismatch flagged
    flags_bad = detect_fraud_signals(
        db=db_session,
        claim=c,
        bill_records=[{
            "bill_number": "B1",
            "printed_total": Decimal("97250.00"),
            "line_items": [{"name": "Room", "amount_str": "35000"}, {"name": "Drugs", "amount_str": "22250"}],
        }],
        doc_observations=[],
        doc_hashes=[],
        page_hashes=[],
        printed_total=Decimal("97250.00"),
        line_items=[],
    )
    assert any(f["flag_type"] == "total_mismatch" for f in flags_bad)

    # INR 1 rounding difference NOT flagged
    flags_ok = detect_fraud_signals(
        db=db_session,
        claim=c,
        bill_records=[{
            "bill_number": "B2",
            "printed_total": Decimal("50001.00"),
            "line_items": [{"name": "Room", "amount_str": "30000"}, {"name": "Drugs", "amount_str": "20000"}],
        }],
        doc_observations=[],
        doc_hashes=[],
        page_hashes=[],
        printed_total=Decimal("50001.00"),
        line_items=[],
    )
    assert not any(f["flag_type"] == "total_mismatch" for f in flags_ok)


def test_name_age_mismatch_and_ocr_tolerance(db_session):
    c = Claim(claim_id="CLM-ID")
    db_session.add(c)
    db_session.commit()

    # Genuine mismatch
    flags_bad = detect_fraud_signals(
        db=db_session,
        claim=c,
        bill_records=[],
        doc_observations=[
            {"category": "bill", "patient_name": "Geeta Menon", "patient_age": 52},
            {"category": "discharge", "patient_name": "Suresh Kulkarni", "patient_age": 68},
        ],
        doc_hashes=[], page_hashes=[], printed_total=None, line_items=[],
    )
    assert any(f["flag_type"] == "name_age_mismatch" for f in flags_bad)

    # Minor OCR formatting/prefix difference NOT flagged
    flags_ok = detect_fraud_signals(
        db=db_session,
        claim=c,
        bill_records=[],
        doc_observations=[
            {"category": "bill", "patient_name": "Mrs. Geeta Menon", "patient_age": 52},
            {"category": "discharge", "patient_name": "Geeta Menan", "patient_age": 53},
        ],
        doc_hashes=[], page_hashes=[], printed_total=None, line_items=[],
    )
    assert not any(f["flag_type"] == "name_age_mismatch" for f in flags_ok)
