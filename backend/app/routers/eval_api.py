"""Mandatory Automated Evaluation API (exact required contract).

POST /api/eval/claims
  Body: {"claim_id": "CLM001", "policy_number": "POL001", "files": ["https://..."], "network": true}
  Resp: {"status_url": "/api/eval/claims/CLM001/status"}

GET /api/eval/claims/{claim_id}/status
  Resp when ready:
  {
    "status": "ready",
    "result": {
      "decision": "partial",
      "payable_amount": 35000,
      "claim_type": "daycare",
      "fields": {
        "patient_name": "Example",
        "admission_date": "2027-01-05",
        "discharge_date": "2027-01-05",
        "diagnosis": "Cataract",
        "total_billed": 50000
      },
      "fraud_flags": []
    }
  }
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Claim, Document, ExtractedField, Deduction, FraudFlag, ProcessingJob
from app.schemas import (
    EvalClaimFields,
    EvalClaimRequest,
    EvalClaimResult,
    EvalClaimStatusResponse,
    EvalClaimSubmittedResponse,
)
from app.services.audit import log_audit_event
from app.services.queue import enqueue_job, run_pending_jobs_for_claim

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


def _require_eval_enabled(request: Request) -> None:
    if not settings.EVAL_ENABLED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation API is disabled")
    if settings.EVAL_API_KEY:
        provided = request.headers.get("X-Eval-API-Key") or ""
        if provided != settings.EVAL_API_KEY:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid evaluation API key")


@router.post("/claims", response_model=EvalClaimSubmittedResponse, status_code=status.HTTP_202_ACCEPTED)
def submit_eval_claim(payload: EvalClaimRequest, request: Request, db: Session = Depends(get_db)):
    _require_eval_enabled(request)

    existing = db.query(Claim).filter(Claim.claim_id == payload.claim_id).first()
    if existing:
        # Reset for fresh re-evaluation run while keeping immutable audit trail
        db.query(Document).filter(Document.claim_db_id == existing.id).delete()
        db.query(ExtractedField).filter(ExtractedField.claim_db_id == existing.id).delete()
        db.query(Deduction).filter(Deduction.claim_db_id == existing.id).delete()
        db.query(FraudFlag).filter(FraudFlag.claim_db_id == existing.id).delete()
        db.query(ProcessingJob).filter(
            ProcessingJob.claim_db_id == existing.id,
            ProcessingJob.status.in_(["queued", "running"]),
        ).delete(synchronize_session=False)

        claim = existing
        claim.policy_number = payload.policy_number
        claim.network = payload.network
        claim.status = "queued"
        claim.progress_pct = 0
        claim.progress_stage = "queued"
        claim.error_message = None
        claim.source = "eval"
        claim.patient_name = None
        claim.patient_age = None
        claim.admission_date = None
        claim.discharge_date = None
        claim.diagnosis = None
        claim.procedure = None
        claim.total_billed = None
        claim.printed_total = None
        claim.payable_amount = None
        claim.auto_payable_amount = None
        claim.decision = None
        claim.auto_decision = None
        claim.claim_type = None
        claim.policy_version = None
        claim.fraud_flags_list = []
        claim.line_items_json = []
        claim.officer_reviewed = False
        claim.officer_overridden = False
        db.commit()
    else:
        claim = Claim(
            claim_id=payload.claim_id,
            policy_number=payload.policy_number,
            network=payload.network,
            source="eval",
            status="queued",
            progress_pct=0,
            progress_stage="queued",
            fraud_flags_list=[],
            line_items_json=[],
        )
        db.add(claim)
        db.commit()
        db.refresh(claim)

    log_audit_event(
        db,
        event_type="eval_claim_submitted",
        summary=f"Evaluation claim {claim.claim_id} queued ({len(payload.files)} file URL(s), network={payload.network})",
        actor="eval_api",
        claim_db_id=claim.id,
        claim_id_str=claim.claim_id,
        payload={"policy_number": payload.policy_number, "network": payload.network, "file_count": len(payload.files)},
        commit=True,
    )

    enqueue_job(db, claim.id, job_type="process_claim", payload={"files": payload.files})

    status_path = f"/api/eval/claims/{claim.claim_id}/status"
    return EvalClaimSubmittedResponse(status_url=status_path)


@router.get(
    "/claims/{claim_id}/status",
    response_model=EvalClaimStatusResponse,
    response_model_exclude_none=True,
)
def get_eval_claim_status(claim_id: str, request: Request, db: Session = Depends(get_db)):
    _require_eval_enabled(request)

    claim = db.query(Claim).filter(Claim.claim_id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Claim '{claim_id}' not found")

    if settings.QUEUE_BACKEND == "serverless" and claim.status == "queued":
        run_pending_jobs_for_claim(db, claim.id, job_types=["process_claim"])
        db.refresh(claim)

    if claim.status in ("queued", "processing"):
        return EvalClaimStatusResponse(status=claim.status)

    if claim.status == "failed":
        return EvalClaimStatusResponse(status="failed", error=claim.error_message or "Claim processing failed")

    # Ready state: return EXACT required structure
    payable_num = int(round(float(claim.payable_amount or 0)))
    billed_num = int(round(float(claim.total_billed))) if claim.total_billed is not None else None

    return EvalClaimStatusResponse(
        status="ready",
        result=EvalClaimResult(
            decision=claim.decision or "query",  # type: ignore[arg-type]
            payable_amount=payable_num,
            claim_type=claim.claim_type or "inpatient",  # type: ignore[arg-type]
            fields=EvalClaimFields(
                patient_name=claim.patient_name,
                admission_date=claim.admission_date.isoformat() if claim.admission_date else None,
                discharge_date=claim.discharge_date.isoformat() if claim.discharge_date else None,
                diagnosis=claim.diagnosis,
                total_billed=billed_num,
            ),
            fraud_flags=list(claim.fraud_flags_list or []),
        ),
    )
