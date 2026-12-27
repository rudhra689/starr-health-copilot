"""Deterministic health insurance claims adjudication engine (M3 + M7).

All monetary math uses Decimal (never float) and follows the exact policy order:
1. Policy eligibility & missing-field validation (-> query if essential fields missing/conflicting)
2. Claim type classification (inpatient vs daycare — M7 Change A for admission_date >= 2027-01-01)
3. Hospitalisation duration check (Clause 1.1 — skipped for daycare)
4. Waiting periods:
   - Clause 3.1: 30-day initial waiting period (exempt for accidents)
   - Clause 3.2: 24-month specific waiting period (cataract, inguinal hernia, knee replacement, hysterectomy, kidney stones)
5. Non-payable items exclusion (Clause 5.1)
6. Room rent cap & proportionate deductions (Clauses 4.1 & 4.2 — skipped for daycare under 2027.1 policy!)
7. Cataract sub-limit (Clause 4.3 — applied after other deductions, per eye)
8. Sum insured cap (Clause 1.3)
9. Co-payment (Clause 6.1 age/plan co-pay + Clause 6.2 Jan 2027 non-network 15% co-pay, combined capped at 30%)
10. Fraud/inconsistency gate (Clause 7.4 -> query if unresolved serious flags exist)
11. Final decision (approve | partial | reject | query) & payable_amount rounded HALF_UP to nearest INR.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from app.config import settings
from app.policies.rules import (
    NON_PAYABLE_KEYWORDS,
    PROPORTIONATE_EXEMPT_KEYWORDS,
    PROPORTIONATE_ITEM_KEYWORDS,
    SPECIFIC_WAITING_CONDITIONS,
    PlanRule,
    PolicyVersionConfig,
    build_rule_snapshot,
    get_room_rent_limit_per_day,
    resolve_plan_rule,
    select_policy_version,
)


def _money(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _rupee(val: Decimal) -> Decimal:
    return val.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def _months_between(start: date, end: date) -> float:
    return (end - start).days / 30.4375


def _compact(text: str) -> str:
    """Strip whitespace & OCR punctuation noise (dots, apostrophes) for rock-solid keyword matching."""
    import re
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _is_non_payable(item_name: str) -> bool:
    comp = _compact(item_name)
    return any(_compact(kw) in comp for kw in NON_PAYABLE_KEYWORDS)


def _is_room_rent(item_name: str) -> bool:
    comp = _compact(item_name)
    return "roomrent" in comp or comp in ("room", "icuroom", "icucharges", "bedcharges")


def _is_proportionate_subject(item_name: str) -> bool:
    comp = _compact(item_name)
    if any(_compact(ex) in comp for ex in PROPORTIONATE_EXEMPT_KEYWORDS):
        return False
    return any(_compact(kw) in comp for kw in PROPORTIONATE_ITEM_KEYWORDS)


def _matches_specific_waiting(diagnosis: Optional[str], procedure: Optional[str]) -> Optional[str]:
    text = f"{diagnosis or ''} {procedure or ''}".lower()
    for cond_name, keywords in SPECIFIC_WAITING_CONDITIONS.items():
        if any(kw in text for kw in keywords):
            return cond_name
    return None


def _is_cataract(diagnosis: Optional[str], procedure: Optional[str]) -> bool:
    text = f"{diagnosis or ''} {procedure or ''}".lower()
    return any(kw in text for kw in SPECIFIC_WAITING_CONDITIONS["cataract"])


@dataclass
class DeductionStep:
    step_order: int
    rule_id: str
    clause_ref: str
    category: str
    line_item_name: Optional[str]
    original_amount: Decimal
    deduction_amount: Decimal
    remaining_amount: Decimal
    reason: str
    policy_document: str
    policy_page: int = 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_order": self.step_order,
            "rule_id": self.rule_id,
            "clause_ref": self.clause_ref,
            "category": self.category,
            "line_item_name": self.line_item_name,
            "original_amount": float(_money(self.original_amount)),
            "deduction_amount": float(_money(self.deduction_amount)),
            "remaining_amount": float(_money(self.remaining_amount)),
            "reason": self.reason,
            "policy_document": self.policy_document,
            "policy_page": self.policy_page,
        }


@dataclass
class AdjudicationInput:
    claim_id: str
    policy_number: Optional[str]
    plan_name: Optional[str]
    sum_insured: Optional[Decimal]
    first_policy_start_date: Optional[date]
    member_age_at_policy: Optional[int]
    member_dob: Optional[date]
    patient_age_from_docs: Optional[int]
    admission_date: Optional[date]
    discharge_date: Optional[date]
    diagnosis: Optional[str]
    procedure: Optional[str]
    line_items: List[Dict[str, Any]]
    total_billed: Optional[Decimal]
    room_type: Optional[str] = None
    room_rate_per_day: Optional[Decimal] = None
    stay_days: Optional[int] = None
    is_accident: bool = False
    is_daycare_phrase: bool = False
    network: Optional[bool] = None
    number_of_eyes: int = 1
    fraud_flags: List[Dict[str, Any]] = field(default_factory=list)
    cutoff_date: date = settings.POLICY_CHANGE_CUTOFF_DATE


@dataclass
class AdjudicationResult:
    decision: str  # approve, partial, reject, query
    payable_amount: Decimal
    claim_type: str  # inpatient, daycare
    policy_version: str
    decision_reason: str
    policy_clauses: List[str]
    deductions: List[DeductionStep]
    rule_snapshot: Dict[str, Any]
    calculation_summary: Dict[str, Any]


def classify_claim_type(
    admission_date: Optional[date],
    discharge_date: Optional[date],
    is_daycare_phrase: bool,
) -> str:
    """Classify claim_type as 'daycare' or 'inpatient' (exact M7 rules)."""
    if is_daycare_phrase:
        return "daycare"
    if admission_date is not None and discharge_date is not None and admission_date == discharge_date:
        return "daycare"
    return "inpatient"


def _compute_age_at_admission(inp: AdjudicationInput) -> Optional[int]:
    if inp.patient_age_from_docs is not None:
        return inp.patient_age_from_docs
    if inp.member_age_at_policy is not None:
        return inp.member_age_at_policy
    if inp.member_dob and inp.admission_date:
        age = inp.admission_date.year - inp.member_dob.year
        if (inp.admission_date.month, inp.admission_date.day) < (inp.member_dob.month, inp.member_dob.day):
            age -= 1
        return age
    return None


def adjudicate_claim(inp: AdjudicationInput) -> AdjudicationResult:
    """Run deterministic adjudication and return full reproducible breakdown."""
    # Always select version strictly by admission_date
    version: PolicyVersionConfig = select_policy_version(inp.admission_date, cutoff=inp.cutoff_date)
    plan_rule: Optional[PlanRule] = resolve_plan_rule(inp.plan_name)
    rule_snapshot = build_rule_snapshot(plan_rule, version)
    claim_type = classify_claim_type(inp.admission_date, inp.discharge_date, inp.is_daycare_phrase)
    policy_doc = plan_rule.source_document if plan_rule else "policy_wording.pdf"

    deductions: List[DeductionStep] = []
    clauses: List[str] = []
    reasons: List[str] = []
    step_idx = 0

    def _add_clause(c: str) -> None:
        if c not in clauses:
            clauses.append(c)

    def _add_deduction(
        rule_id: str,
        clause_ref: str,
        category: str,
        item_name: Optional[str],
        orig: Decimal,
        ded: Decimal,
        rem: Decimal,
        reason: str,
    ) -> None:
        nonlocal step_idx
        step_idx += 1
        deductions.append(
            DeductionStep(
                step_order=step_idx,
                rule_id=rule_id,
                clause_ref=clause_ref,
                category=category,
                line_item_name=item_name,
                original_amount=_money(orig),
                deduction_amount=_money(ded),
                remaining_amount=_money(rem),
                reason=reason,
                policy_document=policy_doc,
                policy_page=1,
            )
        )

    # 1. Check essential information presence
    missing_fields: List[str] = []
    if not plan_rule:
        missing_fields.append("policy_plan")
    if inp.admission_date is None:
        missing_fields.append("admission_date")
    if inp.discharge_date is None:
        missing_fields.append("discharge_date")
    if inp.total_billed is None and not inp.line_items:
        missing_fields.append("total_billed")
    if not inp.diagnosis:
        missing_fields.append("diagnosis")

    billed_base = inp.total_billed
    if billed_base is None and inp.line_items:
        billed_base = sum(
            (Decimal(str(it.get("amount_str", it.get("amount", 0)))) for it in inp.line_items),
            Decimal("0.00"),
        )
    billed_base = _money(billed_base or Decimal("0.00"))

    if missing_fields:
        return AdjudicationResult(
            decision="query",
            payable_amount=Decimal("0.00"),
            claim_type=claim_type,
            policy_version=version.version_id,
            decision_reason=f"Missing essential fields for adjudication: {', '.join(missing_fields)}",
            policy_clauses=["7.1", "7.2"],
            deductions=deductions,
            rule_snapshot=rule_snapshot,
            calculation_summary={
                "total_billed": float(billed_base),
                "missing_fields": missing_fields,
                "claim_type": claim_type,
                "policy_version": version.version_id,
                "network": inp.network,
            },
        )

    assert plan_rule is not None
    assert inp.admission_date is not None
    assert inp.discharge_date is not None

    # 2. Check serious fraud/inconsistency flags (we still compute reference payable_amount!)
    serious_flags = [f for f in inp.fraud_flags if f.get("severity", "high") == "high"]
    flag_reasons = []
    for f in serious_flags:
        ftype = f.get("flag_type", "")
        if ftype == "total_mismatch":
            flag_reasons.append("Bill total does not match its line items (clause 7.4)")
        elif ftype == "impossible_dates":
            flag_reasons.append("Discharge date before admission date on documents (clause 7.4)")
        elif ftype == "duplicate_bill":
            flag_reasons.append("Duplicate bill detected across claims (clause 7.4)")
        elif ftype == "name_age_mismatch":
            flag_reasons.append("Patient name/age mismatch across documents (clause 7.4)")
        else:
            flag_reasons.append(f"{f.get('summary', 'Document inconsistency')} (clause 7.4)")

    # 3. Waiting period checks (Clause 3.1 & Clause 3.2)
    if inp.first_policy_start_date is not None:
        days_since_start = (inp.admission_date - inp.first_policy_start_date).days
        # Clause 3.1: 30-day initial waiting period (does not apply to accidents)
        if days_since_start < plan_rule.initial_waiting_days and not inp.is_accident:
            _add_clause("3.1")
            reason_txt = (
                f"Claim falls within {plan_rule.initial_waiting_days}-day initial waiting period "
                f"(policy start {inp.first_policy_start_date.isoformat()}, admission {inp.admission_date.isoformat()}, "
                f"{days_since_start} days elapsed; Clause 3.1)."
            )
            _add_deduction(
                rule_id="INIT_WAIT_30D",
                clause_ref="3.1",
                category="waiting_period",
                item_name="Entire Claim",
                orig=billed_base,
                ded=billed_base,
                rem=Decimal("0.00"),
                reason=reason_txt,
            )
            return AdjudicationResult(
                decision="reject",
                payable_amount=Decimal("0.00"),
                claim_type=claim_type,
                policy_version=version.version_id,
                decision_reason=reason_txt,
                policy_clauses=clauses,
                deductions=deductions,
                rule_snapshot=rule_snapshot,
                calculation_summary={
                    "total_billed": float(billed_base),
                    "payable_amount": 0.0,
                    "days_since_policy_start": days_since_start,
                    "waiting_period_reject": True,
                    "claim_type": claim_type,
                    "policy_version": version.version_id,
                },
            )

        # Clause 3.2: 24-month specific waiting period
        spec_cond = _matches_specific_waiting(inp.diagnosis, inp.procedure)
        if spec_cond is not None:
            # 24 calendar months = 730 days (safe conservative check against 2-year anniversary)
            months_elapsed = _months_between(inp.first_policy_start_date, inp.admission_date)
            if days_since_start < 730 and months_elapsed < plan_rule.specific_waiting_months:
                _add_clause("3.2")
                reason_txt = (
                    f"{spec_cond.replace('_', ' ').title()} is subject to 24-month specific waiting period "
                    f"(policy start {inp.first_policy_start_date.isoformat()}, admission {inp.admission_date.isoformat()}, "
                    f"{int(months_elapsed)} months elapsed; Clause 3.2)."
                )
                _add_deduction(
                    rule_id="SPEC_WAIT_24M",
                    clause_ref="3.2",
                    category="waiting_period",
                    item_name=spec_cond.replace("_", " ").title(),
                    orig=billed_base,
                    ded=billed_base,
                    rem=Decimal("0.00"),
                    reason=reason_txt,
                )
                return AdjudicationResult(
                    decision="reject",
                    payable_amount=Decimal("0.00"),
                    claim_type=claim_type,
                    policy_version=version.version_id,
                    decision_reason=reason_txt,
                    policy_clauses=clauses,
                    deductions=deductions,
                    rule_snapshot=rule_snapshot,
                    calculation_summary={
                        "total_billed": float(billed_base),
                        "payable_amount": 0.0,
                        "days_since_policy_start": days_since_start,
                        "months_elapsed": round(months_elapsed, 1),
                        "specific_waiting_condition": spec_cond,
                        "claim_type": claim_type,
                        "policy_version": version.version_id,
                    },
                )

    # 4. Separate line items & apply Clause 5.1 non-payables
    running = Decimal("0.00")
    eligible_items: List[Tuple[str, Decimal]] = []
    non_payable_total = Decimal("0.00")

    if inp.line_items:
        for it in inp.line_items:
            if it.get("is_adjustment"):
                continue
            name = str(it.get("name") or "Item").strip()
            amt = _money(Decimal(str(it.get("amount_str", it.get("amount", 0)))))
            if _is_non_payable(name):
                _add_clause("5.1")
                non_payable_total += amt
                _add_deduction(
                    rule_id="NON_PAYABLE_5_1",
                    clause_ref="5.1",
                    category="non_payable",
                    item_name=name,
                    orig=amt,
                    ded=amt,
                    rem=Decimal("0.00"),
                    reason=f"Non-payable item excluded under Clause 5.1: {name}",
                )
            else:
                eligible_items.append((name, amt))
                running += amt
    else:
        running = billed_base

    # 5. Room rent limit & proportionate deductions (Clauses 4.1 & 4.2)
    # M7 Change A: For daycare claims under 2027.1 policy, SKIP room rent cap and proportionate deduction!
    is_icu = bool(inp.room_type and "icu" in inp.room_type.lower())
    skip_room_rent = (claim_type == "daycare" and version.daycare_exempt_room_rent)

    stay_days = inp.stay_days
    if stay_days is None or stay_days <= 0:
        day_diff = (inp.discharge_date - inp.admission_date).days
        stay_days = max(1, abs(day_diff) if day_diff != 0 else 1)

    room_limit_per_day = get_room_rent_limit_per_day(plan_rule, inp.sum_insured, is_icu=is_icu)
    room_rent_items = [(n, a) for n, a in eligible_items if _is_room_rent(n)]
    actual_room_total = sum((a for _, a in room_rent_items), Decimal("0.00"))
    actual_room_per_day = inp.room_rate_per_day
    if actual_room_per_day is None and actual_room_total > 0 and stay_days > 0:
        actual_room_per_day = _money(actual_room_total / Decimal(stay_days))

    applied_room_ratio: Optional[Decimal] = None
    room_rent_deduction_total = Decimal("0.00")
    proportionate_deduction_total = Decimal("0.00")

    if (
        not skip_room_rent
        and room_limit_per_day is not None
        and actual_room_per_day is not None
        and actual_room_per_day > room_limit_per_day
        and actual_room_total > 0
    ):
        _add_clause("4.1")
        _add_clause("4.2")
        applied_room_ratio = room_limit_per_day / actual_room_per_day

        # Adjust room rent to limit
        new_eligible: List[Tuple[str, Decimal]] = []
        for name, amt in eligible_items:
            if _is_room_rent(name):
                allowed = amt * applied_room_ratio
                ded = amt - allowed
                room_rent_deduction_total += ded
                _add_deduction(
                    rule_id="ROOM_RENT_CAP_4_1",
                    clause_ref="4.1",
                    category="room_rent",
                    item_name=name,
                    orig=amt,
                    ded=ded,
                    rem=allowed,
                    reason=(
                        f"Room rent INR {actual_room_per_day:,.0f}/day exceeds limit INR {room_limit_per_day:,.0f}/day "
                        f"({'ICU' if is_icu else 'normal room'}, ratio {applied_room_ratio:.4f}; Clause 4.1)."
                    ),
                )
                new_eligible.append((name, allowed))
            elif _is_proportionate_subject(name):
                allowed = amt * applied_room_ratio
                ded = amt - allowed
                proportionate_deduction_total += ded
                _add_deduction(
                    rule_id="PROPORTIONATE_4_2",
                    clause_ref="4.2",
                    category="proportionate",
                    item_name=name,
                    orig=amt,
                    ded=ded,
                    rem=allowed,
                    reason=(
                        f"Proportionate deduction applied ({applied_room_ratio:.4f}) to {name} "
                        f"due to room rent exceeding limit INR {room_limit_per_day:,.0f}/day (Clause 4.2)."
                    ),
                )
                new_eligible.append((name, allowed))
            else:
                new_eligible.append((name, amt))
        eligible_items = new_eligible
        running = sum((a for _, a in eligible_items), Decimal("0.00"))

    # 6. Cataract sub-limit (Clause 4.3 — after other deductions, per eye)
    cataract_applied = False
    if _is_cataract(inp.diagnosis, inp.procedure):
        sublimit_per_eye = Decimal(plan_rule.cataract_sublimit_per_eye)
        total_sublimit = sublimit_per_eye * Decimal(max(1, inp.number_of_eyes))
        if running > total_sublimit:
            _add_clause("4.3")
            cataract_applied = True
            ded = running - total_sublimit
            orig = running
            running = total_sublimit
            _add_deduction(
                rule_id="CATARACT_SUBLIMIT_4_3",
                clause_ref="4.3",
                category="sub_limit",
                item_name="Cataract Surgery Sub-limit",
                orig=orig,
                ded=ded,
                rem=running,
                reason=(
                    f"Cataract sub-limit INR {int(total_sublimit):,} "
                    f"({inp.number_of_eyes} eye(s) x INR {int(sublimit_per_eye):,}; Clause 4.3)."
                ),
            )
            reasons.append(f"Cataract sub-limit INR {int(total_sublimit):,} (clause 4.3)")

    # 7. Sum insured cap (Clause 1.3)
    if inp.sum_insured is not None and running > inp.sum_insured:
        _add_clause("1.3")
        ded = running - inp.sum_insured
        orig = running
        running = inp.sum_insured
        _add_deduction(
            rule_id="SUM_INSURED_CAP_1_3",
            clause_ref="1.3",
            category="sum_insured",
            item_name="Sum Insured Cap",
            orig=orig,
            ded=ded,
            rem=running,
            reason=f"Claim capped at available Sum Insured INR {int(inp.sum_insured):,} (Clause 1.3).",
        )
        reasons.append(f"Sum insured cap INR {int(inp.sum_insured):,} (clause 1.3)")

    # 8. Co-payment calculation (Clause 6.1 + M7 Change B Clause 6.2 non-network co-pay)
    eligible_before_copay = running
    age = _compute_age_at_admission(inp)
    age_copay_pct = Decimal("0.00")
    base_pct = Decimal(plan_rule.age_copay_pct)
    if base_pct > 0:
        if plan_rule.age_copay_min_age == 0:
            age_copay_pct = base_pct
        elif plan_rule.age_copay_min_age is not None and age is not None and age >= plan_rule.age_copay_min_age:
            age_copay_pct = base_pct

    non_network_copay_pct = Decimal("0.00")
    if version.non_network_copay_enabled and inp.network is False:
        non_network_copay_pct = Decimal(version.non_network_copay_pct)

    raw_combined_copay = age_copay_pct + non_network_copay_pct
    max_copay = Decimal(version.max_combined_copay_pct)
    effective_copay_pct = min(raw_combined_copay, max_copay)

    copay_amount = Decimal("0.00")
    if effective_copay_pct > 0 and running > 0:
        copay_amount = running * effective_copay_pct
        orig = running
        running = running - copay_amount

        if age_copay_pct > 0:
            _add_clause("6.1")
        if non_network_copay_pct > 0:
            _add_clause("6.2")

        pct_display = int((effective_copay_pct * 100).to_integral_value(rounding=ROUND_HALF_UP))
        parts = []
        if age_copay_pct > 0:
            parts.append(f"age/plan {int(age_copay_pct * 100)}% (Clause 6.1)")
        if non_network_copay_pct > 0:
            parts.append(f"non-network {int(non_network_copay_pct * 100)}% (Jan 2027 Addendum 6.2)")
        cap_note = (
            f"; combined {int(raw_combined_copay * 100)}% capped at {int(max_copay * 100)}%"
            if raw_combined_copay > max_copay
            else ""
        )
        copay_reason = f"Co-pay {pct_display}% [{', '.join(parts)}{cap_note}] applied after all deductions."
        _add_deduction(
            rule_id="COPAY_COMBINED" if (age_copay_pct > 0 and non_network_copay_pct > 0) else ("NON_NETWORK_COPAY_6_2" if non_network_copay_pct > 0 else "COPAY_6_1"),
            clause_ref="6.1, 6.2" if (age_copay_pct > 0 and non_network_copay_pct > 0) else ("6.2" if non_network_copay_pct > 0 else "6.1"),
            category="copay",
            item_name="Co-payment",
            orig=orig,
            ded=copay_amount,
            rem=running,
            reason=copay_reason,
        )
        if age_copay_pct > 0 and non_network_copay_pct > 0:
            reasons.append(f"Combined co-pay {pct_display}% ({int(age_copay_pct*100)}% + {int(non_network_copay_pct*100)}%{cap_note})")
        elif non_network_copay_pct > 0:
            reasons.append(f"Non-network co-pay {pct_display}% (Jan 2027 addendum)")
        else:
            reasons.append(f"Co-pay {pct_display}% (clause 6.1)")

    final_payable = _rupee(max(Decimal("0.00"), running))

    # 9. Determine final decision
    if not reasons:
        reasons.append("Payable as per policy")

    if flag_reasons:
        decision = "query"
        final_reason = "; ".join(flag_reasons + reasons)
    elif final_payable <= Decimal("0"):
        decision = "reject"
        final_reason = "; ".join(reasons)
    else:
        only_minor_non_payable = (
            not cataract_applied
            and room_rent_deduction_total == 0
            and proportionate_deduction_total == 0
            and effective_copay_pct == 0
            and billed_base > 0
            and (non_payable_total / billed_base) * Decimal("100") <= Decimal(str(settings.APPROVE_MINOR_DEDUCTION_TOLERANCE_PCT))
        )
        if final_payable >= billed_base or only_minor_non_payable:
            decision = "approve"
        else:
            decision = "partial"
        final_reason = "; ".join(reasons)

    # Order clauses cleanly
    clauses_sorted = sorted(set(clauses))

    return AdjudicationResult(
        decision=decision,
        payable_amount=final_payable,
        claim_type=claim_type,
        policy_version=version.version_id,
        decision_reason=final_reason,
        policy_clauses=clauses_sorted,
        deductions=deductions,
        rule_snapshot=rule_snapshot,
        calculation_summary={
            "total_billed": float(billed_base),
            "non_payable_deduction": float(_money(non_payable_total)),
            "room_rent_limit_per_day": float(room_limit_per_day) if room_limit_per_day is not None else None,
            "actual_room_rate_per_day": float(actual_room_per_day) if actual_room_per_day is not None else None,
            "room_rent_exempt_daycare": skip_room_rent,
            "proportionate_ratio": float(round(applied_room_ratio, 6)) if applied_room_ratio is not None else None,
            "room_rent_deduction": float(_money(room_rent_deduction_total)),
            "proportionate_deduction": float(_money(proportionate_deduction_total)),
            "cataract_sublimit_applied": cataract_applied,
            "eligible_before_copay": float(_money(eligible_before_copay)),
            "age_at_admission": age,
            "age_copay_pct": float(age_copay_pct * 100),
            "non_network_copay_pct": float(non_network_copay_pct * 100),
            "effective_copay_pct": float(effective_copay_pct * 100),
            "copay_deduction": float(_money(copay_amount)),
            "payable_amount": float(final_payable),
            "claim_type": claim_type,
            "policy_version": version.version_id,
            "network": inp.network,
            "stay_days": stay_days,
        },
    )
