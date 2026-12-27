"""Persistent DB-backed asynchronous job queue with retries, backoff, and crash recovery.

Works out-of-the-box with PostgreSQL or SQLite with zero extra dependencies,
and cleanly complements the optional Celery + Redis worker in Docker Compose.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import Claim, ProcessingJob
from app.services.audit import log_audit_event
from app.services.pipeline import process_claim_pipeline
from app.services.soap_client import SoapError, soap_client

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def enqueue_job(
    db: Session,
    claim_db_id: int,
    job_type: str = "process_claim",
    payload: Optional[Dict[str, Any]] = None,
    max_retries: Optional[int] = None,
) -> ProcessingJob:
    job = ProcessingJob(
        claim_db_id=claim_db_id,
        job_type=job_type,
        payload_json=payload or {},
        status="queued",
        attempts=0,
        max_retries=max_retries if max_retries is not None else settings.JOB_MAX_RETRIES,
        run_after=_utcnow(),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def _execute_job(job_id: int, worker_id: str) -> None:
    db = SessionLocal()
    try:
        job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
        if not job:
            return
        claim = db.query(Claim).filter(Claim.id == job.claim_db_id).first()
        if not claim:
            job.status = "failed"
            job.last_error = "Claim missing"
            db.commit()
            return

        if job.job_type == "process_claim":
            remote_urls: Optional[List[str]] = (job.payload_json or {}).get("files")
            process_claim_pipeline(db, claim.id, remote_urls=remote_urls)
            job.status = "completed"
            job.last_error = None
            db.commit()

        elif job.job_type == "sync_soap":
            req_id = claim.soap_request_id or f"STARR-{claim.claim_id}-{uuid.uuid4().hex[:8]}"
            claim.soap_request_id = req_id
            db.commit()
            res = soap_client.submit_claim_decision(
                claim_id=claim.claim_id,
                decision=claim.decision or "query",
                payable_amount=float(claim.payable_amount or 0),
                remarks=claim.override_reason or claim.decision_reason or "Processed by Starr Health Copilot",
                request_id=req_id,
                db=db,
                claim_db_id=claim.id,
            )
            claim.soap_sync_status = "synced"
            claim.soap_reference_number = res["ReferenceNumber"]
            claim.soap_sync_error = None
            claim.soap_synced_at = _utcnow()
            job.status = "completed"
            log_audit_event(
                db, "soap_sync_succeeded",
                f"Synchronized {claim.claim_id} to legacy SOAP core (Ref: {res['ReferenceNumber']})",
                claim_db_id=claim.id, claim_id_str=claim.claim_id, payload=res,
            )
            db.commit()
        else:
            raise ValueError(f"Unknown job_type: {job.job_type}")

    except Exception as exc:
        logger.exception("Job %s failed on attempt", job_id)
        db.rollback()
        job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
        if job:
            claim = db.query(Claim).filter(Claim.id == job.claim_db_id).first()
            err_msg = str(exc)[:1000]
            job.last_error = err_msg
            if job.attempts < job.max_retries:
                backoff_s = settings.JOB_RETRY_BACKOFF_SECONDS * (2 ** max(0, job.attempts - 1))
                job.status = "queued"
                job.run_after = _utcnow() + timedelta(seconds=backoff_s)
                if claim and job.job_type == "process_claim":
                    claim.status = "queued"
                    claim.progress_stage = f"retrying_in_{backoff_s}s"
                    claim.error_message = f"Attempt {job.attempts} failed: {err_msg}"
                if claim and job.job_type == "sync_soap":
                    claim.soap_sync_error = f"Attempt {job.attempts} failed (retrying): {err_msg}"
                if claim:
                    log_audit_event(
                        db, "job_retry_scheduled",
                        f"Job {job.job_type} retry {job.attempts}/{job.max_retries} in {backoff_s}s: {err_msg}",
                        claim_db_id=claim.id, claim_id_str=claim.claim_id,
                    )
            else:
                job.status = "failed"
                if claim and job.job_type == "process_claim":
                    claim.status = "failed"
                    claim.progress_stage = "failed"
                    claim.error_message = err_msg
                elif claim and job.job_type == "sync_soap":
                    claim.soap_sync_status = "failed"
                    claim.soap_sync_error = err_msg
                if claim:
                    log_audit_event(
                        db, "job_failed_permanently",
                        f"Job {job.job_type} permanently failed after {job.attempts} attempts: {err_msg}",
                        claim_db_id=claim.id, claim_id_str=claim.claim_id,
                    )
            db.commit()
    finally:
        db.close()


class BackgroundJobWorker:
    """Thread-pool worker consuming persisted ProcessingJob rows."""

    def __init__(self, concurrency: int = 4):
        self.concurrency = max(1, concurrency)
        self._stop_event = threading.Event()
        self._threads: List[threading.Thread] = []
        self._claim_lock = threading.Lock()
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._stop_event.clear()
        self._recover_stale_jobs()
        for idx in range(self.concurrency):
            t = threading.Thread(
                target=self._loop,
                args=(f"worker-{idx + 1}",),
                name=f"starr-worker-{idx + 1}",
                daemon=True,
            )
            t.start()
            self._threads.append(t)
        logger.info("Started %d background claim worker thread(s)", self.concurrency)

    def stop(self) -> None:
        self._stop_event.set()
        for t in self._threads:
            t.join(timeout=3.0)
        self._threads.clear()
        self._started = False

    def _recover_stale_jobs(self) -> None:
        db = SessionLocal()
        try:
            stale = db.query(ProcessingJob).filter(ProcessingJob.status == "running").all()
            for j in stale:
                j.status = "queued"
                j.run_after = _utcnow()
            if stale:
                db.commit()
                logger.info("Recovered %d stale running job(s) to queued", len(stale))
        finally:
            db.close()

    def _claim_next_job(self, worker_id: str) -> Optional[int]:
        with self._claim_lock:
            db = SessionLocal()
            try:
                now = _utcnow()
                job = (
                    db.query(ProcessingJob)
                    .filter(
                        ProcessingJob.status == "queued",
                        ProcessingJob.run_after <= now,
                    )
                    .order_by(ProcessingJob.run_after.asc(), ProcessingJob.id.asc())
                    .first()
                )
                if not job:
                    return None
                job.status = "running"
                job.attempts += 1
                job.locked_at = now
                job.worker_id = worker_id
                db.commit()
                return job.id
            finally:
                db.close()

    def _loop(self, worker_id: str) -> None:
        while not self._stop_event.is_set():
            job_id = self._claim_next_job(worker_id)
            if job_id is None:
                self._stop_event.wait(0.4)
                continue
            _execute_job(job_id, worker_id)


def run_pending_jobs_for_claim(
    db: Session,
    claim_db_id: int,
    job_types: Optional[List[str]] = None,
) -> int:
    """Serverless-safe synchronous drain of queued jobs for a single claim (no daemon threads).

    Used on Vercel when polling status or fetching claim detail. Respects job retries/backoff.
    """
    executed = 0
    while True:
        q = db.query(ProcessingJob).filter(
            ProcessingJob.claim_db_id == claim_db_id,
            ProcessingJob.status == "queued",
        )
        if job_types:
            q = q.filter(ProcessingJob.job_type.in_(job_types))
        job = q.order_by(ProcessingJob.id.asc()).first()
        if not job:
            break
        job.status = "running"
        job.attempts += 1
        job.locked_at = _utcnow()
        job.worker_id = "serverless-inline"
        db.commit()
        _execute_job(job.id, "serverless-inline")
        db.expire_all()
        executed += 1
        # If the job failed and was re-queued with a future run_after, stop spinning inside one request
        refreshed = db.query(ProcessingJob).filter(ProcessingJob.id == job.id).first()
        if refreshed and refreshed.status == "queued":
            # In serverless mode, perform immediate retry attempts up to max_retries if transient,
            # or let next poll pick it up once run_after passes
            if refreshed.attempts >= refreshed.max_retries:
                break
            time.sleep(min(2.0, settings.JOB_RETRY_BACKOFF_SECONDS))
            continue
    return executed


job_worker = BackgroundJobWorker(concurrency=settings.WORKER_CONCURRENCY)
