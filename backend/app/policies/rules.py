"""Structured, versioned policy rules transcribed verbatim from Starr Health PDFs.

Sources:
- policies/smart_policy_wording.pdf  (UIN STHHLIP26001V05)
- policies/family_policy_wording.pdf (UIN STHHLIP26001V06)
- policies/senior_policy_wording.pdf (UIN STHHLIP26001V06)

Cutoff (M7):
- Admission date < 2027-01-01  -> policy version "2026.1-pre-jan2027"
- Admission date >= 2027-01-01 -> policy version "2027.1-jan2027"
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional

POLICY_VERSION_PRE_2027 = "2026.1-pre-jan2027"
POLICY_VERSION_2027 = "2027.1-jan2027"

CUTOFF_2027 = date(2027, 1, 1)

# Clause 5.1 exact non-payable items (lowercased match terms)
NON_PAYABLE_KEYWORDS: List[str] = [
    "admission kit",
    "toiletries",
    "attendant charges",
    "diet charges for attendant",
    "attendant diet",
    "documentation charges",
    "gloves",
    "telephone charges",
    "cosmetic charges",
]

# Clause 3.2 exact specific waiting period conditions (24 months)
SPECIFIC_WAITING_CONDITIONS: Dict[str, List[str]] = {
    "cataract": ["cataract", "phacoemulsification", "iol", "h25"],
    "inguinal_hernia": ["inguinal hernia", "hernia", "hernioplasty", "k40"],
    "knee_replacement": ["knee replacement", "tkr", "total knee", "arthroplasty"],
    "hysterectomy": ["hysterectomy"],
    "kidney_stones": ["kidney stone", "renal calcul", "nephrolith", "urolith", "n20"],
}

# Clause 4.2 categories subject to proportionate deduction
PROPORTIONATE_ITEM_KEYWORDS: List[str] = [
    "nursing",
    "doctor visit",
    "doctor fee",
    "physician visit",
    "consultation",
    "surgeon",
    "anaesthetist",
    "anesthetist",
    "ot charges",
    "operation theatre",
    "theatre charge",
]

# Clause 4.2 explicitly exempt from proportionate deduction
PROPORTIONATE_EXEMPT_KEYWORDS: List[str] = [
    "pharmacy",
    "medicine",
    "implant",
    "consumable",
    "diagnostic",
    "lab",
    "investigation",
]


@dataclass(frozen=True)
class PlanRule:
    plan_key: str
    policy_name: str
    uin: str
    source_document: str
    source_page: int
    initial_waiting_days: int
    specific_waiting_months: int
    room_rent_normal_pct_si: Optional[str]  # e.g. "0.01" for 1% of SI
    room_rent_icu_pct_si: Optional[str]     # e.g. "0.02" for 2% of SI
    room_rent_normal_flat: Optional[str]    # e.g. "6000"
    room_rent_icu_flat: Optional[str]       # e.g. "12000"
    cataract_sublimit_per_eye: str          # e.g. "40000"
    age_copay_pct: str                      # e.g. "0.10" or "0.20"
    age_copay_min_age: Optional[int]        # 61 for Smart Health, None if unconditional
    clause_refs: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


PLAN_RULES: Dict[str, PlanRule] = {
    "smart": PlanRule(
        plan_key="smart",
        policy_name="Starr Smart Health",
        uin="STHHLIP26001V05",
        source_document="smart_policy_wording.pdf",
        source_page=1,
        initial_waiting_days=30,
        specific_waiting_months=24,
        room_rent_normal_pct_si="0.01",
        room_rent_icu_pct_si="0.02",
        room_rent_normal_flat=None,
        room_rent_icu_flat=None,
        cataract_sublimit_per_eye="40000",
        age_copay_pct="0.10",
        age_copay_min_age=61,
        clause_refs={
            "hospitalisation": "1.1",
            "network": "1.2",
            "sum_insured": "1.3",
            "coverage": "2.1",
            "initial_waiting": "3.1",
            "specific_waiting": "3.2",
            "room_rent": "4.1",
            "proportionate": "4.2",
            "cataract_sublimit": "4.3",
            "non_payable": "5.1",
            "general_exclusions": "5.2",
            "copay": "6.1",
            "non_network_copay": "6.2 (Jan 2027 Addendum)",
            "claims_docs": "7.1",
            "fraud": "7.4",
        },
    ),
    "family": PlanRule(
        plan_key="family",
        policy_name="Starr Family Floater",
        uin="STHHLIP26001V06",
        source_document="family_policy_wording.pdf",
        source_page=1,
        initial_waiting_days=30,
        specific_waiting_months=24,
        room_rent_normal_pct_si=None,
        room_rent_icu_pct_si=None,
        room_rent_normal_flat="6000",
        room_rent_icu_flat="12000",
        cataract_sublimit_per_eye="35000",
        age_copay_pct="0.00",
        age_copay_min_age=None,
        clause_refs={
            "hospitalisation": "1.1",
            "network": "1.2",
            "sum_insured": "1.3",
            "coverage": "2.1",
            "initial_waiting": "3.1",
            "specific_waiting": "3.2",
            "room_rent": "4.1",
            "proportionate": "4.2",
            "cataract_sublimit": "4.3",
            "non_payable": "5.1",
            "general_exclusions": "5.2",
            "copay": "6.1",
            "non_network_copay": "6.2 (Jan 2027 Addendum)",
            "claims_docs": "7.1",
            "fraud": "7.4",
        },
    ),
    "senior": PlanRule(
        plan_key="senior",
        policy_name="Starr Senior Care",
        uin="STHHLIP26001V06",
        source_document="senior_policy_wording.pdf",
        source_page=1,
        initial_waiting_days=30,
        specific_waiting_months=24,
        room_rent_normal_pct_si=None,
        room_rent_icu_pct_si=None,
        room_rent_normal_flat="5000",
        room_rent_icu_flat="10000",
        cataract_sublimit_per_eye="30000",
        age_copay_pct="0.20",
        age_copay_min_age=0,  # Applies to every admissible claim
        clause_refs={
            "hospitalisation": "1.1",
            "network": "1.2",
            "sum_insured": "1.3",
            "coverage": "2.1",
            "initial_waiting": "3.1",
            "specific_waiting": "3.2",
            "room_rent": "4.1",
            "proportionate": "4.2",
            "cataract_sublimit": "4.3",
            "non_payable": "5.1",
            "general_exclusions": "5.2",
            "copay": "6.1",
            "non_network_copay": "6.2 (Jan 2027 Addendum)",
            "claims_docs": "7.1",
            "fraud": "7.4",
        },
    ),
}


@dataclass(frozen=True)
class PolicyVersionConfig:
    version_id: str
    effective_from: str
    effective_to: Optional[str]
    description: str
    daycare_exempt_24h: bool
    daycare_exempt_room_rent: bool
    non_network_copay_enabled: bool
    non_network_copay_pct: str
    max_combined_copay_pct: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


POLICY_VERSIONS: Dict[str, PolicyVersionConfig] = {
    POLICY_VERSION_PRE_2027: PolicyVersionConfig(
        version_id=POLICY_VERSION_PRE_2027,
        effective_from="2026-01-01",
        effective_to="2026-12-31",
        description="Original policy rules prior to 1 January 2027 addendum. No non-network co-pay; standard inpatient room-rent capping.",
        daycare_exempt_24h=True,  # Clause 1.1 mentions Annexure II day care
        daycare_exempt_room_rent=False,
        non_network_copay_enabled=False,
        non_network_copay_pct="0.00",
        max_combined_copay_pct="1.00",
    ),
    POLICY_VERSION_2027: PolicyVersionConfig(
        version_id=POLICY_VERSION_2027,
        effective_from="2027-01-01",
        effective_to=None,
        description=(
            "January 2027 addendum: (A) Day-care claims (same-day admission/discharge or "
            "'day care'/'day-care' in discharge summary) exempt from 24-hour rule, room-rent cap, "
            "and proportionate deductions. (B) Non-network hospitals add 15% co-pay after deductions; "
            "combined co-pay capped at 30%."
        ),
        daycare_exempt_24h=True,
        daycare_exempt_room_rent=True,
        non_network_copay_enabled=True,
        non_network_copay_pct="0.15",
        max_combined_copay_pct="0.30",
    ),
}


def resolve_plan_rule(plan_name: Optional[str]) -> Optional[PlanRule]:
    if not plan_name:
        return None
    norm = plan_name.strip().lower()
    if "smart" in norm:
        return PLAN_RULES["smart"]
    if "family" in norm or "floater" in norm:
        return PLAN_RULES["family"]
    if "senior" in norm:
        return PLAN_RULES["senior"]
    return None


def select_policy_version(admission_date: Optional[date], cutoff: date = CUTOFF_2027) -> PolicyVersionConfig:
    """Select policy version strictly using admission_date (never processing/discharge date)."""
    if admission_date is not None and admission_date >= cutoff:
        return POLICY_VERSIONS[POLICY_VERSION_2027]
    return POLICY_VERSIONS[POLICY_VERSION_PRE_2027]


def get_room_rent_limit_per_day(
    plan_rule: PlanRule,
    sum_insured: Optional[Decimal],
    is_icu: bool,
) -> Optional[Decimal]:
    if is_icu:
        if plan_rule.room_rent_icu_flat is not None:
            return Decimal(plan_rule.room_rent_icu_flat)
        if plan_rule.room_rent_icu_pct_si is not None and sum_insured is not None:
            return (sum_insured * Decimal(plan_rule.room_rent_icu_pct_si)).quantize(Decimal("0.01"))
    else:
        if plan_rule.room_rent_normal_flat is not None:
            return Decimal(plan_rule.room_rent_normal_flat)
        if plan_rule.room_rent_normal_pct_si is not None and sum_insured is not None:
            return (sum_insured * Decimal(plan_rule.room_rent_normal_pct_si)).quantize(Decimal("0.01"))
    return None


def build_rule_snapshot(plan_rule: Optional[PlanRule], version: PolicyVersionConfig) -> Dict[str, Any]:
    return {
        "policy_version": version.to_dict(),
        "plan_rule": plan_rule.to_dict() if plan_rule else None,
        "non_payable_keywords": NON_PAYABLE_KEYWORDS,
        "specific_waiting_conditions": SPECIFIC_WAITING_CONDITIONS,
    }
