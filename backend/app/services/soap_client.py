"""Legacy Starr Health Core v1 SOAP 1.1 adapter (M6).

Actual discovered operations (namespace http://starrhealth.example/core/v1, POST /core):
- Login(Username, Password) -> SessionToken, ExpiresInSeconds
- GetPolicy(SessionToken, PolicyNumber) -> Policy(PolicyNumber, Plan, MemberName, Age, Gender, DateOfBirth, SumInsured, FirstPolicyStartDate)
- SubmitClaimDecision(SessionToken, ClaimId, Decision [APPROVE|PARTIAL|REJECT|QUERY], PayableAmount, Remarks, RequestId) -> ReferenceNumber, Status
- GetClaimStatus(SessionToken, ClaimId) -> Status, ReferenceNumber, PayableAmount

Faults: SESSION_EXPIRED, POLICY_NOT_FOUND, INVALID_REQUEST, SYSTEM_BUSY.
Safety features:
- defusedxml parsing (prevents XXE / XML bomb attacks)
- Automatic XML escaping of all parameters
- Thread-safe session caching with proactive renewal (TTL & call-count limit)
- Automatic re-login on SESSION_EXPIRED fault
- Retry with exponential backoff on SYSTEM_BUSY and transient network faults
- Idempotent SubmitClaimDecision via deterministic/persisted RequestId
- Remote status reconciliation via GetClaimStatus after submission timeout
- Persistent audit trail in SoapSyncLog table
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, Optional
from xml.sax.saxutils import escape

import httpx
from defusedxml import ElementTree as DefusedET
from sqlalchemy.orm import Session

from app.config import settings
from app.models import SoapSyncLog

logger = logging.getLogger(__name__)


class SoapError(Exception):
    """Base error for SOAP interactions."""

    def __init__(self, message: str, fault_code: Optional[str] = None, retryable: bool = False):
        super().__init__(message)
        self.fault_code = fault_code
        self.retryable = retryable


class StarrSoapClient:
    """Thread-safe SOAP 1.1 client with session lifecycle, backoff, and idempotency."""

    def __init__(
        self,
        endpoint: Optional[str] = None,
        namespace: Optional[str] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        timeout_seconds: Optional[int] = None,
        max_retries: Optional[int] = None,
        session_max_calls: Optional[int] = None,
        session_ttl_seconds: Optional[int] = None,
    ):
        self.endpoint = endpoint or settings.SOAP_ENDPOINT
        self.namespace = namespace or settings.SOAP_NAMESPACE
        self.username = username if username is not None else settings.SOAP_USERNAME
        self.password = password if password is not None else settings.SOAP_PASSWORD
        self.timeout_seconds = timeout_seconds or settings.SOAP_TIMEOUT_SECONDS
        self.max_retries = max_retries or settings.SOAP_MAX_RETRIES
        self.session_max_calls = session_max_calls or settings.SOAP_SESSION_MAX_CALLS
        self.session_ttl_seconds = session_ttl_seconds or settings.SOAP_SESSION_TTL_SECONDS

        self._lock = threading.Lock()
        self._session_token: Optional[str] = None
        self._session_created_at: float = 0.0
        self._session_calls: int = 0
        self._policy_cache: Dict[str, Dict[str, Any]] = {}

    def _build_envelope(self, inner_xml: str) -> str:
        return (
            '<?xml version="1.0" encoding="utf-8"?>'
            f'<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" xmlns:ns="{self.namespace}">'
            f"<soap:Body>{inner_xml}</soap:Body>"
            "</soap:Envelope>"
        )

    def _find_text(self, root: Any, local_name: str) -> Optional[str]:
        for elem in root.iter():
            tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
            if tag == local_name:
                return elem.text.strip() if elem.text else None
        return None

    def _parse_fault(self, root: Any) -> Optional[tuple[str, str]]:
        fault_code = None
        fault_string = None
        for elem in root.iter():
            tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
            if tag == "faultcode" and elem.text:
                fault_code = elem.text.strip()
            elif tag == "faultstring" and elem.text:
                fault_string = elem.text.strip()
            elif tag in ("FaultCode", "code") and elem.text and not fault_code:
                fault_code = elem.text.strip()
        if fault_code or fault_string:
            return (fault_code or "SOAP_FAULT", fault_string or "Unknown SOAP fault")
        return None

    def _post_soap(self, action: str, inner_xml: str) -> tuple[Any, int]:
        envelope = self._build_envelope(inner_xml)
        headers = {
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": f'"{self.namespace}/{action}"',
        }
        t0 = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.post(self.endpoint, content=envelope.encode("utf-8"), headers=headers)
        except httpx.TimeoutException as exc:
            dur = int((time.perf_counter() - t0) * 1000)
            raise SoapError(f"SOAP timeout on {action}: {exc}", fault_code="TIMEOUT", retryable=True) from exc
        except httpx.HTTPError as exc:
            dur = int((time.perf_counter() - t0) * 1000)
            raise SoapError(f"SOAP network error on {action}: {exc}", fault_code="NETWORK_ERROR", retryable=True) from exc

        dur = int((time.perf_counter() - t0) * 1000)
        body_text = resp.text

        try:
            root = DefusedET.fromstring(body_text)
        except Exception as exc:
            raise SoapError(f"Invalid XML response on {action} (HTTP {resp.status_code}): {exc}", fault_code="INVALID_XML", retryable=False) from exc

        fault = self._parse_fault(root)
        if fault:
            fcode, fmsg = fault
            # Check semantic fault codes embedded in faultcode or faultstring
            combined = f"{fcode} {fmsg}".upper()
            if "SESSION_EXPIRED" in combined:
                raise SoapError(fmsg, fault_code="SESSION_EXPIRED", retryable=True)
            if "SYSTEM_BUSY" in combined:
                raise SoapError(fmsg, fault_code="SYSTEM_BUSY", retryable=True)
            if "POLICY_NOT_FOUND" in combined:
                raise SoapError(fmsg, fault_code="POLICY_NOT_FOUND", retryable=False)
            if "INVALID_REQUEST" in combined:
                raise SoapError(fmsg, fault_code="INVALID_REQUEST", retryable=False)
            raise SoapError(f"{fcode}: {fmsg}", fault_code=fcode, retryable=resp.status_code >= 500)

        if resp.status_code >= 400:
            raise SoapError(
                f"HTTP {resp.status_code} from SOAP service on {action}",
                fault_code=f"HTTP_{resp.status_code}",
                retryable=resp.status_code >= 500,
            )

        return root, dur

    def _log_db(
        self,
        db: Optional[Session],
        claim_db_id: Optional[int],
        operation: str,
        status: str,
        duration_ms: Optional[int],
        attempt: int = 1,
        request_id: Optional[str] = None,
        fault_code: Optional[str] = None,
        reference_number: Optional[str] = None,
        error_message: Optional[str] = None,
        response_summary: Optional[Dict[str, Any]] = None,
    ) -> None:
        if db is None:
            return
        try:
            row = SoapSyncLog(
                claim_db_id=claim_db_id,
                operation=operation,
                request_id=request_id,
                status=status,
                fault_code=fault_code,
                reference_number=reference_number,
                duration_ms=duration_ms,
                attempt=attempt,
                error_message=error_message,
                response_summary_json=response_summary,
            )
            db.add(row)
            db.commit()
        except Exception as exc:
            logger.warning("Failed to persist SoapSyncLog: %s", exc)
            db.rollback()

    def login(self, db: Optional[Session] = None, claim_db_id: Optional[int] = None) -> str:
        if not self.username or not self.password:
            raise SoapError(
                "SOAP credentials not configured (set SOAP_USERNAME and SOAP_PASSWORD in environment).",
                fault_code="AUTH_MISSING",
                retryable=False,
            )
        inner = (
            "<ns:Login>"
            f"<ns:Username>{escape(self.username)}</ns:Username>"
            f"<ns:Password>{escape(self.password)}</ns:Password>"
            "</ns:Login>"
        )
        root, dur = self._post_soap("Login", inner)
        token = self._find_text(root, "SessionToken")
        if not token:
            self._log_db(db, claim_db_id, "Login", "error", dur, error_message="Missing SessionToken")
            raise SoapError("Login response missing SessionToken", fault_code="INVALID_RESPONSE")

        with self._lock:
            self._session_token = token
            self._session_created_at = time.monotonic()
            self._session_calls = 0

        self._log_db(db, claim_db_id, "Login", "success", dur, response_summary={"token_prefix": token[:6] + "..."})
        return token

    def _get_valid_token(self, db: Optional[Session] = None, claim_db_id: Optional[int] = None, force_refresh: bool = False) -> str:
        with self._lock:
            age = time.monotonic() - self._session_created_at if self._session_token else 1e9
            expired = (
                force_refresh
                or not self._session_token
                or age >= self.session_ttl_seconds
                or self._session_calls >= self.session_max_calls
            )
            if not expired:
                self._session_calls += 1
                return self._session_token  # type: ignore[return-value]

        token = self.login(db=db, claim_db_id=claim_db_id)
        with self._lock:
            self._session_calls += 1
        return token

    def invalidate_session(self) -> None:
        with self._lock:
            self._session_token = None
            self._session_calls = 0
            self._session_created_at = 0.0

    def get_policy(
        self,
        policy_number: str,
        db: Optional[Session] = None,
        claim_db_id: Optional[int] = None,
        use_cache: bool = True,
    ) -> Dict[str, Any]:
        pn = policy_number.strip().upper()
        if use_cache and pn in self._policy_cache:
            return self._policy_cache[pn]

        if settings.SOAP_USE_MOCK:
            raise SoapError("Mock mode active without injected policy stub", fault_code="MOCK_MISS")

        last_err: Optional[Exception] = None
        force_login = False
        for attempt in range(1, self.max_retries + 2):
            try:
                token = self._get_valid_token(db=db, claim_db_id=claim_db_id, force_refresh=force_login)
                force_login = False
                inner = (
                    "<ns:GetPolicy>"
                    f"<ns:SessionToken>{escape(token)}</ns:SessionToken>"
                    f"<ns:PolicyNumber>{escape(pn)}</ns:PolicyNumber>"
                    "</ns:GetPolicy>"
                )
                root, dur = self._post_soap("GetPolicy", inner)
                policy = {
                    "PolicyNumber": self._find_text(root, "PolicyNumber") or pn,
                    "Plan": self._find_text(root, "Plan"),
                    "MemberName": self._find_text(root, "MemberName"),
                    "Age": int(a) if (a := self._find_text(root, "Age")) and a.isdigit() else None,
                    "Gender": self._find_text(root, "Gender"),
                    "DateOfBirth": self._find_text(root, "DateOfBirth"),
                    "SumInsured": float(si) if (si := self._find_text(root, "SumInsured")) else None,
                    "FirstPolicyStartDate": self._find_text(root, "FirstPolicyStartDate"),
                }
                self._policy_cache[pn] = policy
                self._log_db(db, claim_db_id, "GetPolicy", "success", dur, attempt=attempt, response_summary={"PolicyNumber": pn, "Plan": policy["Plan"]})
                return policy
            except SoapError as exc:
                last_err = exc
                self._log_db(
                    db, claim_db_id, "GetPolicy", "fault", None, attempt=attempt,
                    fault_code=exc.fault_code, error_message=str(exc),
                )
                if exc.fault_code == "SESSION_EXPIRED":
                    self.invalidate_session()
                    force_login = True
                    continue
                if not exc.retryable or attempt > self.max_retries:
                    raise
                time.sleep(min(8.0, 1.5 * (2 ** (attempt - 1))))
        raise last_err or SoapError("GetPolicy failed unexpectedly")

    def get_claim_status(
        self,
        claim_id: str,
        db: Optional[Session] = None,
        claim_db_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        force_login = False
        last_err: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 2):
            try:
                token = self._get_valid_token(db=db, claim_db_id=claim_db_id, force_refresh=force_login)
                force_login = False
                inner = (
                    "<ns:GetClaimStatus>"
                    f"<ns:SessionToken>{escape(token)}</ns:SessionToken>"
                    f"<ns:ClaimId>{escape(claim_id)}</ns:ClaimId>"
                    "</ns:GetClaimStatus>"
                )
                root, dur = self._post_soap("GetClaimStatus", inner)
                res = {
                    "Status": self._find_text(root, "Status"),
                    "ReferenceNumber": self._find_text(root, "ReferenceNumber"),
                    "PayableAmount": float(p) if (p := self._find_text(root, "PayableAmount")) else None,
                }
                self._log_db(
                    db, claim_db_id, "GetClaimStatus", "success", dur, attempt=attempt,
                    reference_number=res.get("ReferenceNumber"), response_summary=res,
                )
                return res
            except SoapError as exc:
                last_err = exc
                self._log_db(
                    db, claim_db_id, "GetClaimStatus", "fault", None, attempt=attempt,
                    fault_code=exc.fault_code, error_message=str(exc),
                )
                if exc.fault_code == "SESSION_EXPIRED":
                    self.invalidate_session()
                    force_login = True
                    continue
                if not exc.retryable or attempt > self.max_retries:
                    raise
                time.sleep(min(8.0, 1.5 * (2 ** (attempt - 1))))
        raise last_err or SoapError("GetClaimStatus failed unexpectedly")

    def submit_claim_decision(
        self,
        claim_id: str,
        decision: str,
        payable_amount: Decimal | float,
        remarks: str,
        request_id: Optional[str] = None,
        db: Optional[Session] = None,
        claim_db_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Submit decision idempotently using RequestId; reconciles remote status on timeout."""
        req_id = request_id or f"STARR-{claim_id}-{uuid.uuid4().hex[:10]}"
        soap_decision = decision.strip().upper()
        if soap_decision not in ("APPROVE", "PARTIAL", "REJECT", "QUERY"):
            raise SoapError(f"Unsupported SOAP decision: {decision}", fault_code="INVALID_REQUEST")

        amt_str = str(int(round(float(payable_amount))))
        safe_remarks = escape((remarks or "")[:450])

        force_login = False
        last_err: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 2):
            try:
                token = self._get_valid_token(db=db, claim_db_id=claim_db_id, force_refresh=force_login)
                force_login = False
                inner = (
                    "<ns:SubmitClaimDecision>"
                    f"<ns:SessionToken>{escape(token)}</ns:SessionToken>"
                    f"<ns:ClaimId>{escape(claim_id)}</ns:ClaimId>"
                    f"<ns:Decision>{escape(soap_decision)}</ns:Decision>"
                    f"<ns:PayableAmount>{escape(amt_str)}</ns:PayableAmount>"
                    f"<ns:Remarks>{safe_remarks}</ns:Remarks>"
                    f"<ns:RequestId>{escape(req_id)}</ns:RequestId>"
                    "</ns:SubmitClaimDecision>"
                )
                root, dur = self._post_soap("SubmitClaimDecision", inner)
                ref = self._find_text(root, "ReferenceNumber")
                st = self._find_text(root, "Status")
                if not ref:
                    raise SoapError("SubmitClaimDecision response missing ReferenceNumber", fault_code="INVALID_RESPONSE")
                res = {"ReferenceNumber": ref, "Status": st or "SUBMITTED", "RequestId": req_id}
                self._log_db(
                    db, claim_db_id, "SubmitClaimDecision", "success", dur, attempt=attempt,
                    request_id=req_id, reference_number=ref, response_summary=res,
                )
                return res
            except SoapError as exc:
                last_err = exc
                self._log_db(
                    db, claim_db_id, "SubmitClaimDecision", "timeout" if exc.fault_code == "TIMEOUT" else "fault",
                    None, attempt=attempt, request_id=req_id, fault_code=exc.fault_code, error_message=str(exc),
                )
                if exc.fault_code == "SESSION_EXPIRED":
                    self.invalidate_session()
                    force_login = True
                    continue
                # On timeout after submit, reconcile remote status before retrying!
                if exc.fault_code == "TIMEOUT":
                    try:
                        remote = self.get_claim_status(claim_id, db=db, claim_db_id=claim_db_id)
                        if remote.get("ReferenceNumber"):
                            return {
                                "ReferenceNumber": remote["ReferenceNumber"],
                                "Status": remote.get("Status") or "RECONCILED",
                                "RequestId": req_id,
                                "reconciled": True,
                            }
                    except SoapError:
                        pass
                if not exc.retryable or attempt > self.max_retries:
                    raise
                time.sleep(min(8.0, 1.5 * (2 ** (attempt - 1))))
        raise last_err or SoapError("SubmitClaimDecision failed unexpectedly")


soap_client = StarrSoapClient()
