"""End-to-end claim processing pipeline.

Stages:
1. Download remote files (for eval/URL claims) with safe SSRF & size checks
2. Render PDF/image pages to PNG
3. Run local RapidOCR (blocks + bounding boxes)
4. Classify each page (bill, discharge, prescription, ID, other)
5. Extract structured fields with page/text/bbox provenance
6. Fetch authoritative policy record from legacy SOAP core (with retries & session renewal)
7. Run all 4 fraud & quality detectors (duplicate_bill, impossible_dates, total_mismatch, name_age_mismatch)
8. Run deterministic adjudication engine (M3 + M7)
9. Persist deductions, fraud flags, rule snapshot, audit events, and stage latencies
"""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Claim,
    Deduction,
    Document,
    DocumentPage,
    ExtractedField,
    FraudFlag,
)
from app.services.adjudicator import AdjudicationInput, adjudicate_claim
from app.services.audit import log_audit_event
from app.services.classifier import classify_page
from app.services.extractor import extract_claim_data, parse_date_str
from app.services.fraud import detect_fraud_signals
from app.services.ocr import render_document_pages, run_ocr_on_image
from app.services.soap_client import SoapError, soap_client
from app.services.storage import claim_storage_dir, download_remote_file, ensure_local_file, save_claim_document

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _set_progress(db: Session, claim: Claim, pct: int, stage: str, status: str = "processing") -> None:
    claim.status = status
    claim.progress_pct = pct
    claim.progress_stage = stage
    db.commit()


