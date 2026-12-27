"""Officer Workbench Claims API (dashboard metrics, queue, upload, detail, actions, SOAP sync, chat)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy import asc, desc, func, or_
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import (
    Claim,
    Document,
    DocumentPage,
    ExtractedField,
    OfficerAction,
    User,
)
from app.routers.auth import get_current_user, get_optional_user
from app.schemas import (
    ClaimChatRequest,
    DashboardMetrics,
    FieldCorrectionRequest,
    NetworkUpdateRequest,
    OfficerDecisionAction,
    SoapSyncRequest,
)
from app.services.audit import log_audit_event
from app.services.chat import answer_claim_question
from app.services.extractor import parse_date_str, parse_decimal_amount
from app.services.pipeline import run_adjudication_only
from app.services.queue import enqueue_job, run_pending_jobs_for_claim
from app.services.soap_client import SoapError, soap_client
from app.services.storage import save_claim_document

router = APIRouter(prefix="/api", tags=["claims"])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _serialize_claim_summary(c: Claim) -> Dict[str, Any]:
    return {
        "id": c.id,
        "claim_id": c.claim_id,
        "policy_number": c.policy_number,
        "source": c.source,
        "status": c.status,
        "progress_pct": c.progress_pct,
        "progress_stage": c.progress_stage,
        "error_message": c.error_message,
        "patient_name": c.patient_name,
        "hospital_name": c.hospital_name,
        "network": c.network,
        "admission_date": c.admission_date.isoformat() if c.admission_date else None,
        "discharge_date": c.discharge_date.isoformat() if c.discharge_date else None,
        "diagnosis": c.diagnosis,
        "total_billed": float(c.total_billed) if c.total_billed is not None else None,
        "payable_amount": float(c.payable_amount) if c.payable_amount is not None else None,
        "auto_payable_amount": float(c.auto_payable_amount) if c.auto_payable_amount is not None else None,
        "decision": c.decision,
        "auto_decision": c.auto_decision,
        "claim_type": c.claim_type,
        "policy_version": c.policy_version,
        "policy_plan": c.policy_plan,
        "fraud_flags": list(c.fraud_flags_list or []),
        "officer_reviewed": c.officer_reviewed,
        "officer_overridden": c.officer_overridden,
        "soap_sync_status": c.soap_sync_status,
        "soap_reference_number": c.soap_reference_number,
        "processing_duration_ms": c.processing_duration_ms,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


def _serialize_claim_detail(c: Claim) -> Dict[str, Any]:
    base = _serialize_claim_summary(c)
    base.update({
        "patient_age": c.patient_age,
        "patient_sex": c.patient_sex,
        "bill_number": c.bill_number,
        "procedure": c.procedure,
        "room_type": c.room_type,
        "room_rate_per_day": float(c.room_rate_per_day) if c.room_rate_per_day is not None else None,
        "stay_days": c.stay_days,
        "printed_total": float(c.printed_total) if c.printed_total is not None else None,
        "is_accident": c.is_accident,
        "is_daycare_phrase": c.is_daycare_phrase,
        "number_of_eyes": c.number_of_eyes,
        "policy_member_name": c.policy_member_name,
        "policy_age": c.policy_age,
        "policy_dob": c.policy_dob.isoformat() if c.policy_dob else None,
        "policy_gender": c.policy_gender,
        "policy_sum_insured": float(c.policy_sum_insured) if c.policy_sum_insured is not None else None,
        "first_policy_start_date": c.first_policy_start_date.isoformat() if c.first_policy_start_date else None,
        "decision_reason": c.decision_reason,
        "policy_clauses": list(c.policy_clauses or []),
        "rule_snapshot": c.rule_snapshot,
        "reviewed_by": c.reviewed_by,
        "reviewed_at": c.reviewed_at.isoformat() if c.reviewed_at else None,
        "override_reason": c.override_reason,
        "soap_request_id": c.soap_request_id,
        "soap_sync_error": c.soap_sync_error,
        "soap_synced_at": c.soap_synced_at.isoformat() if c.soap_synced_at else None,
        "stage_latencies_ms": c.stage_latencies_ms,
        "line_items": c.line_items_json or [],
        "documents": [
            {
                "id": d.id,
                "filename": d.filename,
                "content_type": d.content_type,
                "file_size_bytes": d.file_size_bytes,
                "sha256_hash": d.sha256_hash,
                "page_count": d.page_count,
                "primary_category": d.primary_category,
                "file_url": f"/api/documents/{d.id}/file",
                "pages": [
                    {
                        "id": p.id,
                        "page_number": p.page_number,
                        "category": p.category,
                        "classification_confidence": p.classification_confidence,
                        "image_url": f"/api/pages/{p.id}/image",
                        "image_width": p.image_width,
                        "image_height": p.image_height,
                        "ocr_engine": p.ocr_engine,
                        "ocr_text": p.ocr_text,
                        "ocr_blocks": p.ocr_blocks_json or [],
                    }
                    for p in sorted(d.pages, key=lambda x: x.page_number)
                ],
            }
            for d in sorted(c.documents, key=lambda x: x.id)
        ],
        "extracted_fields": [
            {
                "id": ef.id,
                "field_name": ef.field_name,
                "field_value": ef.field_value,
                "confidence": ef.confidence,
                "source_document_id": ef.source_document_id,
                "source_page_number": ef.source_page_number,
                "source_text": ef.source_text,
                "bbox": ef.bbox_json,
                "edited_by_officer": ef.edited_by_officer,
            }
            for ef in sorted(c.extracted_fields, key=lambda x: (x.field_name, x.id))
        ],
        "deductions": [
            {
                "id": d.id,
                "step_order": d.step_order,
                "rule_id": d.rule_id,
                "clause_ref": d.clause_ref,
                "category": d.category,
                "line_item_name": d.line_item_name,
                "original_amount": float(d.original_amount),
                "deduction_amount": float(d.deduction_amount),
                "remaining_amount": float(d.remaining_amount),
                "reason": d.reason,
                "policy_document": d.policy_document,
                "policy_page": d.policy_page,
            }
            for d in sorted(c.deductions, key=lambda x: x.step_order)
        ],
        "fraud_signals": [
            {
                "id": f.id,
                "flag_type": f.flag_type,
                "severity": f.severity,
                "summary": f.summary,
                "explanation": f.explanation,
                "evidence": f.evidence_json,
                "resolved": f.resolved,
            }
            for f in sorted(c.fraud_signals, key=lambda x: x.id)
        ],
        "officer_actions": [
            {
                "id": a.id,
                "actor": a.actor,
                "actor_role": a.actor_role,
                "action_type": a.action_type,
                "previous_value": a.previous_value_json,
                "new_value": a.new_value_json,
                "reason": a.reason,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in sorted(c.officer_actions, key=lambda x: x.created_at, reverse=True)
        ],
        "soap_logs": [
            {
                "id": sl.id,
                "operation": sl.operation,
                "request_id": sl.request_id,
                "status": sl.status,
                "fault_code": sl.fault_code,
                "reference_number": sl.reference_number,
                "duration_ms": sl.duration_ms,
                "attempt": sl.attempt,
                "error_message": sl.error_message,
                "created_at": sl.created_at.isoformat() if sl.created_at else None,
            }
            for sl in sorted(c.soap_logs, key=lambda x: x.created_at, reverse=True)[:20]
        ],
    })
    return base


@router.get("/dashboard/metrics", response_model=DashboardMetrics)
def dashboard_metrics(db: Session = Depends(get_db)):
    claims = db.query(Claim).all()
    total = len(claims)
    pending = sum(1 for c in claims if c.status == "queued")
    processing = sum(1 for c in claims if c.status == "processing")
    ready_review = sum(1 for c in claims if c.status == "ready" and not c.officer_reviewed)
    completed = sum(1 for c in claims if c.officer_reviewed)
    failed = sum(1 for c in claims if c.status == "failed")
    flagged = sum(1 for c in claims if c.fraud_flags_list)

    durs = [c.processing_duration_ms for c in claims if c.processing_duration_ms is not None]
    avg_proc_ms = round(sum(durs) / len(durs), 1) if durs else None

    turnarounds = []
    for c in claims:
        if c.processing_completed_at and c.created_at:
            delta = (c.processing_completed_at - c.created_at).total_seconds()
            if delta >= 0:
                turnarounds.append(delta)
    avg_tat = round(sum(turnarounds) / len(turnarounds), 2) if turnarounds else None

    total_billed = round(sum(float(c.total_billed or 0) for c in claims), 2)
    total_payable = round(sum(float(c.payable_amount or 0) for c in claims), 2)

    dec_bd: Dict[str, int] = {}
    type_bd: Dict[str, int] = {}
    fraud_bd: Dict[str, int] = {}
    soap_bd: Dict[str, int] = {}
    ver_bd: Dict[str, int] = {}

    for c in claims:
        if c.decision:
            dec_bd[c.decision] = dec_bd.get(c.decision, 0) + 1
        if c.claim_type:
            type_bd[c.claim_type] = type_bd.get(c.claim_type, 0) + 1
        for f in (c.fraud_flags_list or []):
            fraud_bd[f] = fraud_bd.get(f, 0) + 1
        soap_bd[c.soap_sync_status] = soap_bd.get(c.soap_sync_status, 0) + 1
        if c.policy_version:
            ver_bd[c.policy_version] = ver_bd.get(c.policy_version, 0) + 1

    return DashboardMetrics(
        total_claims=total,
        pending_claims=pending,
        processing_claims=processing,
        ready_for_review=ready_review,
        flagged_claims=flagged,
        completed_claims=completed,
        failed_claims=failed,
        average_processing_time_ms=avg_proc_ms,
        average_turnaround_seconds=avg_tat,
        total_billed_inr=total_billed,
        total_payable_inr=total_payable,
        decision_breakdown=dec_bd,
        claim_type_breakdown=type_bd,
        fraud_flag_breakdown=fraud_bd,
        soap_sync_breakdown=soap_bd,
        policy_version_breakdown=ver_bd,
        data_residency_region=settings.DATA_RESIDENCY_REGION,
    )


@router.get("/claims")
def list_claims(
    search: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    decision: Optional[str] = Query(default=None),
    claim_type: Optional[str] = Query(default=None),
    fraud_flag: Optional[str] = Query(default=None),
    policy_version: Optional[str] = Query(default=None),
    sort_by: str = Query(default="created_at"),
    sort_dir: str = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    q = db.query(Claim)
    if search:
        s = f"%{search.strip()}%"
        q = q.filter(
            or_(
                Claim.claim_id.ilike(s),
                Claim.policy_number.ilike(s),
                Claim.patient_name.ilike(s),
                Claim.hospital_name.ilike(s),
                Claim.diagnosis.ilike(s),
            )
        )
    if status_filter:
        q = q.filter(Claim.status == status_filter)
    if decision:
        q = q.filter(Claim.decision == decision)
    if claim_type:
        q = q.filter(Claim.claim_type == claim_type)
    if policy_version:
        q = q.filter(Claim.policy_version == policy_version)

    sort_col_map = {
        "created_at": Claim.created_at,
        "admission_date": Claim.admission_date,
        "payable_amount": Claim.payable_amount,
        "total_billed": Claim.total_billed,
        "claim_id": Claim.claim_id,
    }
    col = sort_col_map.get(sort_by, Claim.created_at)
    q = q.order_by(asc(col) if sort_dir.lower() == "asc" else desc(col))

    all_rows = q.all()
    if fraud_flag:
        if fraud_flag == "any":
            all_rows = [c for c in all_rows if c.fraud_flags_list]
        elif fraud_flag == "none":
            all_rows = [c for c in all_rows if not c.fraud_flags_list]
        else:
            all_rows = [c for c in all_rows if fraud_flag in (c.fraud_flags_list or [])]

    total = len(all_rows)
    start = (page - 1) * page_size
    items = all_rows[start : start + page_size]

    return {
        "items": [_serialize_claim_summary(c) for c in items],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
    }


@router.post("/claims/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_claim(
    claim_id: Optional[str] = Form(default=None),
    policy_number: Optional[str] = Form(default=None),
    network: Optional[str] = Form(default=None),
    files: List[UploadFile] = File(...),
    user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if not files:
        raise HTTPException(status_code=400, detail="At least one document file is required")

    cid = (claim_id or f"CLM-{uuid.uuid4().hex[:6].upper()}").strip()
    if db.query(Claim).filter(Claim.claim_id == cid).first():
        raise HTTPException(status_code=409, detail=f"Claim ID '{cid}' already exists")

    net_bool: Optional[bool] = None
    if network is not None and network.strip() != "":
        low = network.strip().lower()
        if low in ("true", "1", "yes", "network"):
            net_bool = True
        elif low in ("false", "0", "no", "non-network", "non_network"):
            net_bool = False

    claim = Claim(
        claim_id=cid,
        policy_number=policy_number.strip() if policy_number and policy_number.strip() else None,
        network=net_bool,
        source="workbench",
        status="queued",
        progress_pct=0,
        progress_stage="queued",
        fraud_flags_list=[],
        line_items_json=[],
    )
    db.add(claim)
    db.commit()
    db.refresh(claim)

    saved_count = 0
    for uf in files:
        raw = await uf.read()
        try:
            meta = save_claim_document(cid, uf.filename or "upload.bin", raw, uf.content_type)
        except ValueError as exc:
            # Rollback claim creation on invalid upload
            db.delete(claim)
            db.commit()
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        doc = Document(
            claim_db_id=claim.id,
            filename=meta["filename"],
            safe_filename=meta["safe_filename"],
            storage_path=meta["storage_path"],
            content_type=meta["content_type"],
            file_size_bytes=meta["file_size_bytes"],
            sha256_hash=meta["sha256_hash"],
            file_data=meta.get("file_data"),
        )
        db.add(doc)
        saved_count += 1
    db.commit()

    actor = user.username if user else "officer"
    log_audit_event(
        db,
        event_type="claim_uploaded",
        summary=f"Created claim {cid} with {saved_count} uploaded document(s)",
        actor=actor,
        claim_db_id=claim.id,
        claim_id_str=cid,
        payload={"policy_number": claim.policy_number, "network": claim.network, "file_count": saved_count},
        commit=True,
    )

    enqueue_job(db, claim.id, job_type="process_claim")
    return _serialize_claim_summary(claim)


@router.get("/claims/{claim_id}")
def get_claim_detail(claim_id: str, db: Session = Depends(get_db)):
    claim = db.query(Claim).filter(Claim.claim_id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=404, detail=f"Claim '{claim_id}' not found")
    if settings.QUEUE_BACKEND == "serverless" and claim.status == "queued":
        run_pending_jobs_for_claim(db, claim.id, job_types=["process_claim"])
        db.refresh(claim)
    return _serialize_claim_detail(claim)


@router.get("/documents/{document_id}/file")
def download_document_file(document_id: int, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    p = Path(doc.storage_path).resolve()
    if settings.STORAGE_DIR.resolve() in p.parents and p.exists():
        return FileResponse(path=str(p), media_type=doc.content_type, filename=doc.filename)
    if doc.file_data:
        return Response(
            content=doc.file_data,
            media_type=doc.content_type,
            headers={"Content-Disposition": f'inline; filename="{doc.filename}"'},
        )
    raise HTTPException(status_code=404, detail="Stored document missing")


@router.get("/pages/{page_id}/image")
def get_page_image(page_id: int, db: Session = Depends(get_db)):
    pg = db.query(DocumentPage).filter(DocumentPage.id == page_id).first()
    if not pg:
        raise HTTPException(status_code=404, detail="Page image not found")
    if pg.image_path:
        p = Path(pg.image_path).resolve()
        if settings.STORAGE_DIR.resolve() in p.parents and p.exists():
            return FileResponse(path=str(p), media_type="image/png")
    if pg.image_data:
        return Response(content=pg.image_data, media_type="image/png")
    raise HTTPException(status_code=404, detail="Rendered page image missing")


@router.post("/claims/{claim_id}/decision")
def officer_decision_action(
    claim_id: str,
    payload: OfficerDecisionAction,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.claim_id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")

    prev = {
        "decision": claim.decision,
        "payable_amount": float(claim.payable_amount) if claim.payable_amount is not None else None,
        "officer_reviewed": claim.officer_reviewed,
        "officer_overridden": claim.officer_overridden,
    }

    if payload.action == "approve":
        claim.officer_reviewed = True
        claim.reviewed_by = user.username
        claim.reviewed_at = _utcnow()
        claim.override_reason = payload.reason
    elif payload.action == "override_decision":
        if not payload.decision:
            raise HTTPException(status_code=400, detail="decision is required for override_decision")
        claim.decision = payload.decision
        if payload.payable_amount is not None:
            claim.payable_amount = Decimal(str(payload.payable_amount))
        elif payload.decision == "reject":
            claim.payable_amount = Decimal("0.00")
        claim.officer_reviewed = True
        claim.officer_overridden = True
        claim.reviewed_by = user.username
        claim.reviewed_at = _utcnow()
        claim.override_reason = payload.reason
    elif payload.action == "override_amount":
        if payload.payable_amount is None:
            raise HTTPException(status_code=400, detail="payable_amount is required for override_amount")
        claim.payable_amount = Decimal(str(payload.payable_amount))
        if payload.decision:
            claim.decision = payload.decision
        claim.officer_reviewed = True
        claim.officer_overridden = True
        claim.reviewed_by = user.username
        claim.reviewed_at = _utcnow()
        claim.override_reason = payload.reason

    new_val = {
        "decision": claim.decision,
        "payable_amount": float(claim.payable_amount) if claim.payable_amount is not None else None,
        "officer_reviewed": claim.officer_reviewed,
        "officer_overridden": claim.officer_overridden,
    }

    db.add(
        OfficerAction(
            claim_db_id=claim.id,
            actor=user.username,
            actor_role=user.role,
            action_type=payload.action,
            previous_value_json=prev,
            new_value_json=new_val,
            reason=payload.reason,
        )
    )
    log_audit_event(
        db,
        event_type=f"officer_{payload.action}",
        summary=f"Officer {user.username} performed {payload.action} on {claim.claim_id}: {payload.reason}",
        actor=user.username,
        claim_db_id=claim.id,
        claim_id_str=claim.claim_id,
        payload={"previous": prev, "new": new_val, "reason": payload.reason},
    )
    db.commit()
    db.refresh(claim)
    return _serialize_claim_detail(claim)


@router.patch("/claims/{claim_id}/fields")
def correct_claim_field(
    claim_id: str,
    payload: FieldCorrectionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.claim_id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")

    allowed = {
        "patient_name", "patient_age", "hospital_name", "bill_number",
        "admission_date", "discharge_date", "diagnosis", "procedure",
        "total_billed", "room_rate_per_day", "stay_days", "room_type",
        "policy_number", "is_daycare_phrase", "is_accident", "number_of_eyes",
    }
    fname = payload.field_name.strip()
    if fname not in allowed:
        raise HTTPException(status_code=400, detail=f"Field '{fname}' cannot be edited")

    prev_val = getattr(claim, fname)
    prev_str = prev_val.isoformat() if hasattr(prev_val, "isoformat") else (str(prev_val) if prev_val is not None else None)

    val = payload.new_value.strip() if payload.new_value is not None else None
    if fname in ("admission_date", "discharge_date"):
        setattr(claim, fname, parse_date_str(val) if val else None)
    elif fname in ("total_billed", "room_rate_per_day"):
        setattr(claim, fname, parse_decimal_amount(val) if val else None)
    elif fname in ("patient_age", "stay_days", "number_of_eyes"):
        setattr(claim, fname, int(val) if val and val.isdigit() else None)
    elif fname in ("is_daycare_phrase", "is_accident"):
        setattr(claim, fname, (val or "").lower() in ("true", "1", "yes"))
    else:
        setattr(claim, fname, val)

    # Mark/append ExtractedField record as officer-edited
    ef = db.query(ExtractedField).filter(ExtractedField.claim_db_id == claim.id, ExtractedField.field_name == fname).first()
    if ef:
        ef.field_value = val
        ef.normalized_value = val
        ef.edited_by_officer = True
    else:
        db.add(ExtractedField(claim_db_id=claim.id, field_name=fname, field_value=val, normalized_value=val, confidence=1.0, edited_by_officer=True))

    db.add(
        OfficerAction(
            claim_db_id=claim.id,
            actor=user.username,
            actor_role=user.role,
            action_type="edit_field",
            previous_value_json={fname: prev_str},
            new_value_json={fname: val},
            reason=payload.reason,
        )
    )
    log_audit_event(
        db, "officer_field_corrected",
        f"Officer {user.username} corrected {fname} on {claim.claim_id}: '{prev_str}' -> '{val}'",
        actor=user.username, claim_db_id=claim.id, claim_id_str=claim.claim_id,
        payload={"field": fname, "previous": prev_str, "new": val, "reason": payload.reason},
    )
    db.commit()

    if payload.recalculate:
        run_adjudication_only(db, claim, actor=user.username)
    db.refresh(claim)
    return _serialize_claim_detail(claim)


@router.patch("/claims/{claim_id}/network")
def update_network_status(
    claim_id: str,
    payload: NetworkUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.claim_id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")

    prev = {"network": claim.network}
    claim.network = payload.network
    db.add(
        OfficerAction(
            claim_db_id=claim.id,
            actor=user.username,
            actor_role=user.role,
            action_type="set_network",
            previous_value_json=prev,
            new_value_json={"network": payload.network},
            reason=payload.reason,
        )
    )
    log_audit_event(
        db, "officer_network_updated",
        f"Officer {user.username} set network={payload.network} on {claim.claim_id}: {payload.reason}",
        actor=user.username, claim_db_id=claim.id, claim_id_str=claim.claim_id,
        payload={"previous": prev, "new": {"network": payload.network}, "reason": payload.reason},
    )
    db.commit()
    if payload.recalculate:
        run_adjudication_only(db, claim, actor=user.username)
    db.refresh(claim)
    return _serialize_claim_detail(claim)


@router.post("/claims/{claim_id}/recalculate")
def recalculate_claim(
    claim_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.claim_id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")
    run_adjudication_only(db, claim, actor=user.username)
    db.refresh(claim)
    return _serialize_claim_detail(claim)


@router.post("/claims/{claim_id}/soap-sync", status_code=status.HTTP_202_ACCEPTED)
def sync_claim_to_soap(
    claim_id: str,
    payload: SoapSyncRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.claim_id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")
    if claim.status != "ready":
        raise HTTPException(status_code=400, detail="Only ready claims can be synchronized to SOAP")

    if payload.force_reconcile:
        try:
            remote = soap_client.get_claim_status(claim.claim_id, db=db, claim_db_id=claim.id)
            if remote.get("ReferenceNumber"):
                claim.soap_sync_status = "synced"
                claim.soap_reference_number = remote["ReferenceNumber"]
                claim.soap_sync_error = None
                claim.soap_synced_at = _utcnow()
                db.commit()
            return {"status": "reconciled", "remote": remote, "claim": _serialize_claim_summary(claim)}
        except SoapError as exc:
            return {"status": "error", "error": str(exc)}

    if not claim.soap_request_id:
        claim.soap_request_id = f"STARR-{claim.claim_id}-{uuid.uuid4().hex[:8]}"
    claim.soap_sync_status = "pending"
    claim.soap_sync_error = None
    db.commit()

    enqueue_job(db, claim.id, job_type="sync_soap")
    log_audit_event(
        db, "soap_sync_queued",
        f"Officer {user.username} queued SOAP synchronization for {claim.claim_id} (RequestId={claim.soap_request_id})",
        actor=user.username, claim_db_id=claim.id, claim_id_str=claim.claim_id, commit=True,
    )
    if settings.QUEUE_BACKEND == "serverless":
        run_pending_jobs_for_claim(db, claim.id, job_types=["sync_soap"])
        db.refresh(claim)
        return {"status": claim.soap_sync_status, "request_id": claim.soap_request_id, "reference_number": claim.soap_reference_number}
    return {"status": "queued", "request_id": claim.soap_request_id}


@router.post("/claims/{claim_id}/chat")
def claim_chat(
    claim_id: str,
    payload: ClaimChatRequest,
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.claim_id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")
    return answer_claim_question(claim, payload.question)
