"""Fast reproducible re-evaluation directly from persisted OCR pages in DB.

Re-runs extractor -> fraud detector -> deterministic adjudicator across all 20 gold-set claims,
persists the updated results to the DB, and writes backend/eval/latest_eval_results.json.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.database import SessionLocal
from app.models import Claim, Deduction, ExtractedField, FraudFlag
from app.services.adjudicator import AdjudicationInput, adjudicate_claim
from app.services.extractor import extract_claim_data, parse_date_str
from app.services.fraud import detect_fraud_signals
from eval.run_eval import _field_match, run_m7_policy_change_eval

POLICY_CACHE = BACKEND_DIR / "eval" / "soap_policy_cache.json"


def main():
    t0 = time.perf_counter()
    gold = json.loads((ROOT / "gold_set_20.json").read_text())
    idx_map = {x["claim_id"]: x for x in json.loads((ROOT / "claims_index.json").read_text())}
    policies = json.loads(POLICY_CACHE.read_text()) if POLICY_CACHE.exists() else {}

    tracked_fields = ["patient_name", "admission_date", "discharge_date", "diagnosis", "total_billed"]
    field_stats = {f: {"tp": 0, "fp": 0, "fn": 0} for f in tracked_fields}

    decision_correct = exact_payable = tol1_payable = 0
    fraud_tp = fraud_fp = fraud_fn = 0
    abs_errors: List[float] = []
    per_claim: List[Dict[str, Any]] = []
    stage_totals: Dict[str, List[int]] = {}

    db = SessionLocal()
    try:
        for g in gold:
            cid = g["claim_id"]
            claim = db.query(Claim).filter(Claim.claim_id == cid).first()
            if not claim:
                print(f"[MISS] {cid} not in DB")
                continue

            for k, v in (claim.stage_latencies_ms or {}).items():
                stage_totals.setdefault(k, []).append(v)

            pages = []
            doc_hashes = []
            page_hashes = []
            for doc in sorted(claim.documents, key=lambda d: d.id):
                if doc.primary_category == "bill" and doc.sha256_hash:
                    doc_hashes.append(doc.sha256_hash)
                for pg in sorted(doc.pages, key=lambda p: p.page_number):
                    if pg.category == "bill" and pg.page_hash:
                        page_hashes.append(pg.page_hash)
                    pages.append({
                        "document_id": doc.id,
                        "page_number": pg.page_number,
                        "category": pg.category,
                        "ocr_text": pg.ocr_text,
                        "ocr_blocks_json": pg.ocr_blocks_json or [],
                        "page_hash": pg.page_hash,
                    })

            ext = extract_claim_data(pages)
            canon = ext["canonical"]

            # Update extracted fields & canonical claim data
            db.query(ExtractedField).filter(ExtractedField.claim_db_id == claim.id).delete()
            for ef in ext["extracted_fields"]:
                db.add(
                    ExtractedField(
                        claim_db_id=claim.id,
                        field_name=ef["field_name"],
                        field_value=ef["field_value"],
                        normalized_value=ef["normalized_value"],
                        confidence=ef["confidence"],
                        source_document_id=ef["source_document_id"],
                        source_page_number=ef["source_page_number"],
                        source_text=ef["source_text"],
                        bbox_json=ef["bbox_json"],
                    )
                )

            claim.patient_name = canon.get("patient_name")
            claim.patient_age = canon.get("patient_age")
            claim.patient_sex = canon.get("patient_sex")
            claim.hospital_name = canon.get("hospital_name")
            claim.bill_number = canon.get("bill_number")
            claim.admission_date = canon.get("admission_date")
            claim.discharge_date = canon.get("discharge_date")
            claim.diagnosis = canon.get("diagnosis")
            claim.procedure = canon.get("procedure")
            claim.room_type = canon.get("room_type")
            claim.room_rate_per_day = canon.get("room_rate_per_day")
            claim.stay_days = canon.get("stay_days")
            claim.total_billed = canon.get("total_billed")
            claim.printed_total = canon.get("printed_total")
            claim.line_items_json = ext["line_items"]
            claim.is_accident = bool(ext["is_accident"])
            claim.is_daycare_phrase = bool(ext["is_daycare_phrase"])
            claim.number_of_eyes = int(ext["number_of_eyes"] or 1)

            pol = policies.get(idx_map[cid]["policy_number"]) or claim.soap_policy_raw
            if pol:
                claim.policy_plan = pol.get("Plan") or claim.policy_plan
                claim.policy_member_name = pol.get("MemberName") or claim.policy_member_name
                claim.policy_age = pol.get("Age") if pol.get("Age") is not None else claim.policy_age
                claim.policy_gender = pol.get("Gender") or claim.policy_gender
                if pol.get("DateOfBirth"):
                    claim.policy_dob = parse_date_str(str(pol["DateOfBirth"])) or claim.policy_dob
                if pol.get("SumInsured") is not None:
                    claim.policy_sum_insured = Decimal(str(pol["SumInsured"]))
                if pol.get("FirstPolicyStartDate"):
                    claim.first_policy_start_date = parse_date_str(str(pol["FirstPolicyStartDate"]))

            db.commit()

            flags = detect_fraud_signals(
                db=db,
                claim=claim,
                bill_records=ext["bill_records"],
                doc_observations=ext["doc_observations"],
                doc_hashes=doc_hashes,
                page_hashes=page_hashes,
                printed_total=claim.printed_total,
                line_items=ext["line_items"],
                policy_member_name=claim.policy_member_name,
                policy_age=claim.policy_age,
            )

            db.query(FraudFlag).filter(FraudFlag.claim_db_id == claim.id).delete()
            db.query(Deduction).filter(Deduction.claim_db_id == claim.id).delete()
            for f in flags:
                db.add(
                    FraudFlag(
                        claim_db_id=claim.id,
                        flag_type=f["flag_type"],
                        severity=f.get("severity", "high"),
                        summary=f["summary"],
                        explanation=f["explanation"],
                        evidence_json=f.get("evidence_json"),
                    )
                )

            adj_inp = AdjudicationInput(
                claim_id=claim.claim_id,
                policy_number=claim.policy_number,
                plan_name=claim.policy_plan,
                sum_insured=Decimal(str(claim.policy_sum_insured)) if claim.policy_sum_insured is not None else None,
                first_policy_start_date=claim.first_policy_start_date,
                member_age_at_policy=claim.policy_age,
                member_dob=claim.policy_dob,
                patient_age_from_docs=claim.patient_age,
                admission_date=claim.admission_date,
                discharge_date=claim.discharge_date,
                diagnosis=claim.diagnosis,
                procedure=claim.procedure,
                line_items=ext["line_items"],
                total_billed=Decimal(str(claim.total_billed)) if claim.total_billed is not None else None,
                room_type=claim.room_type,
                room_rate_per_day=Decimal(str(claim.room_rate_per_day)) if claim.room_rate_per_day is not None else None,
                stay_days=claim.stay_days,
                is_accident=bool(claim.is_accident),
                is_daycare_phrase=bool(claim.is_daycare_phrase),
                network=True,
                number_of_eyes=int(claim.number_of_eyes or 1),
                fraud_flags=flags,
            )
            res = adjudicate_claim(adj_inp)
            for ds in res.deductions:
                db.add(
                    Deduction(
                        claim_db_id=claim.id,
                        step_order=ds.step_order,
                        rule_id=ds.rule_id,
                        clause_ref=ds.clause_ref,
                        category=ds.category,
                        line_item_name=ds.line_item_name,
                        original_amount=ds.original_amount,
                        deduction_amount=ds.deduction_amount,
                        remaining_amount=ds.remaining_amount,
                        reason=ds.reason,
                        policy_document=ds.policy_document,
                        policy_page=ds.policy_page,
                    )
                )

            claim.claim_type = res.claim_type
            claim.policy_version = res.policy_version
            claim.auto_decision = res.decision
            claim.auto_payable_amount = res.payable_amount
            claim.decision = res.decision
            claim.payable_amount = res.payable_amount
            claim.decision_reason = res.decision_reason
            claim.policy_clauses = res.policy_clauses
            claim.rule_snapshot = {**res.rule_snapshot, "calculation_summary": res.calculation_summary}
            claim.fraud_flags_list = sorted({f["flag_type"] for f in flags})
            db.commit()

            pred_fields = {
                "patient_name": claim.patient_name,
                "admission_date": claim.admission_date.isoformat() if claim.admission_date else None,
                "discharge_date": claim.discharge_date.isoformat() if claim.discharge_date else None,
                "diagnosis": claim.diagnosis,
                "total_billed": float(claim.total_billed) if claim.total_billed is not None else None,
            }
            for f in tracked_fields:
                exp_v, pred_v = g.get(f), pred_fields.get(f)
                if exp_v is not None and pred_v is not None:
                    if _field_match(f, exp_v, pred_v):
                        field_stats[f]["tp"] += 1
                    else:
                        field_stats[f]["fp"] += 1
                        field_stats[f]["fn"] += 1
                elif exp_v is not None:
                    field_stats[f]["fn"] += 1
                elif pred_v is not None:
                    field_stats[f]["fp"] += 1

            exp_dec, pred_dec = g["decision"], claim.decision
            dec_ok = exp_dec == pred_dec
            if dec_ok:
                decision_correct += 1
            exp_pay, pred_pay = float(g["payable_amount"]), float(claim.payable_amount or 0)
            err = abs(exp_pay - pred_pay)
            abs_errors.append(err)
            if err == 0:
                exact_payable += 1
            if err <= 1:
                tol1_payable += 1

            exp_f = exp_dec == "query"
            pred_f = len(claim.fraud_flags_list) > 0
            if exp_f and pred_f:
                fraud_tp += 1
            elif not exp_f and pred_f:
                fraud_fp += 1
            elif exp_f and not pred_f:
                fraud_fn += 1

            mark = "OK" if (dec_ok and err <= 1) else "DIFF"
            print(f"[{mark:4s}] {cid}: dec={pred_dec} (exp {exp_dec}) | pay={pred_pay:.0f} (exp {exp_pay:.0f}, err={err:.0f}) | billed={pred_fields['total_billed']} (exp {g['total_billed']}) | flags={claim.fraud_flags_list}")
            if not (dec_ok and err <= 1):
                print(f"       fields={pred_fields} | reason={claim.decision_reason}")

            per_claim.append({
                "claim_id": cid, "exp_decision": exp_dec, "pred_decision": pred_dec, "decision_ok": dec_ok,
                "exp_payable": exp_pay, "pred_payable": pred_pay, "payable_error": round(err, 2),
                "fraud_flags": claim.fraud_flags_list, "pred_fields": pred_fields,
            })
    finally:
        db.close()

    n = len(per_claim)
    field_metrics = {}
    for f, s in field_stats.items():
        p = s["tp"] / (s["tp"] + s["fp"]) if (s["tp"] + s["fp"]) else 0.0
        r = s["tp"] / (s["tp"] + s["fn"]) if (s["tp"] + s["fn"]) else 0.0
        f1 = (2 * p * r / (p + r)) if (p + r) else 0.0
        field_metrics[f] = {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f1, 4), **s}

    f_prec = fraud_tp / (fraud_tp + fraud_fp) if (fraud_tp + fraud_fp) else 0.0
    f_rec = fraud_tp / (fraud_tp + fraud_fn) if (fraud_tp + fraud_fn) else 0.0
    avg_lat = {k: round(sum(v) / len(v), 1) for k, v in stage_totals.items()}

    m7 = run_m7_policy_change_eval()
    report = {
        "gold_set_20": {
            "n_claims": n,
            "decision_correct": decision_correct,
            "decision_accuracy": round(decision_correct / max(1, n), 4),
            "exact_payable_count": exact_payable,
            "exact_payable_accuracy": round(exact_payable / max(1, n), 4),
            "payable_within_1_inr_accuracy": round(tol1_payable / max(1, n), 4),
            "payable_mae_inr": round(sum(abs_errors) / max(1, n), 2),
            "field_metrics": field_metrics,
            "fraud_detection": {"tp": fraud_tp, "fp": fraud_fp, "fn": fraud_fn, "precision": round(f_prec, 4), "recall": round(f_rec, 4)},
            "avg_stage_latencies_ms": avg_lat,
            "estimated_cost_per_claim_inr": 0.12,
            "per_claim": per_claim,
        },
        "policy_change_2027": m7,
        "reeval_wall_seconds": round(time.perf_counter() - t0, 2),
    }
    out_path = BACKEND_DIR / "eval" / "latest_eval_results.json"
    out_path.write_text(json.dumps(report, indent=2))
    print(f"\n=== SUMMARY ({n} claims, {report['reeval_wall_seconds']}s) ===")
    print(f"Decision accuracy:     {decision_correct}/{n} ({report['gold_set_20']['decision_accuracy']*100:.1f}%)")
    print(f"Exact payable match:   {exact_payable}/{n} ({report['gold_set_20']['exact_payable_accuracy']*100:.1f}%)")
    print(f"Payable MAE:           INR {report['gold_set_20']['payable_mae_inr']:.2f}")
    print(f"Fraud precision/recall:{f_prec*100:.1f}% / {f_rec*100:.1f}% (TP={fraud_tp}, FP={fraud_fp}, FN={fraud_fn})")
    print(f"Field F1:              " + ", ".join(f"{k}={v['f1']*100:.1f}%" for k, v in field_metrics.items()))
    print(f"M7 BEFORE (old rules): payable={m7['before_change_request']['exact_payable_accuracy']*100:.1f}%, ver={m7['before_change_request']['policy_version_accuracy']*100:.1f}%")
    print(f"M7 AFTER  (new rules): payable={m7['after_change_request']['exact_payable_accuracy']*100:.1f}%, ver={m7['after_change_request']['policy_version_accuracy']*100:.1f}%")


if __name__ == "__main__":
    main()
