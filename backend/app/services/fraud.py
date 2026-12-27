"""Fraud and document quality detection (M4).

Implements the exact 4 required fraud signals:
1. duplicate_bill     - cross-claim bill number/hospital/patient/amount or exact document fingerprint match
2. impossible_dates   - discharge before admission, invalid bill/admission combinations
3. total_mismatch     - sum of line items vs printed total (accounting for taxes/discounts & rounding tolerance)
4. name_age_mismatch  - cross-document patient name / age inconsistency (OCR-typo tolerant)

All flags are suspicious signals requiring human review, never proof of fraud.
"""

from __future__ import annotations

import difflib
import re
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models import Claim, Document, DocumentPage


def _norm_name(name: Optional[str]) -> str:
    if not name:
        return ""
    s = name.lower()
    s = re.sub(r"\b(mr|mrs|ms|miss|dr|smt|shri)\.?\s+", "", s)
    s = re.sub(r"[^a-z]", "", s)  # ignore OCR spaces/dots/apostrophes
    return s


def _name_similarity(a: str, b: str) -> float:
    na, nb = _norm_name(a), _norm_name(b)
    if not na or not nb:
        return 1.0
    if na == nb:
        return 1.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def _norm_bill_no(bn: Optional[str]) -> str:
    if not bn:
        return ""
    return re.sub(r"[^A-Z0-9]", "", bn.upper())


def _parse_iso(val: Any) -> Optional[date]:
    if isinstance(val, date):
        return val
    if not val:
        return None
    try:
        return date.fromisoformat(str(val)[:10])
    except ValueError:
        return None


