"""Unit & regression tests for January 2027 policy changes (M7)."""

from datetime import date
from decimal import Decimal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.adjudicator import AdjudicationInput, adjudicate_claim


def _inp(**kw):
    base = dict(
        claim_id="M7-TEST",
        policy_number="STH2400001",
        plan_name="Starr Smart Health",
        sum_insured=Decimal("500000"),
        first_policy_start_date=date(2022, 1, 1),
        member_age_at_policy=45,
        member_dob=None,
        patient_age_from_docs=45,
        admission_date=date(2027, 1, 5),
        discharge_date=date(2027, 1, 5),
        diagnosis="Endoscopy",
        procedure="Diagnostic endoscopy",
        line_items=[
            {"name": "Room rent", "amount_str": "15000.00"},
            {"name": "OT charges", "amount_str": "10000.00"},
            {"name": "Pharmacy", "amount_str": "5000.00"},
        ],
        total_billed=Decimal("30000.00"),
        room_type="single room",
        room_rate_per_day=Decimal("15000.00"),
        stay_days=1,
        is_accident=False,
        is_daycare_phrase=False,
        network=True,
        cutoff_date=date(2027, 1, 1),
    )
    base.update(kw)
    return AdjudicationInput(**base)


def test_old_policy_before_cutoff_regression():
    # Admitted 2026-12-31, discharged 2027-01-03, non-network -> MUST use OLD rules (no 15% non-network co-pay!)
    res = adjudicate_claim(
        _inp(
            plan_name="Starr Senior Care",
            member_age_at_policy=70,
            patient_age_from_docs=70,
            admission_date=date(2026, 12, 31),
            discharge_date=date(2027, 1, 3),
            room_rate_per_day=Decimal("4000"),
            stay_days=3,
            line_items=[
                {"name": "Room rent", "amount_str": "12000.00"},
                {"name": "Pharmacy", "amount_str": "38000.00"},
            ],
            total_billed=Decimal("50000"),
            network=False,
        )
    )
    assert res.policy_version == "2026.1-pre-jan2027"
    assert res.claim_type == "inpatient"
    # Only 20% senior co-pay applies, NOT 30%
    assert res.payable_amount == Decimal("40000")
    assert res.calculation_summary["non_network_copay_pct"] == 0.0


def test_new_policy_on_cutoff_date():
    res = adjudicate_claim(
        _inp(
            plan_name="Starr Family Floater",
            admission_date=date(2027, 1, 1),
            discharge_date=date(2027, 1, 3),
            room_rate_per_day=Decimal("4000"),
            stay_days=2,
            line_items=[
                {"name": "Room rent", "amount_str": "8000.00"},
                {"name": "Pharmacy", "amount_str": "32000.00"},
            ],
            total_billed=Decimal("40000"),
            network=False,
        )
    )
    assert res.policy_version == "2027.1-jan2027"
    assert res.claim_type == "inpatient"
    assert res.payable_amount == Decimal("34000")  # 40,000 * 0.85


def test_new_policy_after_cutoff_same_day_daycare_no_room_rent_deduction():
    # Room rate 15,000 exceeds Smart Health 5,000/day limit, BUT same-day daycare under 2027 policy skips room-rent cap & proportionate!
    res = adjudicate_claim(_inp(admission_date=date(2027, 1, 10), discharge_date=date(2027, 1, 10), network=True))
    assert res.claim_type == "daycare"
    assert res.policy_version == "2027.1-jan2027"
    assert res.payable_amount == Decimal("30000")
    assert res.calculation_summary["room_rent_exempt_daycare"] is True
    assert res.decision == "approve"


def test_daycare_phrase_detection_multi_day():
    res = adjudicate_claim(
        _inp(
            admission_date=date(2027, 1, 12),
            discharge_date=date(2027, 1, 13),
            is_daycare_phrase=True,
            network=True,
        )
    )
    assert res.claim_type == "daycare"
    assert res.payable_amount == Decimal("30000")
    assert res.calculation_summary["room_rent_exempt_daycare"] is True


def test_senior_plus_non_network_capped_at_30_percent():
    # Prompt example: Eligible 50,000, Senior 20% + Non-network 15% = 35% -> capped at 30% -> payable 35,000!
    res = adjudicate_claim(
        _inp(
            plan_name="Starr Senior Care",
            member_age_at_policy=74,
            patient_age_from_docs=74,
            admission_date=date(2027, 1, 15),
            discharge_date=date(2027, 1, 18),
            room_rate_per_day=Decimal("4000"),
            stay_days=3,
            line_items=[
                {"name": "Room rent", "amount_str": "12000.00"},
                {"name": "Pharmacy", "amount_str": "38000.00"},
            ],
            total_billed=Decimal("50000"),
            network=False,
        )
    )
    assert res.policy_version == "2027.1-jan2027"
    assert res.calculation_summary["effective_copay_pct"] == 30.0
    assert res.payable_amount == Decimal("35000")


def test_daycare_still_applies_non_payable_sublimit_and_copay():
    # Smart Health, age 65, non-network, daycare cataract:
    # Room 15,000 (NO cap!), Surgeon 25,000, Implants 20,000, Gloves 1,000 (non-payable -> removed)
    # Eligible = 60,000 -> Cataract sub-limit 40,000 -> Age 10% + Non-network 15% = 25% -> 30,000
    res = adjudicate_claim(
        _inp(
            plan_name="Starr Smart Health",
            member_age_at_policy=65,
            patient_age_from_docs=65,
            diagnosis="Cataract",
            admission_date=date(2027, 1, 20),
            discharge_date=date(2027, 1, 20),
            network=False,
            line_items=[
                {"name": "Room rent", "amount_str": "15000.00"},
                {"name": "Surgeon fees", "amount_str": "25000.00"},
                {"name": "Implants", "amount_str": "20000.00"},
                {"name": "Gloves", "amount_str": "1000.00"},
            ],
            total_billed=Decimal("61000"),
        )
    )
    assert res.claim_type == "daycare"
    assert res.payable_amount == Decimal("30000")
    assert "5.1" in res.policy_clauses
    assert "4.3" in res.policy_clauses
    assert "6.1" in res.policy_clauses
    assert "6.2" in res.policy_clauses
