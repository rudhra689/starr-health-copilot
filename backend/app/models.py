"""Database ORM models for Starr Health Claims Copilot."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Index,
)
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    full_name = Column(String(128), nullable=False)
    role = Column(String(32), nullable=False, default="officer")  # officer, senior_officer, admin
    password_hash = Column(String(256), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class PolicyVersionRecord(Base):
    __tablename__ = "policy_versions"

    id = Column(Integer, primary_key=True)
    version_id = Column(String(64), unique=True, nullable=False, index=True)
    effective_from = Column(Date, nullable=False)
    effective_to = Column(Date, nullable=True)
    description = Column(Text, nullable=False)
    config_json = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Claim(Base):
    __tablename__ = "claims"

    id = Column(Integer, primary_key=True, index=True)
    claim_id = Column(String(64), unique=True, nullable=False, index=True)
    policy_number = Column(String(64), nullable=True, index=True)
    source = Column(String(32), nullable=False, default="workbench")  # workbench, eval, seed

    # Lifecycle status: queued, processing, ready, failed
    status = Column(String(32), nullable=False, default="queued", index=True)
    error_message = Column(Text, nullable=True)
    progress_pct = Column(Integer, nullable=False, default=0)
    progress_stage = Column(String(64), nullable=True, default="queued")

    # Network status supplied by eval API or officer
    network = Column(Boolean, nullable=True)

    # Core extracted summary fields
    patient_name = Column(String(192), nullable=True)
    patient_age = Column(Integer, nullable=True)
    patient_sex = Column(String(16), nullable=True)
    hospital_name = Column(String(192), nullable=True)
    bill_number = Column(String(128), nullable=True, index=True)
    admission_date = Column(Date, nullable=True, index=True)
    discharge_date = Column(Date, nullable=True)
    diagnosis = Column(Text, nullable=True)
    procedure = Column(Text, nullable=True)
    room_type = Column(String(64), nullable=True)
    room_rate_per_day = Column(Numeric(14, 2), nullable=True)
    stay_days = Column(Integer, nullable=True)
    total_billed = Column(Numeric(14, 2), nullable=True)
    printed_total = Column(Numeric(14, 2), nullable=True)
    is_accident = Column(Boolean, default=False, nullable=False)
    is_daycare_phrase = Column(Boolean, default=False, nullable=False)
    number_of_eyes = Column(Integer, default=1, nullable=False)

    # Policy details fetched from legacy SOAP core
    policy_plan = Column(String(128), nullable=True)
    policy_member_name = Column(String(192), nullable=True)
    policy_age = Column(Integer, nullable=True)
    policy_dob = Column(Date, nullable=True)
    policy_gender = Column(String(16), nullable=True)
    policy_sum_insured = Column(Numeric(14, 2), nullable=True)
    first_policy_start_date = Column(Date, nullable=True)
    soap_policy_raw = Column(JSON, nullable=True)

    # Adjudication outcome (automated recommendation + officer final)
    claim_type = Column(String(32), nullable=True, index=True)  # inpatient, daycare
    policy_version = Column(String(64), nullable=True, index=True)
    auto_decision = Column(String(32), nullable=True)  # approve, partial, reject, query
    auto_payable_amount = Column(Numeric(14, 2), nullable=True)
    decision = Column(String(32), nullable=True, index=True)  # active decision
    payable_amount = Column(Numeric(14, 2), nullable=True)
    decision_reason = Column(Text, nullable=True)
    policy_clauses = Column(JSON, nullable=True, default=list)
    rule_snapshot = Column(JSON, nullable=True)

    # Officer review state
    officer_reviewed = Column(Boolean, default=False, nullable=False)
    officer_overridden = Column(Boolean, default=False, nullable=False)
    reviewed_by = Column(String(64), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    override_reason = Column(Text, nullable=True)

    # SOAP sync state
    soap_sync_status = Column(String(32), nullable=False, default="pending")  # pending, synced, failed
    soap_reference_number = Column(String(128), nullable=True)
    soap_request_id = Column(String(128), nullable=True)
    soap_sync_error = Column(Text, nullable=True)
    soap_synced_at = Column(DateTime(timezone=True), nullable=True)

    # Fraud summary
    fraud_flags_list = Column(JSON, nullable=False, default=list)  # list of flag codes
    line_items_json = Column(JSON, nullable=False, default=list)

    # Timing / telemetry
    processing_started_at = Column(DateTime(timezone=True), nullable=True)
    processing_completed_at = Column(DateTime(timezone=True), nullable=True)
    processing_duration_ms = Column(Integer, nullable=True)
    stage_latencies_ms = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    # Relationships
    documents = relationship("Document", back_populates="claim", cascade="all, delete-orphan")
    extracted_fields = relationship("ExtractedField", back_populates="claim", cascade="all, delete-orphan")
    deductions = relationship("Deduction", back_populates="claim", cascade="all, delete-orphan")
    fraud_signals = relationship("FraudFlag", back_populates="claim", cascade="all, delete-orphan")
    officer_actions = relationship("OfficerAction", back_populates="claim", cascade="all, delete-orphan")
    audit_events = relationship("AuditEvent", back_populates="claim", cascade="all, delete-orphan")
    soap_logs = relationship("SoapSyncLog", back_populates="claim", cascade="all, delete-orphan")
    jobs = relationship("ProcessingJob", back_populates="claim", cascade="all, delete-orphan")


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, index=True)
    claim_db_id = Column(Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True)
    filename = Column(String(255), nullable=False)
    safe_filename = Column(String(255), nullable=False)
    storage_path = Column(String(512), nullable=False)
    content_type = Column(String(128), nullable=False)
    file_size_bytes = Column(Integer, nullable=False)
    sha256_hash = Column(String(64), nullable=False, index=True)
    source_url = Column(Text, nullable=True)
    page_count = Column(Integer, nullable=False, default=1)
    primary_category = Column(String(32), nullable=True)  # bill, discharge, prescription, ID, other
    download_error = Column(Text, nullable=True)
    file_data = Column(LargeBinary, nullable=True)  # Persistent DB blob for serverless environments
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    claim = relationship("Claim", back_populates="documents")
    pages = relationship("DocumentPage", back_populates="document", cascade="all, delete-orphan")


class DocumentPage(Base):
    __tablename__ = "document_pages"

    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    page_number = Column(Integer, nullable=False)
    category = Column(String(32), nullable=False, default="other")  # bill, discharge, prescription, ID, other
    classification_confidence = Column(Float, nullable=False, default=0.0)
    image_path = Column(String(512), nullable=True)
    image_width = Column(Integer, nullable=True)
    image_height = Column(Integer, nullable=True)
    ocr_engine = Column(String(64), nullable=True)
    ocr_text = Column(Text, nullable=True)
    ocr_blocks_json = Column(JSON, nullable=True)  # list of {text, bbox, confidence}
    page_hash = Column(String(64), nullable=True, index=True)
    image_data = Column(LargeBinary, nullable=True)  # Persistent DB PNG blob for serverless environments
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    document = relationship("Document", back_populates="pages")


class ExtractedField(Base):
    __tablename__ = "extracted_fields"

    id = Column(Integer, primary_key=True, index=True)
    claim_db_id = Column(Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True)
    field_name = Column(String(64), nullable=False, index=True)
    field_value = Column(Text, nullable=True)
    normalized_value = Column(Text, nullable=True)
    confidence = Column(Float, nullable=False, default=1.0)
    source_document_id = Column(Integer, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    source_page_number = Column(Integer, nullable=True)
    source_text = Column(Text, nullable=True)
    bbox_json = Column(JSON, nullable=True)  # [x1, y1, x2, y2] in page image pixels
    edited_by_officer = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    claim = relationship("Claim", back_populates="extracted_fields")


class Deduction(Base):
    __tablename__ = "deductions"

    id = Column(Integer, primary_key=True, index=True)
    claim_db_id = Column(Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True)
    step_order = Column(Integer, nullable=False, default=0)
    rule_id = Column(String(64), nullable=False)
    clause_ref = Column(String(64), nullable=False)
    category = Column(String(64), nullable=False)  # waiting_period, non_payable, room_rent, proportionate, sub_limit, copay
    line_item_name = Column(String(192), nullable=True)
    original_amount = Column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    deduction_amount = Column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    remaining_amount = Column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    reason = Column(Text, nullable=False)
    policy_document = Column(String(128), nullable=True)
    policy_page = Column(Integer, nullable=True, default=1)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    claim = relationship("Claim", back_populates="deductions")


class FraudFlag(Base):
    __tablename__ = "fraud_flags"

    id = Column(Integer, primary_key=True, index=True)
    claim_db_id = Column(Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True)
    flag_type = Column(String(64), nullable=False, index=True)  # duplicate_bill, impossible_dates, total_mismatch, name_age_mismatch
    severity = Column(String(16), nullable=False, default="high")  # low, medium, high
    summary = Column(Text, nullable=False)
    explanation = Column(Text, nullable=False)
    evidence_json = Column(JSON, nullable=True)
    resolved = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    claim = relationship("Claim", back_populates="fraud_signals")


class OfficerAction(Base):
    __tablename__ = "officer_actions"

    id = Column(Integer, primary_key=True, index=True)
    claim_db_id = Column(Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True)
    actor = Column(String(64), nullable=False)
    actor_role = Column(String(32), nullable=False, default="officer")
    action_type = Column(String(64), nullable=False)  # approve, override_decision, override_amount, edit_field, set_network, recalculate
    previous_value_json = Column(JSON, nullable=True)
    new_value_json = Column(JSON, nullable=True)
    reason = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    claim = relationship("Claim", back_populates="officer_actions")


class AuditEvent(Base):
    """Append-only audit trail."""

    __tablename__ = "audit_events"

    id = Column(Integer, primary_key=True, index=True)
    claim_db_id = Column(Integer, ForeignKey("claims.id", ondelete="SET NULL"), nullable=True, index=True)
    claim_id_str = Column(String(64), nullable=True, index=True)
    event_type = Column(String(64), nullable=False, index=True)
    actor = Column(String(64), nullable=False, default="system")
    summary = Column(Text, nullable=False)
    payload_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)

    claim = relationship("Claim", back_populates="audit_events")


class SoapSyncLog(Base):
    __tablename__ = "soap_sync_logs"

    id = Column(Integer, primary_key=True, index=True)
    claim_db_id = Column(Integer, ForeignKey("claims.id", ondelete="SET NULL"), nullable=True, index=True)
    operation = Column(String(64), nullable=False)  # Login, GetPolicy, SubmitClaimDecision, GetClaimStatus
    request_id = Column(String(128), nullable=True, index=True)
    status = Column(String(32), nullable=False)  # success, fault, timeout, error
    fault_code = Column(String(64), nullable=True)
    reference_number = Column(String(128), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    attempt = Column(Integer, nullable=False, default=1)
    error_message = Column(Text, nullable=True)
    response_summary_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    claim = relationship("Claim", back_populates="soap_logs")


class ProcessingJob(Base):
    """Persistent DB-backed async job queue for reliable retries and crash recovery."""

    __tablename__ = "processing_jobs"

    id = Column(Integer, primary_key=True, index=True)
    claim_db_id = Column(Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True)
    job_type = Column(String(32), nullable=False, default="process_claim")  # process_claim, sync_soap
    payload_json = Column(JSON, nullable=True)
    status = Column(String(32), nullable=False, default="queued", index=True)  # queued, running, completed, failed
    attempts = Column(Integer, nullable=False, default=0)
    max_retries = Column(Integer, nullable=False, default=3)
    run_after = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    locked_at = Column(DateTime(timezone=True), nullable=True)
    worker_id = Column(String(64), nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    claim = relationship("Claim", back_populates="jobs")


Index("ix_documents_sha256_claim", Document.sha256_hash, Document.claim_db_id)
