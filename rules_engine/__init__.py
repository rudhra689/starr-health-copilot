"""Top-level rules_engine package (re-exports versioned rules & deterministic adjudicator)."""

from backend.app.policies.rules import (
    CUTOFF_2027,
    PLAN_RULES,
    POLICY_VERSIONS,
    resolve_plan_rule,
    select_policy_version,
)
from backend.app.services.adjudicator import AdjudicationInput, AdjudicationResult, adjudicate_claim

__all__ = [
    "CUTOFF_2027",
    "PLAN_RULES",
    "POLICY_VERSIONS",
    "resolve_plan_rule",
    "select_policy_version",
    "AdjudicationInput",
    "AdjudicationResult",
    "adjudicate_claim",
]
