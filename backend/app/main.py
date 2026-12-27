"""FastAPI application entrypoint for Starr Health Claims Copilot."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.database import SessionLocal, init_db
from app.models import PolicyVersionRecord
from app.policies.rules import PLAN_RULES, POLICY_VERSIONS
from app.routers import audit, auth, claims, eval_api, policies
from app.services.queue import job_worker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def _seed_policy_versions() -> None:
    db = SessionLocal()
    try:
        for vid, cfg in POLICY_VERSIONS.items():
            if not db.query(PolicyVersionRecord).filter(PolicyVersionRecord.version_id == vid).first():
                db.add(
                    PolicyVersionRecord(
                        version_id=vid,
                        effective_from=date.fromisoformat(cfg.effective_from),
                        effective_to=date.fromisoformat(cfg.effective_to) if cfg.effective_to else None,
                        description=cfg.description,
                        config_json={
                            "version": cfg.to_dict(),
                            "plans": {k: v.to_dict() for k, v in PLAN_RULES.items()},
                        },
                    )
                )
        db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.startup_error = None
    try:
        settings.ensure_dirs()
        init_db()
        _seed_policy_versions()
        db = SessionLocal()
        try:
            auth.seed_default_users(db)
        finally:
            db.close()
    except Exception as exc:
        logger.exception("Database/startup initialization failed during lifespan")
        app.state.startup_error = f"{type(exc).__name__}: {exc}"

    if settings.QUEUE_BACKEND == "db":
        job_worker.start()

    logger.info(
        "Starr Health Claims Copilot started (env=%s, eval_enabled=%s, region=%s, queue=%s, startup_error=%s)",
        settings.APP_ENV,
        settings.EVAL_ENABLED,
        settings.DATA_RESIDENCY_REGION,
        settings.QUEUE_BACKEND,
        app.state.startup_error,
    )
    yield
    if settings.QUEUE_BACKEND == "db":
        job_worker.stop()


app = FastAPI(
    title="Starr Health Claims Copilot API",
    version="2.0.0",
    description="AI-assisted, deterministically adjudicated health insurance claims platform with legacy SOAP integration and Jan 2027 versioned rules.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register API routers
app.include_router(auth.router)
app.include_router(eval_api.router)
app.include_router(claims.router)
app.include_router(policies.router)
app.include_router(audit.router)


@app.get("/api/health")
def health():
    try:
        import rapidocr_onnxruntime  # noqa: F401
        ocr_mode = "rapidocr-onnxruntime"
    except ImportError:
        ocr_mode = "ocrspace-v2" if settings.OCR_API_KEY else "unconfigured"
    return {
        "status": "degraded" if getattr(app.state, "startup_error", None) else "ok",
        "startup_error": getattr(app.state, "startup_error", None),
        "service": "starr-health-claims-copilot",
        "eval_enabled": settings.EVAL_ENABLED,
        "data_residency_region": settings.DATA_RESIDENCY_REGION,
        "policy_cutoff_date": settings.POLICY_CHANGE_CUTOFF_DATE.isoformat(),
        "queue_backend": settings.QUEUE_BACKEND,
        "is_vercel": settings.IS_VERCEL,
        "ocr_provider": ocr_mode,
        "llm_provider": settings.LLM_PROVIDER,
    }


# Serve built frontend SPA when available (single-container or unified local deployment)
_FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if _FRONTEND_DIST.exists():
    assets_dir = _FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            return {"detail": "Not found"}
        target = (_FRONTEND_DIST / full_path).resolve()
        if full_path and target.exists() and target.is_file() and _FRONTEND_DIST.resolve() in target.parents:
            return FileResponse(str(target))
        return FileResponse(str(_FRONTEND_DIST / "index.html"))
