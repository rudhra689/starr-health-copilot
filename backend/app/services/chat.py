"""Claim-specific document-grounded Q&A assistant (P2 Bonus).

Operates 100% locally (India data residency guaranteed) by retrieving exact facts
from the claim's extracted fields, OCR pages, deductions, policy snapshot, and fraud flags.
If an India-region LLM is explicitly configured, it can optionally polish answers;
otherwise returns structured grounded answers with exact source citations.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from app.models import Claim


def answer_claim_question(claim: Claim, question: str) -> Dict[str, Any]:
    """Answer an officer question strictly grounded in this claim's persisted data."""
    q = (question or "").strip().lower()
    citations: List[Dict[str, Any]] = []
    answer_parts: List[str] = []

    if any(k in q for k in ("payable", "deduct", "amount", "calculate", "why", "co-pay", "copay", "sub-limit", "sublimit", "room")):
        billed = float(claim.total_billed or 0)
        payable = float(claim.payable_amount or 0)
        answer_parts.append(
            f"Claim **{claim.claim_id}** ({claim.claim_type or 'unknown'}, policy version `{claim.policy_version}`) "
            f"has total billed **INR {billed:,.0f}** and final payable **INR {payable:,.0f}** "
            f"(decision: **{claim.decision}**)."
        )
        if claim.deductions:
            answer_parts.append("Itemized deductions applied:")
            for d in sorted(claim.deductions, key=lambda x: x.step_order):
                answer_parts.append(
                    f"- **{d.line_item_name or d.category}**: -INR {float(d.deduction_amount):,.2f} "
                    f"(remaining INR {float(d.remaining_amount):,.2f}) — {d.reason}"
                )
                citations.append({
                    "type": "policy_clause",
                    "clause": d.clause_ref,
                    "document": d.policy_document,
                    "page": d.policy_page,
                })
        else:
            answer_parts.append("No deductions were recorded for this claim.")

    if any(k in q for k in ("fraud", "flag", "suspicious", "mismatch", "duplicate", "tamper", "risk", "date")):
        if claim.fraud_signals:
            answer_parts.append(f"Detected **{len(claim.fraud_signals)}** review signal(s):")
            for f in claim.fraud_signals:
                answer_parts.append(f"- **`{f.flag_type}`** ({f.severity}): {f.summary} — {f.explanation}")
                citations.append({
                    "type": "fraud_signal",
                    "flag_type": f.flag_type,
                    "clause": "7.4",
                })
        else:
            answer_parts.append("No fraud or document-quality flags were raised for this claim.")

    if any(k in q for k in ("daycare", "day-care", "day care", "2027", "version", "cutoff", "network")):
        net_label = "Network" if claim.network is True else ("Non-network" if claim.network is False else "Unknown")
        answer_parts.append(
            f"Policy version **`{claim.policy_version}`** was selected strictly from admission date "
            f"`{claim.admission_date}` (cutoff: `2027-01-01`). Claim type: **`{claim.claim_type}`**. "
            f"Hospital network status: **{net_label}**."
        )
        citations.append({"type": "policy_version", "version": claim.policy_version})

    if any(k in q for k in ("policy", "plan", "sum insured", "waiting", "start date", "member")):
        answer_parts.append(
            f"Policy **{claim.policy_number}** — Plan: **{claim.policy_plan or 'Unknown'}**, "
            f"Member: **{claim.policy_member_name or claim.patient_name or 'Unknown'}**, "
            f"Sum Insured: **INR {float(claim.policy_sum_insured or 0):,.0f}**, "
            f"First Policy Start Date: `{claim.first_policy_start_date or 'Unknown'}`."
        )
        citations.append({"type": "soap_policy", "policy_number": claim.policy_number})

    if not answer_parts:
        # Keyword retrieval across OCR pages
        tokens = [t for t in re.findall(r"[a-z0-9]+", q) if len(t) >= 3]
        hits = []
        for doc in claim.documents:
            for page in doc.pages:
                text = page.ocr_text or ""
                score = sum(1 for tok in tokens if tok in text.lower())
                if score > 0:
                    hits.append((score, doc.filename, page.page_number, page.category, text[:350]))
        hits.sort(key=lambda x: x[0], reverse=True)
        if hits:
            answer_parts.append(f"Found {len(hits)} relevant document excerpt(s) for `{claim.claim_id}`:")
            for _, fname, pnum, cat, excerpt in hits[:3]:
                clean_exc = re.sub(r"\s+", " ", excerpt).strip()
                answer_parts.append(f"- **{fname} (p.{pnum}, {cat})**: \"{clean_exc}...\"")
                citations.append({"type": "document", "filename": fname, "page": pnum, "category": cat})
        else:
            answer_parts.append(
                f"I could not find specific passages matching your question in claim **{claim.claim_id}**. "
                f"Summary: **{claim.patient_name}** | Diagnosis: **{claim.diagnosis}** | "
                f"Admission: `{claim.admission_date}` | Discharge: `{claim.discharge_date}` | "
                f"Billed: **INR {float(claim.total_billed or 0):,.0f}** | "
                f"Payable: **INR {float(claim.payable_amount or 0):,.0f}** (**{claim.decision}**)."
            )

    return {
        "claim_id": claim.claim_id,
        "question": question,
        "answer": "\n".join(answer_parts),
        "citations": citations,
        "mode": "local-grounded-retrieval",
    }
