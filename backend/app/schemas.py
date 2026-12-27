"""Pydantic request/response schemas (including exact mandatory Eval API contract)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Mandatory Evaluation API (exact required contract)
# ---------------------------------------------------------------------------

class EvalClaimRequest(BaseModel):
    claim_id: str = Field(..., min_length=1, max_length=64)
    policy_number: str = Field(..., min_length=1, max_length=64)
    files: List[str] = Field(..., min_length=1)
    network: bool

    @field_validator("claim_id", "policy_number")
    @classmethod
    def _strip_non_empty(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("must not be empty")
        return s


class EvalClaimSubmittedResponse(BaseModel):
    status_url: str


class EvalClaimFields(BaseModel):
    patient_name: Optional[str] = None
    admission_date: Optional[str] = None
    discharge_date: Optional[str] = None
    diagnosis: Optional[str] = None
    total_billed: Optional[float] = None


class EvalClaimResult(BaseModel):
    decision: Literal["approve", "partial", "reject", "query"]
    payable_amount: float
    claim_type: Literal["inpatient", "daycare"]
    fields: EvalClaimFields
    fraud_flags: List[str] = Field(default_factory=list)


class EvalClaimStatusResponse(BaseModel):
    status: Literal["queued", "processing", "ready", "failed"]
    result: Optional[EvalClaimResult] = None
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Auth Schemas
# ---------------------------------------------------------------------------

class LoginRequest(BaseModel):
    username: str
    password: str


class UserInfo(BaseModel):
    id: int
    username: str
    full_name: str
    role: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserInfo


# ---------------------------------------------------------------------------
# Officer Workbench Schemas
# ---------------------------------------------------------------------------

class OfficerDecisionAction(BaseModel):
    action: Literal["approve", "override_decision", "override_amount"]
    decision: Optional[Literal["approve", "partial", "reject", "query"]] = None
    payable_amount: Optional[float] = Field(default=None, ge=0)
    reason: str = Field(..., min_length=3, max_length=1000)


class FieldCorrectionRequest(BaseModel):
    field_name: str
    new_value: Optional[str] = None
    reason: str = Field(..., min_length=3, max_length=1000)
    recalculate: bool = True


class NetworkUpdateRequest(BaseModel):
    network: bool
    reason: str = Field(..., min_length=3, max_length=1000)
    recalculate: bool = True


class SoapSyncRequest(BaseModel):
    force_reconcile: bool = False


class ClaimChatRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000)


class DashboardMetrics(BaseModel):
    total_claims: int
    pending_claims: int
    processing_claims: int
    ready_for_review: int
    flagged_claims: int
    completed_claims: int
    failed_claims: int
    average_processing_time_ms: Optional[float]
    average_turnaround_seconds: Optional[float]
    total_billed_inr: float
    total_payable_inr: float
    decision_breakdown: Dict[str, int]
    claim_type_breakdown: Dict[str, int]
    fraud_flag_breakdown: Dict[str, int]
    soap_sync_breakdown: Dict[str, int]
    policy_version_breakdown: Dict[str, int]
    data_residency_region: str
