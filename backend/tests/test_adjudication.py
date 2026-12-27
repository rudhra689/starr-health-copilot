"""Unit tests for deterministic adjudication engine (M3)."""

from datetime import date
from decimal import Decimal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.adjudicator import AdjudicationInput, adjudicate_claim


def _base_input(**overrides):
    defaults = dict(
        claim_id="TEST-001",
        policy_number="STH2400001",
        plan_name="Starr Smart Health",
        sum_insured=Decimal("500000"),
        first_policy_start_date=date(2023, 1, 1),
        member_age_at_policy=45,
        member_dob=None,
        patient_age_from_docs=45,
        admission_date=date(2026, 11, 1),
        discharge_date=date(2026, 11, 5),
        diagnosis="Pneumonia",
        procedure="Medical management",
        line_items=[
            {"name": "Room rent", "amount_str": "16000.00"},
            {"name": "Nursing charges", "amount_str": "4000.00"},
            {"name": "Doctor visit charges", "amount_str": "6000.00"},
            {"name": "Pharmacy", "amount_str": "10000.00"},
        ],
        total_billed=Decimal("36000.00"),
        room_type="single room",
        room_rate_per_day=Decimal("4000.00"),
        stay_days=4,
        is_accident=False,
        is_daycare_phrase=False,
        network=True,
        cutoff_date=date(2027, 1, 1),
    )
    defaults.update(overrides)
    return AdjudicationInput(**defaults)


def test_full_payable_approve():
    res = adjudicate_claim(_base_input())
    assert res.decision == "approve"
    assert res.payable_amount == Decimal("36000")
    assert res.claim_type == "inpatient"
    assert res.policy_version == "2026.1-pre-jan2027"


def test_non_payable_items_clause_5_1():
    items = [
        {"name": "Room rent", "amount_str": "8000.00"},
        {"name": "Pharmacy", "amount_str": "12000.00"},
        {"name": "Toiletries", "amount_str": "1200.00"},
        {"name": "Diet charges for attendant", "amount_str": "1200.00"},
        {"name": "Attendant charges", "amount_str": "600.00"},
    ]
    res = adjudicate_claim(_base_input(line_items=items, total_billed=Decimal("23000"), stay_days=2, room_rate_per_day=Decimal("4000")))
    assert res.decision == "partial"
    assert res.payable_amount == Decimal("20000")
    assert "5.1" in res.policy_clauses
    assert sum(d.deduction_amount for d in res.deductions) == Decimal("3000.00")


def test_inpatient_room_rent_and_proportionate_deduction():
    # Smart Health SI 500,000 -> limit 5,000/day. Actual 10,000/day -> ratio 0.5
    # Room 20,000 -> 10,000; Nursing 4,000 -> 2,000; Doctor 6,000 -> 3,000
    # Pharmacy 10,000 -> NOT reduced (10,000); Consumables 2,000 -> NOT reduced (2,000)
    # Total = 10,000 + 2,000 + 3,000 + 10,000 + 2,000 = 27,000
    items = [
        {"name": "Room rent", "amount_str": "20000.00"},
        {"name": "Nursing charges", "amount_str": "4000.00"},
        {"name": "Doctor visit charges", "amount_str": "6000.00"},
        {"name": "Pharmacy", "amount_str": "10000.00"},
        {"name": "Consumables", "amount_str": "2000.00"},
    ]
    res = adjudicate_claim(_base_input(line_items=items, total_billed=Decimal("42000"), stay_days=2, room_rate_per_day=Decimal("10000")))
    assert res.decision == "partial"
    assert res.payable_amount == Decimal("27000")
    assert "4.1" in res.policy_clauses
    assert "4.2" in res.policy_clauses


def test_initial_waiting_period_reject_and_accident_exempt():
    # Illness within 30 days of policy start -> reject
    res_ill = adjudicate_claim(_base_input(first_policy_start_date=date(2026, 10, 20), admission_date=date(2026, 11, 1)))
    assert res_ill.decision == "reject"
    assert res_ill.payable_amount == Decimal("0.00")
    assert "3.1" in res_ill.policy_clauses

    # Accident within 30 days -> exempt!
    res_acc = adjudicate_claim(
        _base_input(
            first_policy_start_date=date(2026, 10, 20),
            admission_date=date(2026, 11, 1),
            diagnosis="Fracture of radius",
            is_accident=True,
        )
    )
    assert res_acc.decision == "approve"
    assert res_acc.payable_amount == Decimal("36000")


def test_specific_waiting_period_24_months():
    res = adjudicate_claim(
        _base_input(
            first_policy_start_date=date(2025, 6, 1),
            admission_date=date(2026, 11, 1),
            diagnosis="Cataract",
            procedure="Phacoemulsification with IOL",
        )
    )
    assert res.decision == "reject"
    assert res.payable_amount == Decimal("0.00")
    assert "3.2" in res.policy_clauses


def test_cataract_sublimit_per_plan():
    items = [
        {"name": "Room rent", "amount_str": "3000.00"},
        {"name": "Surgeon fees", "amount_str": "35000.00"},
        {"name": "Implants", "amount_str": "32000.00"},
    ]
    # Smart Health: INR 40,000
    r_smart = adjudicate_claim(_base_input(plan_name="Starr Smart Health", diagnosis="Cataract", line_items=items, total_billed=Decimal("70000"), stay_days=1, room_rate_per_day=Decimal("3000")))
    assert r_smart.payable_amount == Decimal("40000")
    assert "4.3" in r_smart.policy_clauses

    # Family Floater: INR 35,000
    r_fam = adjudicate_claim(_base_input(plan_name="Starr Family Floater", diagnosis="Cataract", line_items=items, total_billed=Decimal("70000"), stay_days=1, room_rate_per_day=Decimal("3000")))
    assert r_fam.payable_amount == Decimal("35000")

    # Senior Care: INR 30,000 sub-limit THEN 20% co-pay = INR 24,000
    r_sen = adjudicate_claim(_base_input(plan_name="Starr Senior Care", member_age_at_policy=68, patient_age_from_docs=68, diagnosis="Cataract", line_items=items, total_billed=Decimal("70000"), stay_days=1, room_rate_per_day=Decimal("3000")))
    assert r_sen.payable_amount == Decimal("24000")
    assert "4.3" in r_sen.policy_clauses and "6.1" in r_sen.policy_clauses


def test_age_based_copay_smart_health():
    # Age 61+ gets 10% co-pay on Smart Health; age 60 gets 0%
    r_60 = adjudicate_claim(_base_input(member_age_at_policy=60, patient_age_from_docs=60))
    r_61 = adjudicate_claim(_base_input(member_age_at_policy=61, patient_age_from_docs=61))
    assert r_60.payable_amount == Decimal("36000")
    assert r_61.payable_amount == Decimal("32400")
    assert "6.1" in r_61.policy_clauses


def test_missing_fields_returns_query():
    res = adjudicate_claim(_base_input(diagnosis=None, admission_date=None))
    assert res.decision == "query"
    assert res.payable_amount == Decimal("0.00")