def run_adjudication_only(db: Session, claim: Claim, actor: str = "system") -> Claim:
    """Re-run fraud detection & deterministic adjudication from already-persisted claim data.

    Used after officer edits (extracted fields, network status) without re-running OCR!
    """
    # Build bill records & doc observations from extracted fields + existing docs
    doc_observations: List[Dict[str, Any]] = []
    by_doc_page: Dict[tuple, Dict[str, Any]] = {}
    for ef in claim.extracted_fields:
        key = (ef.source_document_id, ef.source_page_number)
        if key not in by_doc_page:
            by_doc_page[key] = {
                "document_id": ef.source_document_id,
                "page_number": ef.source_page_number,
                "category": "other",
            }
        if ef.field_name == "patient_name":
            by_doc_page[key]["patient_name"] = ef.field_value
        elif ef.field_name == "id_member_name":
            by_doc_page[key]["patient_name"] = ef.field_value
            by_doc_page[key]["category"] = "ID"
        elif ef.field_name == "patient_age" and ef.field_value and ef.field_value.isdigit():
            by_doc_page[key]["patient_age"] = int(ef.field_value)
        elif ef.field_name == "admission_date":
            by_doc_page[key]["admission_date"] = ef.field_value
        elif ef.field_name == "discharge_date":
            by_doc_page[key]["discharge_date"] = ef.field_value
    doc_observations = list(by_doc_page.values())

    doc_hashes = [d.sha256_hash for d in claim.documents if d.primary_category == "bill" and d.sha256_hash]
    page_hashes = [
        p.page_hash
        for d in claim.documents
        for p in d.pages
        if p.category == "bill" and p.page_hash
    ]

    bill_records = []
    if claim.printed_total is not None and claim.line_items_json:
        bill_records.append({
            "document_id": None,
            "page_number": 1,
            "bill_number": claim.bill_number,
            "hospital_name": claim.hospital_name,
            "printed_total": claim.printed_total,
            "line_items": claim.line_items_json,
        })

    flags = detect_fraud_signals(
        db=db,
        claim=claim,
        bill_records=bill_records,
        doc_observations=doc_observations,
        doc_hashes=doc_hashes,
        page_hashes=page_hashes,
        printed_total=claim.printed_total,
        line_items=claim.line_items_json or [],
        policy_member_name=claim.policy_member_name,
        policy_age=claim.policy_age,
    )

    # Clear & rewrite fraud flags and deductions atomically
    db.query(FraudFlag).filter(FraudFlag.claim_db_id == claim.id).delete()
    db.query(Deduction).filter(Deduction.claim_db_id == claim.id).delete()

    flag_codes = []
    for f in flags:
        flag_codes.append(f["flag_type"])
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

    plan_name = claim.policy_plan
    sum_insured = Decimal(str(claim.policy_sum_insured)) if claim.policy_sum_insured is not None else None
    total_billed = Decimal(str(claim.total_billed)) if claim.total_billed is not None else None
    room_rate = Decimal(str(claim.room_rate_per_day)) if claim.room_rate_per_day is not None else None

    adj_input = AdjudicationInput(
        claim_id=claim.claim_id,
        policy_number=claim.policy_number,
        plan_name=plan_name,
        sum_insured=sum_insured,
        first_policy_start_date=claim.first_policy_start_date,
        member_age_at_policy=claim.policy_age,
        member_dob=claim.policy_dob,
        patient_age_from_docs=claim.patient_age,
        admission_date=claim.admission_date,
        discharge_date=claim.discharge_date,
        diagnosis=claim.diagnosis,
        procedure=claim.procedure,
        line_items=claim.line_items_json or [],
        total_billed=total_billed,
        room_type=claim.room_type,
        room_rate_per_day=room_rate,
        stay_days=claim.stay_days,
        is_accident=bool(claim.is_accident),
        is_daycare_phrase=bool(claim.is_daycare_phrase),
        network=claim.network,
        number_of_eyes=int(claim.number_of_eyes or 1),
        fraud_flags=flags,
        cutoff_date=settings.POLICY_CHANGE_CUTOFF_DATE,
    )

    result = adjudicate_claim(adj_input)

    for dstep in result.deductions:
        db.add(
            Deduction(
                claim_db_id=claim.id,
                step_order=dstep.step_order,
                rule_id=dstep.rule_id,
                clause_ref=dstep.clause_ref,
                category=dstep.category,
                line_item_name=dstep.line_item_name,
                original_amount=dstep.original_amount,
                deduction_amount=dstep.deduction_amount,
                remaining_amount=dstep.remaining_amount,
                reason=dstep.reason,
                policy_document=dstep.policy_document,
                policy_page=dstep.policy_page,
            )
        )

    claim.claim_type = result.claim_type
    claim.policy_version = result.policy_version
    claim.auto_decision = result.decision
    claim.auto_payable_amount = result.payable_amount
    # Keep active decision updated unless officer manually locked an override on a non-recalc path
    claim.decision = result.decision
    claim.payable_amount = result.payable_amount
    claim.decision_reason = result.decision_reason
    claim.policy_clauses = result.policy_clauses
    claim.rule_snapshot = {
        **result.rule_snapshot,
        "calculation_summary": result.calculation_summary,
    }
    claim.fraud_flags_list = sorted(set(flag_codes))

    log_audit_event(
        db,
        event_type="adjudication_completed",
        summary=f"Adjudicated {claim.claim_id}: {result.decision.upper()} INR {float(result.payable_amount):,.0f} ({result.claim_type}, {result.policy_version})",
        actor=actor,
        claim_db_id=claim.id,
        claim_id_str=claim.claim_id,
        payload={
            "decision": result.decision,
            "payable_amount": float(result.payable_amount),
            "claim_type": result.claim_type,
            "policy_version": result.policy_version,
            "clauses": result.policy_clauses,
            "fraud_flags": claim.fraud_flags_list,
            "deduction_count": len(result.deductions),
        },
    )
    db.commit()
    db.refresh(claim)
    return claim


