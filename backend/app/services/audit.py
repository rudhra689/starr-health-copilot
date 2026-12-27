"""Append-only audit trail helper."""

from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.models import AuditEvent

# Never persist secrets or credentials in audit logs
_REDACTED_KEYS = {"password", "secret", "api_key", "token", "session_token", "authorization", "jwt"}


def _sanitize_payload(data: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if data is None:
        return None
    cleaned: Dict[str, Any] = {}
    for k, v in data.items():
        if any(rk in k.lower() for rk in _REDACTED_KEYS):
            cleaned[k] = "***REDACTED***"
        elif isinstance(v, dict):
            cleaned[k] = _sanitize_payload(v)
        elif isinstance(v, list):
            cleaned[k] = [_sanitize_payload(i) if isinstance(i, dict) else i for i in v]
        else:
            cleaned[k] = v
    return cleaned


def log_audit_event(
    db: Session,
    event_type: str,
    summary: str,
    actor: str = "system",
    claim_db_id: Optional[int] = None,
    claim_id_str: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
    commit: bool = False,
) -> AuditEvent:
    """Append an immutable audit event."""
    evt = AuditEvent(
        claim_db_id=claim_db_id,
        claim_id_str=claim_id_str,
        event_type=event_type,
        actor=actor,
        summary=summary,
        payload_json=_sanitize_payload(payload),
    )
    db.add(evt)
    if commit:
        db.commit()
        db.refresh(evt)
    return evt