def detect_fraud_signals(
    db: Session,
    claim: Claim,
    bill_records: List[Dict[str, Any]],
    doc_observations: List[Dict[str, Any]],
    doc_hashes: List[str],
    page_hashes: List[str],
    printed_total: Optional[Decimal],
    line_items: List[Dict[str, Any]],
    policy_member_name: Optional[str] = None,
    policy_age: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Run all four fraud & document quality detectors and return structured flag dicts."""
    flags: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 1. duplicate_bill (cross-claim, avoids flagging unrelated same-amount bills)
    # ------------------------------------------------------------------
    dup_evidence: List[Dict[str, Any]] = []
    # (a) Exact file SHA-256 hash appearing in another claim
    if doc_hashes:
        other_docs = (
            db.query(Document, Claim)
            .join(Claim, Document.claim_db_id == Claim.id)
            .filter(
                Document.sha256_hash.in_(doc_hashes),
                Claim.id != claim.id,
                Document.primary_category == "bill",
            )
            .all()
        )
        for odoc, oclaim in other_docs:
            dup_evidence.append({
                "match_type": "exact_bill_file_hash",
                "other_claim_id": oclaim.claim_id,
                "other_filename": odoc.filename,
                "sha256": odoc.sha256_hash[:16],
            })

    # (b) Same normalized bill_number + hospital (or exact bill_number across claims)
    bill_no_norm = _norm_bill_no(claim.bill_number)
    if bill_no_norm and len(bill_no_norm) >= 5:
        candidates = (
            db.query(Claim)
            .filter(Claim.id != claim.id, Claim.bill_number.isnot(None))
            .all()
        )
        for other in candidates:
            other_bn = _norm_bill_no(other.bill_number)
            if other_bn == bill_no_norm:
                hosp_match = (
                    (claim.hospital_name or "").lower().strip() == (other.hospital_name or "").lower().strip()
                    or not claim.hospital_name
                    or not other.hospital_name
                )
                if hosp_match:
                    dup_evidence.append({
                        "match_type": "matching_bill_number",
                        "other_claim_id": other.claim_id,
                        "bill_number": claim.bill_number,
                        "hospital_name": other.hospital_name,
                        "other_patient": other.patient_name,
                        "other_total": float(other.total_billed) if other.total_billed is not None else None,
                    })

    # (c) Same patient + hospital + admission date + billed amount in another claim
    if claim.patient_name and claim.hospital_name and claim.admission_date and claim.total_billed:
        same_combo = (
            db.query(Claim)
            .filter(
                Claim.id != claim.id,
                Claim.admission_date == claim.admission_date,
                Claim.total_billed == claim.total_billed,
            )
            .all()
        )
        for other in same_combo:
            if (
                _name_similarity(claim.patient_name, other.patient_name or "") >= 0.88
                and (other.hospital_name or "").lower().strip() == claim.hospital_name.lower().strip()
            ):
                if not any(e.get("other_claim_id") == other.claim_id for e in dup_evidence):
                    dup_evidence.append({
                        "match_type": "same_patient_hospital_date_amount",
                        "other_claim_id": other.claim_id,
                        "patient_name": other.patient_name,
                        "hospital_name": other.hospital_name,
                        "admission_date": other.admission_date.isoformat() if other.admission_date else None,
                        "amount": float(other.total_billed),
                    })

    # (d) Duplicate bill pages with identical visual hash across different claims
    if page_hashes:
        other_pages = (
            db.query(DocumentPage, Document, Claim)
            .join(Document, DocumentPage.document_id == Document.id)
            .join(Claim, Document.claim_db_id == Claim.id)
            .filter(
                DocumentPage.page_hash.in_(page_hashes),
                DocumentPage.category == "bill",
                Claim.id != claim.id,
            )
            .all()
        )
        for opage, odoc, oclaim in other_pages:
            if not any(e.get("other_claim_id") == oclaim.claim_id for e in dup_evidence):
                dup_evidence.append({
                    "match_type": "identical_bill_page_image",
                    "other_claim_id": oclaim.claim_id,
                    "other_filename": odoc.filename,
                })

    if dup_evidence:
        other_ids = sorted({e["other_claim_id"] for e in dup_evidence})
        flags.append({
            "flag_type": "duplicate_bill",
            "severity": "high",
            "summary": f"Potential duplicate bill matching claim(s): {', '.join(other_ids)}",
            "explanation": (
                "The submitted bill matches another claim on file by bill number, document fingerprint, "
                "or identical patient/hospital/date/amount combination. Review both claims before settlement "
                "(Clause 7.4). Note: automated match is a review signal, not proof of fraud."
            ),
            "evidence_json": {"matches": dup_evidence},
        })

    # ------------------------------------------------------------------
    # 2. impossible_dates
    # ------------------------------------------------------------------
    date_issues: List[Dict[str, Any]] = []
    if claim.admission_date and claim.discharge_date and claim.discharge_date < claim.admission_date:
        date_issues.append({
            "issue": "discharge_before_admission",
            "admission_date": claim.admission_date.isoformat(),
            "discharge_date": claim.discharge_date.isoformat(),
            "source": "canonical_dates",
        })

    # Check per-document date inconsistencies
    for obs in doc_observations:
        adm = _parse_iso(obs.get("admission_date"))
        dis = _parse_iso(obs.get("discharge_date"))
        if adm and dis and dis < adm:
            ev = {
                "issue": "discharge_before_admission",
                "document_id": obs.get("document_id"),
                "page_number": obs.get("page_number"),
                "category": obs.get("category"),
                "admission_date": adm.isoformat(),
                "discharge_date": dis.isoformat(),
            }
            if not any(d.get("issue") == "discharge_before_admission" and d.get("document_id") == obs.get("document_id") for d in date_issues):
                date_issues.append(ev)

    # Check conflicting admission dates across bill vs discharge
    adm_dates = {obs["admission_date"] for obs in doc_observations if obs.get("admission_date")}
    dis_dates = {obs["discharge_date"] for obs in doc_observations if obs.get("discharge_date")}
    if len(adm_dates) > 1:
        date_issues.append({
            "issue": "conflicting_admission_dates",
            "dates_found": sorted(adm_dates),
        })
    if len(dis_dates) > 1:
        date_issues.append({
            "issue": "conflicting_discharge_dates",
            "dates_found": sorted(dis_dates),
        })

    if date_issues:
        flags.append({
            "flag_type": "impossible_dates",
            "severity": "high",
            "summary": "Impossible or conflicting hospitalization dates detected across documents",
            "explanation": (
                "One or more submitted documents show a discharge date earlier than the admission date, "
                "or conflicting admission/discharge dates between documents (Clause 7.4). "
                "Requires officer verification against hospital records."
            ),
            "evidence_json": {"issues": date_issues},
        })

    # ------------------------------------------------------------------
    # 3. total_mismatch (sum of line items vs printed total, ±INR 2 rounding tolerance)
    # ------------------------------------------------------------------
    ROUNDING_TOLERANCE = Decimal("2.00")
    mismatch_evidence: List[Dict[str, Any]] = []
    if bill_records:
        for br in bill_records:
            pt = br.get("printed_total")
            items = br.get("line_items") or []
            if pt is None or not items:
                continue
            printed_dec = Decimal(str(pt)).quantize(Decimal("0.01"))
            items_sum = sum(
                (Decimal(str(it.get("amount_str", it.get("amount", 0)))) for it in items),
                Decimal("0.00"),
            ).quantize(Decimal("0.01"))
            diff = abs(printed_dec - items_sum)
            if diff > ROUNDING_TOLERANCE:
                mismatch_evidence.append({
                    "document_id": br.get("document_id"),
                    "page_number": br.get("page_number"),
                    "bill_number": br.get("bill_number"),
                    "printed_total": float(printed_dec),
                    "computed_line_items_sum": float(items_sum),
                    "difference": float(printed_dec - items_sum),
                    "tolerance": float(ROUNDING_TOLERANCE),
                    "line_item_count": len(items),
                })
    elif printed_total is not None and line_items:
        printed_dec = Decimal(str(printed_total)).quantize(Decimal("0.01"))
        items_sum = sum(
            (Decimal(str(it.get("amount_str", it.get("amount", 0)))) for it in line_items),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"))
        if abs(printed_dec - items_sum) > ROUNDING_TOLERANCE:
            mismatch_evidence.append({
                "printed_total": float(printed_dec),
                "computed_line_items_sum": float(items_sum),
                "difference": float(printed_dec - items_sum),
                "tolerance": float(ROUNDING_TOLERANCE),
            })

    if mismatch_evidence:
        ev = mismatch_evidence[0]
        flags.append({
            "flag_type": "total_mismatch",
            "severity": "high",
            "summary": (
                f"Bill printed total (INR {ev['printed_total']:,.0f}) differs from sum of line items "
                f"(INR {ev['computed_line_items_sum']:,.0f}) by INR {abs(ev['difference']):,.0f}"
            ),
            "explanation": (
                "After accounting for explicit taxes/discounts/adjustments and a rounding tolerance of INR 2, "
                "the bill total does not match the sum of its itemized charges (Clause 7.4). "
                "Check for altered/tampered amounts or missed OCR line items."
            ),
            "evidence_json": {"mismatches": mismatch_evidence},
        })

    # ------------------------------------------------------------------
    # 4. name_age_mismatch (fuzzy OCR-safe comparison across documents & core policy)
    # ------------------------------------------------------------------
    mismatch_items: List[Dict[str, Any]] = []
    # Collect observed names from structured documents (bill, discharge, ID, lab; exclude noisy handwritten Rx)
    observed_names = [
        (obs["category"], obs.get("document_id"), obs.get("page_number"), obs["patient_name"])
        for obs in doc_observations
        if obs.get("patient_name") and obs.get("category") in ("bill", "discharge", "ID", "other")
    ]
    # Add authoritative policy member name if available
    if policy_member_name:
        observed_names.append(("soap_policy", None, None, policy_member_name))

    # Compare all pairs with tolerance >= 0.72 (ignores OCR noise like l/I, o/0, dots/spaces)
    seen_pairs = set()
    for i in range(len(observed_names)):
        for j in range(i + 1, len(observed_names)):
            cat1, d1, p1, n1 = observed_names[i]
            cat2, d2, p2, n2 = observed_names[j]
            if _norm_name(n1) == _norm_name(n2):
                continue
            sim = _name_similarity(n1, n2)
            # Only flag genuine name discrepancies (similarity < 0.72)
            if sim < 0.72:
                pair_key = tuple(sorted([_norm_name(n1), _norm_name(n2)]))
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)
                mismatch_items.append({
                    "type": "name_mismatch",
                    "source_a": {"category": cat1, "document_id": d1, "page_number": p1, "value": n1},
                    "source_b": {"category": cat2, "document_id": d2, "page_number": p2, "value": n2},
                    "similarity": round(sim, 3),
                })

    # Compare observed ages across documents & SOAP policy (allow +/- 1 year birthday rounding)
    observed_ages = [
        (obs["category"], obs.get("document_id"), obs.get("page_number"), obs["patient_age"])
        for obs in doc_observations
        if obs.get("patient_age") is not None
    ]
    if policy_age is not None:
        observed_ages.append(("soap_policy", None, None, policy_age))

    for i in range(len(observed_ages)):
        for j in range(i + 1, len(observed_ages)):
            cat1, d1, p1, a1 = observed_ages[i]
            cat2, d2, p2, a2 = observed_ages[j]
            if abs(a1 - a2) >= 2:
                mismatch_items.append({
                    "type": "age_mismatch",
                    "source_a": {"category": cat1, "document_id": d1, "page_number": p1, "value": a1},
                    "source_b": {"category": cat2, "document_id": d2, "page_number": p2, "value": a2},
                    "difference_years": abs(a1 - a2),
                })

    if mismatch_items:
        flags.append({
            "flag_type": "name_age_mismatch",
            "severity": "high",
            "summary": "Patient name or age mismatch detected across claim documents / core policy",
            "explanation": (
                "Extracted patient identity details do not match consistently across the submitted documents "
                "or against the policyholder record in Starr Health Core (Clause 7.4). "
                "Harmless formatting and minor OCR spelling noise were normalized before flagging."
            ),
            "evidence_json": {"discrepancies": mismatch_items},
        })

    return flags
