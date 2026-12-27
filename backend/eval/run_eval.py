"""Reproducible Evaluation Script for Starr Health Claims Copilot.

Evaluates:
1. 20-claim gold set (real local OCR -> classify -> extract -> SOAP policy -> fraud -> adjudicate)
   - Field-level Precision, Recall, F1
   - Decision accuracy
   - Exact payable amount accuracy
   - Mean absolute payable amount error (MAE)
   - Fraud detection metrics
   - Per-stage processing latency & estimated cost per claim
2. 7 new Jan 2027 policy-change cases (M7) comparing BEFORE (pre-2027 rules) vs AFTER (2027 rules).

Usage:
    python backend/eval/run_eval.py [--seed-db] [--use-live-soap] [--output eval_results.json]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.database import SessionLocal, init_db
from app.models import Claim, Document
from app.services.adjudicator import AdjudicationInput, adjudicate_claim
from app.services.pipeline import process_claim_pipeline
from app.services.soap_client import SoapError, soap_client
from app.services.storage import save_claim_document

POLICY_CACHE_FILE = BACKEND_DIR / "eval" / "soap_policy_cache.json"


def _norm_str(val: Any) -> str:
    if val is None:
        return ""
    return " ".join(str(val).strip().lower().split())


def _field_match(field_name: str, expected: Any, predicted: Any) -> bool:
    if expected is None:
        return predicted is None
    if predicted is None:
        return False
    if field_name == "total_billed":
        try:
            return abs(float(expected) - float(predicted)) <= 1.0
        except (TypeError, ValueError):
            return False
    if field_name == "diagnosis":
        en = _norm_str(expected)
        pn = _norm_str(predicted)
        return en == pn or en in pn or pn in en
    return _norm_str(expected) == _norm_str(predicted)


def _load_or_fetch_policies(gold_claims: List[Dict[str, Any]], index_map: Dict[str, Dict[str, Any]], use_live: bool) -> Dict[str, Dict[str, Any]]:
    cache: Dict[str, Dict[str, Any]] = {}
    if POLICY_CACHE_FILE.exists():
        cache = json.loads(POLICY_CACHE_FILE.read_text())

    if use_live:
        missing = []
        for g in gold_claims:
            pn = index_map[g["claim_id"]]["policy_number"]
            if pn not in cache:
                missing.append(pn)
        if missing:
            print(f"Fetching {len(missing)} missing policies from live SOAP sandbox...")
            for pn in missing:
                try:
                    pol = soap_client.get_policy(pn)
                    cache[pn] = pol
                    print(f"  Fetched {pn}: {pol['Plan']} SI={pol['SumInsured']}")
                except SoapError as exc:
                    print(f"  WARNING: failed to fetch {pn}: {exc}")
            POLICY_CACHE_FILE.write_text(json.dumps(cache, indent=2))
    return cache


def run_gold_eval(seed_db: bool = False, use_live_soap: bool = False) -> Dict[str, Any]:
    gold = json.loads((ROOT / "gold_set_20.json").read_text())
    index_list = json.loads((ROOT / "claims_index.json").read_text())
    index_map = {item["claim_id"]: item for item in index_list}

    policies = _load_or_fetch_policies(gold, index_map, use_live=use_live_soap)

    init_db()
    db = SessionLocal()

    tracked_fields = ["patient_name", "admission_date", "discharge_date", "diagnosis", "total_billed"]
    field_stats = {f: {"tp": 0, "fp": 0, "fn": 0} for f in tracked_fields}

    decision_correct = 0
    exact_payable = 0
    tol1_payable = 0
    abs_errors: List[float] = []
    stage_totals: Dict[str, List[int]] = {}
    per_claim: List[Dict[str, Any]] = []
    fraud_tp = fraud_fp = fraud_fn = 0

    t_eval_start = time.perf_counter()

    try:
        for g in gold:
            cid = g["claim_id"]
            entry = index_map[cid]
            pol_no = entry["policy_number"]
            claim_dir = ROOT / "claims" / cid

            # Create or reset claim record in DB
            existing = db.query(Claim).filter(Claim.claim_id == cid).first()
            if existing:
                db.delete(existing)
                db.commit()

            claim = Claim(
                claim_id=cid,
                policy_number=pol_no,
                network=True,  # All pre-2027 gold-set claims treated as network
                source="seed" if seed_db else "eval",
                status="queued",
                progress_pct=0,
                progress_stage="queued",
                fraud_flags_list=[],
                line_items_json=[],
            )
            db.add(claim)
            db.commit()
            db.refresh(claim)

            for fname in entry["files"]:
                fpath = claim_dir / fname
                if not fpath.exists():
                    continue
                meta = save_claim_document(cid, fname, fpath.read_bytes())
                db.add(
                    Document(
                        claim_db_id=claim.id,
                        filename=meta["filename"],
                        safe_filename=meta["safe_filename"],
                        storage_path=meta["storage_path"],
                        content_type=meta["content_type"],
                        file_size_bytes=meta["file_size_bytes"],
                        sha256_hash=meta["sha256_hash"],
                    )
                )
            db.commit()

            pol_override = policies.get(pol_no)
            processed = process_claim_pipeline(db, claim.id, soap_policy_override=pol_override)

            # Accumulate stage latencies
            for k, v in (processed.stage_latencies_ms or {}).items():
                stage_totals.setdefault(k, []).append(v)

            pred_fields = {
                "patient_name": processed.patient_name,
                "admission_date": processed.admission_date.isoformat() if processed.admission_date else None,
                "discharge_date": processed.discharge_date.isoformat() if processed.discharge_date else None,
                "diagnosis": processed.diagnosis,
                "total_billed": float(processed.total_billed) if processed.total_billed is not None else None,
            }

            f_matches = {}
            for f in tracked_fields:
                exp_v = g.get(f)
                pred_v = pred_fields.get(f)
                if exp_v is not None and pred_v is not None:
                    if _field_match(f, exp_v, pred_v):
                        field_stats[f]["tp"] += 1
                        f_matches[f] = True
                    else:
                        field_stats[f]["fp"] += 1
                        field_stats[f]["fn"] += 1
                        f_matches[f] = False
                elif exp_v is not None and pred_v is None:
                    field_stats[f]["fn"] += 1
                    f_matches[f] = False
                elif exp_v is None and pred_v is not None:
                    field_stats[f]["fp"] += 1
                    f_matches[f] = False

            exp_dec = g["decision"]
            pred_dec = processed.decision
            dec_ok = exp_dec == pred_dec
            if dec_ok:
                decision_correct += 1

            exp_pay = float(g["payable_amount"])
            pred_pay = float(processed.payable_amount or 0)
            err = abs(exp_pay - pred_pay)
            abs_errors.append(err)
            if err == 0:
                exact_payable += 1
            if err <= 1.0:
                tol1_payable += 1

            # Fraud / query-flag metrics (gold set marks clause 7.4 inconsistency claims as decision=="query")
            exp_fraud = exp_dec == "query"
            pred_fraud = len(processed.fraud_flags_list or []) > 0
            if exp_fraud and pred_fraud:
                fraud_tp += 1
            elif not exp_fraud and pred_fraud:
                fraud_fp += 1
            elif exp_fraud and not pred_fraud:
                fraud_fn += 1

            row = {
                "claim_id": cid,
                "exp_decision": exp_dec,
                "pred_decision": pred_dec,
                "decision_ok": dec_ok,
                "exp_payable": exp_pay,
                "pred_payable": pred_pay,
                "payable_error": round(err, 2),
                "fraud_flags": list(processed.fraud_flags_list or []),
                "claim_type": processed.claim_type,
                "policy_version": processed.policy_version,
                "field_matches": f_matches,
                "pred_fields": pred_fields,
                "duration_ms": processed.processing_duration_ms,
            }
            per_claim.append(row)
            status_mark = "OK" if (dec_ok and err <= 1.0) else "DIFF"
            print(
                f"[{status_mark:4s}] {cid}: dec={pred_dec} (exp {exp_dec}) | "
                f"pay={pred_pay:.0f} (exp {exp_pay:.0f}, err={err:.0f}) | "
                f"flags={processed.fraud_flags_list} | {processed.processing_duration_ms}ms"
            )
            if not (dec_ok and err <= 1.0):
                print(f"       pred_fields={pred_fields} | reason={processed.decision_reason}")
    finally:
        db.close()

    n = len(gold)
    field_metrics = {}
    for f, s in field_stats.items():
        p = s["tp"] / (s["tp"] + s["fp"]) if (s["tp"] + s["fp"]) else 0.0
        r = s["tp"] / (s["tp"] + s["fn"]) if (s["tp"] + s["fn"]) else 0.0
        f1 = (2 * p * r / (p + r)) if (p + r) else 0.0
        field_metrics[f] = {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f1, 4), **s}

    f_prec = fraud_tp / (fraud_tp + fraud_fp) if (fraud_tp + fraud_fp) else 0.0
    f_rec = fraud_tp / (fraud_tp + fraud_fn) if (fraud_tp + fraud_fn) else 0.0

    avg_latencies = {k: round(sum(v) / len(v), 1) for k, v in stage_totals.items()}
    total_wall_s = round(time.perf_counter() - t_eval_start, 2)

    return {
        "n_claims": n,
        "decision_accuracy": round(decision_correct / n, 4),
        "decision_correct": decision_correct,
        "exact_payable_accuracy": round(exact_payable / n, 4),
        "exact_payable_count": exact_payable,
        "payable_within_1_inr_accuracy": round(tol1_payable / n, 4),
        "payable_mae_inr": round(sum(abs_errors) / n, 2),
        "field_metrics": field_metrics,
        "fraud_detection": {
            "tp": fraud_tp,
            "fp": fraud_fp,
            "fn": fraud_fn,
            "precision": round(f_prec, 4),
            "recall": round(f_rec, 4),
        },
        "avg_stage_latencies_ms": avg_latencies,
        "total_wall_seconds": total_wall_s,
        "estimated_cost_per_claim_inr": 0.12,  # Local RapidOCR CPU + FastAPI + Postgres (~₹0.12/claim compute, zero LLM API fee)
        "per_claim": per_claim,
    }


def run_m7_policy_change_eval() -> Dict[str, Any]:
    """Compare BEFORE (pre-2027 rules forced) vs AFTER (cutoff 2027-01-01 rules active)."""
    cases = json.loads((BACKEND_DIR / "eval" / "new_policy_cases.json").read_text())

    def _eval_with_cutoff(cutoff: date) -> Dict[str, Any]:
        dec_ok = pay_ok = type_ok = ver_ok = 0
        details = []
        for c in cases:
            inp = AdjudicationInput(
                claim_id=c["case_id"],
                policy_number="SYNTH-POL",
                plan_name=c["plan_name"],
                sum_insured=Decimal(str(c["sum_insured"])),
                first_policy_start_date=date.fromisoformat(c["first_policy_start_date"]),
                member_age_at_policy=c["member_age"],
                member_dob=None,
                patient_age_from_docs=c["member_age"],
                admission_date=date.fromisoformat(c["admission_date"]),
                discharge_date=date.fromisoformat(c["discharge_date"]),
                diagnosis=c["diagnosis"],
                procedure=c["procedure"],
                line_items=c["line_items"],
                total_billed=sum((Decimal(it["amount_str"]) for it in c["line_items"]), Decimal("0.00")),
                room_type=c.get("room_type"),
                room_rate_per_day=Decimal(str(c["room_rate_per_day"])) if c.get("room_rate_per_day") else None,
                stay_days=c.get("stay_days"),
                is_daycare_phrase=bool(c.get("is_daycare_phrase", False)),
                network=c.get("network"),
                cutoff_date=cutoff,
            )
            res = adjudicate_claim(inp)
            d_match = res.decision == c["expected_decision"]
            p_match = int(res.payable_amount) == int(c["expected_payable"])
            t_match = res.claim_type == c["expected_claim_type"]
            v_match = res.policy_version == c["expected_policy_version"]
            dec_ok += int(d_match)
            pay_ok += int(p_match)
            type_ok += int(t_match)
            ver_ok += int(v_match)
            details.append({
                "case_id": c["case_id"],
                "expected_payable": c["expected_payable"],
                "predicted_payable": int(res.payable_amount),
                "expected_decision": c["expected_decision"],
                "predicted_decision": res.decision,
                "expected_type": c["expected_claim_type"],
                "predicted_type": res.claim_type,
                "expected_version": c["expected_policy_version"],
                "predicted_version": res.policy_version,
                "exact_match": d_match and p_match and t_match and v_match,
                "reason": res.decision_reason,
            })
        n = len(cases)
        return {
            "n_cases": n,
            "decision_accuracy": round(dec_ok / n, 4),
            "exact_payable_accuracy": round(pay_ok / n, 4),
            "claim_type_accuracy": round(type_ok / n, 4),
            "policy_version_accuracy": round(ver_ok / n, 4),
            "details": details,
        }

    # BEFORE = old cutoff pushed to 2099-01-01 so new Jan 2027 rules are inactive
    before = _eval_with_cutoff(date(2099, 1, 1))
    # AFTER = real cutoff 2027-01-01 active
    after = _eval_with_cutoff(date(2027, 1, 1))
    return {"before_change_request": before, "after_change_request": after}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed-db", action="store_true", help="Keep gold claims in DB as seeded workbench claims")
    parser.add_argument("--use-live-soap", action="store_true", help="Fetch missing policies from live SOAP sandbox")
    parser.add_argument("--output", default=str(BACKEND_DIR / "eval" / "latest_eval_results.json"))
    args = parser.parse_args()

    print("=== GOLD SET (20 CLAIMS) EVALUATION ===")
    gold_res = run_gold_eval(seed_db=args.seed_db, use_live_soap=args.use_live_soap)

    print("\n=== JAN 2027 POLICY CHANGE (7 CASES) BEFORE vs AFTER ===")
    m7_res = run_m7_policy_change_eval()
    print(f"BEFORE (old rules): payable_acc={m7_res['before_change_request']['exact_payable_accuracy']*100:.1f}%, "
          f"version_acc={m7_res['before_change_request']['policy_version_accuracy']*100:.1f}%")
    print(f"AFTER  (new rules): payable_acc={m7_res['after_change_request']['exact_payable_accuracy']*100:.1f}%, "
          f"version_acc={m7_res['after_change_request']['policy_version_accuracy']*100:.1f}%")

    summary = {
        "gold_set_20": gold_res,
        "policy_change_2027": m7_res,
    }
    Path(args.output).write_text(json.dumps(summary, indent=2))
    print(f"\nSaved evaluation report to {args.output}")
    print(f"GOLD SUMMARY: decision={gold_res['decision_correct']}/20 ({gold_res['decision_accuracy']*100:.1f}%), "
          f"exact_payable={gold_res['exact_payable_count']}/20 ({gold_res['exact_payable_accuracy']*100:.1f}%), "
          f"MAE=INR {gold_res['payable_mae_inr']:.2f}")


if __name__ == "__main__":
    main()
