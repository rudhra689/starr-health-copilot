"""Optional Celery + Redis worker entrypoint for horizontally scaled deployments."""

from __future__ import annotations

import os

try:
    from celery import Celery

    broker = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    celery_app = Celery("starr_copilot", broker=broker, backend=broker)
    celery_app.conf.task_acks_late = True
    celery_app.conf.worker_prefetch_multiplier = 1

    @celery_app.task(bind=True, max_retries=3, default_retry_delay=5)
    def process_claim_task(self, claim_db_id: int, remote_urls=None):
        from app.database import SessionLocal
        from app.services.pipeline import process_claim_pipeline

        db = SessionLocal()
        try:
            process_claim_pipeline(db, claim_db_id, remote_urls=remote_urls)
        except Exception as exc:
            raise self.retry(exc=exc, countdown=2 ** self.request.retries * 3)
        finally:
            db.close()
except ImportError:
    celery_app = None
