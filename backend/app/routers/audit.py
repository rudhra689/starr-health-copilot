"""Append-only audit trail API."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditEvent

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def list_audit_events(
    claim_id: Optional[str] = Query(default=None),
    event_type: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    q = db.query(AuditEvent)
    if claim_id:
        q = q.filter(AuditEvent.claim_id_str == claim_id)
    if event_type:
        q = q.filter(AuditEvent.event_type == event_type)
    rows = q.order_by(desc(AuditEvent.created_at)).limit(limit).all()
    return {
        "items": [
            {
                "id": r.id,
                "claim_id": r.claim_id_str,
                "event_type": r.event_type,
                "actor": r.actor,
                "summary": r.summary,
                "payload": r.payload_json,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
        "total": len(rows),
    }