def process_claim_pipeline(
    db: Session,
    claim_db_id: int,
    remote_urls: Optional[List[str]] = None,
    soap_policy_override: Optional[Dict[str, Any]] = None,
) -> Claim:
    """Execute the full claim ingestion -> OCR -> extraction -> SOAP -> fraud -> adjudication pipeline."""
    claim = db.query(Claim).filter(Claim.id == claim_db_id).first()
    if not claim:
        raise ValueError(f"Claim DB ID {claim_db_id} not found")

    t_total_start = time.perf_counter()
    latencies: Dict[str, int] = {}
    claim.processing_started_at = _utcnow()
    claim.error_message = None
    _set_progress(db, claim, 10, "downloading_documents")

    # 1. Download remote URLs (if eval / URL-based claim)
    t0 = time.perf_counter()
    download_errors: List[str] = []
    if remote_urls:
        # Skip URLs already downloaded on retry
        existing_urls = {d.source_url for d in claim.documents if d.source_url}
        for url in remote_urls:
            if url in existing_urls:
                continue
            try:
                fname, data, ctype = download_remote_file(url)
                meta = save_claim_document(claim.claim_id, fname, data, ctype)
                doc = Document(
                    claim_db_id=claim.id,
                    filename=meta["filename"],
                    safe_filename=meta["safe_filename"],
                    storage_path=meta["storage_path"],
                    content_type=meta["content_type"],
                    file_size_bytes=meta["file_size_bytes"],
                    sha256_hash=meta["sha256_hash"],
                    source_url=url,
                    file_data=meta.get("file_data"),
                )
                db.add(doc)
                db.commit()
                log_audit_event(
                    db, "document_downloaded", f"Downloaded {meta['filename']} ({meta['file_size_bytes']} bytes)",
                    claim_db_id=claim.id, claim_id_str=claim.claim_id, payload={"url": url, "sha256": meta["sha256_hash"][:16]},
                )
            except Exception as exc:
                msg = f"Failed to download {url}: {exc}"
                logger.error(msg)
                download_errors.append(msg)
                log_audit_event(
                    db, "document_download_failed", msg,
                    claim_db_id=claim.id, claim_id_str=claim.claim_id, payload={"url": url, "error": str(exc)},
                )
        db.commit()

    latencies["download_ms"] = int((time.perf_counter() - t0) * 1000)

    docs = db.query(Document).filter(Document.claim_db_id == claim.id).order_by(Document.id).all()
    if not docs:
        err = "; ".join(download_errors) or "No valid documents available to process"
        claim.status = "failed"
        claim.progress_stage = "failed"
        claim.error_message = err
        db.commit()
        raise RuntimeError(err)

    # 2. Render pages, OCR, and classify each page
    _set_progress(db, claim, 30, "ocr_and_classification")
    t0 = time.perf_counter()
    pages_dir = claim_storage_dir(claim.claim_id) / "pages"
    all_page_dicts: List[Dict[str, Any]] = []

    for doc in docs:
        # Clear previously parsed pages if retrying
        existing_pages = db.query(DocumentPage).filter(DocumentPage.document_id == doc.id).order_by(DocumentPage.page_number).all()
        if existing_pages:
            doc.page_count = len(existing_pages)
            for ep in existing_pages:
                all_page_dicts.append({
                    "document_id": doc.id,
                    "page_number": ep.page_number,
                    "category": ep.category,
                    "ocr_text": ep.ocr_text,
                    "ocr_blocks_json": ep.ocr_blocks_json,
                    "page_hash": ep.page_hash,
                })
            continue

        local_doc_path = ensure_local_file(doc.storage_path, doc.file_data, claim.claim_id, doc.filename)
        rendered = render_document_pages(local_doc_path, doc.content_type, pages_dir, f"doc{doc.id}")
        doc.page_count = len(rendered)
        cats = []
        for rp in rendered:
            ocr_text, blocks, engine_name = run_ocr_on_image(rp["image_path"])
            cat, conf = classify_page(ocr_text)
            cats.append(cat)
            page_row = DocumentPage(
                document_id=doc.id,
                page_number=rp["page_number"],
                category=cat,
                classification_confidence=conf,
                image_path=rp["image_path"],
                image_width=rp["width"],
                image_height=rp["height"],
                ocr_engine=engine_name,
                ocr_text=ocr_text,
                ocr_blocks_json=blocks,
                page_hash=rp["page_hash"],
                image_data=rp.get("image_bytes"),
            )
            db.add(page_row)
            all_page_dicts.append({
                "document_id": doc.id,
                "page_number": rp["page_number"],
                "category": cat,
                "ocr_text": ocr_text,
                "ocr_blocks_json": blocks,
                "page_hash": rp["page_hash"],
            })

        # Assign primary category to document
        if "bill" in cats:
            doc.primary_category = "bill"
        elif "discharge" in cats:
            doc.primary_category = "discharge"
        elif "ID" in cats:
            doc.primary_category = "ID"
        elif "prescription" in cats:
            doc.primary_category = "prescription"
        else:
            doc.primary_category = cats[0] if cats else "other"
        db.commit()

    latencies["ocr_classify_ms"] = int((time.perf_counter() - t0) * 1000)

    # 3. Extract structured fields with source provenance
    _set_progress(db, claim, 60, "extracting_fields")
    t0 = time.perf_counter()
    extracted = extract_claim_data(all_page_dicts)
    canon = extracted["canonical"]

    # Clear previous automated extracted fields (preserve officer-edited fields if any)
    db.query(ExtractedField).filter(
        ExtractedField.claim_db_id == claim.id,
        ExtractedField.edited_by_officer == False,  # noqa: E712
    ).delete()

    for ef in extracted["extracted_fields"]:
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
                edited_by_officer=False,
            )
        )

    # Update claim canonical summary fields (do not overwrite policy_number if already given)
    claim.patient_name = canon.get("patient_name")
    claim.patient_age = canon.get("patient_age")
    claim.patient_sex = canon.get("patient_sex")
    if not claim.policy_number and canon.get("policy_number"):
        claim.policy_number = canon.get("policy_number")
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
    claim.line_items_json = extracted["line_items"]
    claim.is_accident = bool(extracted["is_accident"])
    claim.is_daycare_phrase = bool(extracted["is_daycare_phrase"])
    claim.number_of_eyes = int(extracted["number_of_eyes"] or 1)
    if canon.get("policy_plan") and not claim.policy_plan:
        claim.policy_plan = canon.get("policy_plan")
    if canon.get("id_sum_insured") and not claim.policy_sum_insured:
        claim.policy_sum_insured = canon.get("id_sum_insured")
    if canon.get("id_dob") and not claim.policy_dob:
        claim.policy_dob = canon.get("id_dob")

    db.commit()
    latencies["extract_ms"] = int((time.perf_counter() - t0) * 1000)

    log_audit_event(
        db,
        event_type="extraction_completed",
        summary=f"Extracted {len(extracted['extracted_fields'])} field(s) across {len(all_page_dicts)} page(s)",
        claim_db_id=claim.id,
        claim_id_str=claim.claim_id,
        payload={
            "patient_name": claim.patient_name,
            "admission_date": claim.admission_date.isoformat() if claim.admission_date else None,
            "discharge_date": claim.discharge_date.isoformat() if claim.discharge_date else None,
            "diagnosis": claim.diagnosis,
            "total_billed": float(claim.total_billed) if claim.total_billed is not None else None,
            "is_daycare_phrase": claim.is_daycare_phrase,
            "is_accident": claim.is_accident,
            "line_item_count": len(extracted["line_items"]),
        },
    )

    # 4. Lookup authoritative policy details from legacy SOAP core
    _set_progress(db, claim, 78, "fetching_policy_from_soap")
    t0 = time.perf_counter()
    soap_policy = soap_policy_override
    if soap_policy is None and claim.policy_number and settings.SOAP_ENABLED and not settings.SOAP_USE_MOCK:
        try:
            soap_policy = soap_client.get_policy(claim.policy_number, db=db, claim_db_id=claim.id)
        except SoapError as exc:
            logger.warning("SOAP GetPolicy failed for %s (%s): %s", claim.claim_id, claim.policy_number, exc)
            log_audit_event(
                db, "soap_policy_warning", f"Could not fetch policy {claim.policy_number} from SOAP: {exc}",
                claim_db_id=claim.id, claim_id_str=claim.claim_id, payload={"fault_code": exc.fault_code},
            )

    if soap_policy:
        claim.soap_policy_raw = soap_policy
        claim.policy_plan = soap_policy.get("Plan") or claim.policy_plan
        claim.policy_member_name = soap_policy.get("MemberName") or claim.policy_member_name
        claim.policy_age = soap_policy.get("Age") if soap_policy.get("Age") is not None else claim.policy_age
        claim.policy_gender = soap_policy.get("Gender") or claim.policy_gender
        if soap_policy.get("DateOfBirth"):
            claim.policy_dob = parse_date_str(str(soap_policy["DateOfBirth"])) or claim.policy_dob
        if soap_policy.get("SumInsured") is not None:
            claim.policy_sum_insured = Decimal(str(soap_policy["SumInsured"]))
        if soap_policy.get("FirstPolicyStartDate"):
            claim.first_policy_start_date = parse_date_str(str(soap_policy["FirstPolicyStartDate"]))

    db.commit()
    latencies["soap_policy_ms"] = int((time.perf_counter() - t0) * 1000)

    # 5. Fraud detection
    _set_progress(db, claim, 88, "fraud_detection")
    t0 = time.perf_counter()
    doc_hashes = [d.sha256_hash for d in docs if d.primary_category == "bill" and d.sha256_hash]
    page_hashes = [p["page_hash"] for p in all_page_dicts if p.get("category") == "bill" and p.get("page_hash")]
    flags = detect_fraud_signals(
        db=db,
        claim=claim,
        bill_records=extracted["bill_records"],
        doc_observations=extracted["doc_observations"],
        doc_hashes=doc_hashes,
        page_hashes=page_hashes,
        printed_total=claim.printed_total,
        line_items=extracted["line_items"],
        policy_member_name=claim.policy_member_name,
        policy_age=claim.policy_age,
    )
    latencies["fraud_ms"] = int((time.perf_counter() - t0) * 1000)

    # 6. Deterministic adjudication
    _set_progress(db, claim, 95, "adjudicating")
    t0 = time.perf_counter()
    db.query(FraudFlag).filter(FraudFlag.claim_db_id == claim.id).delete()
    db.query(Deduction).filter(Deduction.claim_db_id == claim.id).delete()

    flag_codes = []
    for f in flags:
        flag_codes.append(f["flag_type"])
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
        log_audit_event(
            db, "fraud_flag_raised", f"Fraud signal '{f['flag_type']}': {f['summary']}",
            claim_db_id=claim.id, claim_id_str=claim.claim_id, payload={"flag_type": f["flag_type"], "severity": f.get("severity")},
        )

    adj_input = AdjudicationInput(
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
        line_items=extracted["line_items"],
        total_billed=Decimal(str(claim.total_billed)) if claim.total_billed is not None else None,
        room_type=claim.room_type,
        room_rate_per_day=Decimal(str(claim.room_rate_per_day)) if claim.room_rate_per_day is not None else None,
        stay_days=claim.stay_days,
        is_accident=bool(claim.is_accident),
        is_daycare_phrase=bool(claim.is_daycare_phrase),
        network=claim.network,
        number_of_eyes=int(claim.number_of_eyes or 1),
        fraud_flags=flags,
        cutoff_date=settings.POLICY_CHANGE_CUTOFF_DATE,
    )

    result = adjudicate_claim(adj_input)
    for dstep in result.deductions:
        db.add(
            Deduction(
                claim_db_id=claim.id,
                step_order=dstep.step_order,
                rule_id=dstep.rule_id,
                clause_ref=dstep.clause_ref,
                category=dstep.category,
                line_item_name=dstep.line_item_name,
                original_amount=dstep.original_amount,
                deduction_amount=dstep.deduction_amount,
                remaining_amount=dstep.remaining_amount,
                reason=dstep.reason,
                policy_document=dstep.policy_document,
                policy_page=dstep.policy_page,
            )
        )
    latencies["adjudicate_ms"] = int((time.perf_counter() - t0) * 1000)

    total_ms = int((time.perf_counter() - t_total_start) * 1000)
    claim.claim_type = result.claim_type
    claim.policy_version = result.policy_version
    claim.auto_decision = result.decision
    claim.auto_payable_amount = result.payable_amount
    claim.decision = result.decision
    claim.payable_amount = result.payable_amount
    claim.decision_reason = result.decision_reason
    claim.policy_clauses = result.policy_clauses
    claim.rule_snapshot = {
        **result.rule_snapshot,
        "calculation_summary": result.calculation_summary,
    }
    claim.fraud_flags_list = sorted(set(flag_codes))
    claim.status = "ready"
    claim.progress_pct = 100
    claim.progress_stage = "ready"
    claim.processing_completed_at = _utcnow()
    claim.processing_duration_ms = total_ms
    claim.stage_latencies_ms = latencies

    log_audit_event(
        db,
        event_type="adjudication_completed",
        summary=f"Automated decision: {result.decision.upper()} INR {float(result.payable_amount):,.0f} ({result.claim_type}, policy {result.policy_version})",
        claim_db_id=claim.id,
        claim_id_str=claim.claim_id,
        payload={
            "decision": result.decision,
            "payable_amount": float(result.payable_amount),
            "claim_type": result.claim_type,
            "policy_version": result.policy_version,
            "clauses": result.policy_clauses,
            "fraud_flags": claim.fraud_flags_list,
            "stage_latencies_ms": latencies,
            "partial_download_errors": download_errors or None,
        },
    )

    db.commit()
    db.refresh(claim)
    return claim
