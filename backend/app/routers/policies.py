"""Policy versions and rule configuration API."""

from __future__ import annotations

from fastapi import APIRouter

from app.policies.rules import (
    CUTOFF_2027,
    NON_PAYABLE_KEYWORDS,
    PLAN_RULES,
    POLICY_VERSIONS,
    SPECIFIC_WAITING_CONDITIONS,
)

router = APIRouter(prefix="/api/policies", tags=["policies"])


@router.get("")
def list_policies():
    return {
        "cutoff_date": CUTOFF_2027.isoformat(),
        "versions": [v.to_dict() for v in POLICY_VERSIONS.values()],
        "plans": [p.to_dict() for p in PLAN_RULES.values()],
        "non_payable_items": NON_PAYABLE_KEYWORDS,
        "specific_waiting_conditions": SPECIFIC_WAITING_CONDITIONS,
    }
