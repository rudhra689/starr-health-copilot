"""Environment-driven application configuration."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import List

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / "backend" / ".env")


def _bool(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    val = os.getenv(name)
    try:
        return int(val) if val is not None and val.strip() != "" else default
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    val = os.getenv(name)
    try:
        return float(val) if val is not None and val.strip() != "" else default
    except ValueError:
        return default


def _normalize_database_url(url: str) -> str:
    u = url.strip()
    if u.startswith("postgres://"):
        return "postgresql+psycopg://" + u[len("postgres://"):]
    if u.startswith("postgresql://"):
        return "postgresql+psycopg://" + u[len("postgresql://"):]
    return u


class Settings:
    IS_VERCEL: bool = _bool("VERCEL", False)
    APP_ENV: str = os.getenv("APP_ENV", "production" if _bool("VERCEL", False) else "development")
    APP_HOST: str = os.getenv("APP_HOST", "0.0.0.0")
    APP_PORT: int = _int("APP_PORT", 8000)
    PUBLIC_BASE_URL: str = os.getenv(
        "PUBLIC_BASE_URL",
        f"https://{os.getenv('VERCEL_URL')}" if os.getenv("VERCEL_URL") else "http://localhost:8000",
    ).rstrip("/")

    CORS_ORIGINS: List[str] = [
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS",
            "*",
        ).split(",")
        if origin.strip()
    ]

    # Mandatory Evaluation API hook
    EVAL_ENABLED: bool = _bool("EVAL_ENABLED", True)
    EVAL_API_KEY: str = os.getenv("EVAL_API_KEY", "").strip()

    # Database (auto-normalize postgres:// or postgresql:// -> postgresql+psycopg://)
    DATABASE_URL: str = _normalize_database_url(
        os.getenv(
            "DATABASE_URL",
            f"sqlite:///{('/tmp/starr_copilot.db' if _bool('VERCEL', False) else (BASE_DIR / 'starr_copilot.db').as_posix())}",
        )
    )

    # Storage (uses /tmp/starr_storage on Vercel; persistent bytes are also stored in PostgreSQL)
    STORAGE_DIR: Path = Path(
        "/tmp/starr_storage"
        if _bool("VERCEL", False) and not os.getenv("STORAGE_DIR", "").startswith("/tmp")
        else os.getenv("STORAGE_DIR", "/tmp/starr_storage" if _bool("VERCEL", False) else str(BASE_DIR / "storage"))
    ).resolve()
    MAX_UPLOAD_MB: int = _int("MAX_UPLOAD_MB", 25)
    ALLOWED_UPLOAD_EXTENSIONS: List[str] = [
        ext.strip().lower()
        for ext in os.getenv("ALLOWED_UPLOAD_EXTENSIONS", ".pdf,.png,.jpg,.jpeg").split(",")
        if ext.strip()
    ]
    DOWNLOAD_TIMEOUT_SECONDS: int = _int("DOWNLOAD_TIMEOUT_SECONDS", 30)
    MAX_DOWNLOAD_MB: int = _int("MAX_DOWNLOAD_MB", 25)

    # Queue / worker ("db" for daemon worker, "serverless" for Vercel, "celery" for Redis+Celery)
    QUEUE_BACKEND: str = os.getenv(
        "QUEUE_BACKEND",
        "serverless" if _bool("VERCEL", False) else "db",
    ).strip().lower()
    WORKER_CONCURRENCY: int = _int("WORKER_CONCURRENCY", 4)
    JOB_MAX_RETRIES: int = _int("JOB_MAX_RETRIES", 3)
    JOB_RETRY_BACKOFF_SECONDS: int = _int("JOB_RETRY_BACKOFF_SECONDS", 2)
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    # Legacy SOAP service (no hardcoded secret credentials in source!)
    SOAP_ENABLED: bool = _bool("SOAP_ENABLED", True)
    SOAP_ENDPOINT: str = os.getenv("SOAP_ENDPOINT", "https://d1zpa9eaxy19y4.cloudfront.net/core")
    SOAP_NAMESPACE: str = os.getenv("SOAP_NAMESPACE", "http://starrhealth.example/core/v1")
    SOAP_USERNAME: str = os.getenv("SOAP_USERNAME", "")
    SOAP_PASSWORD: str = os.getenv("SOAP_PASSWORD", "")
    SOAP_TIMEOUT_SECONDS: int = _int("SOAP_TIMEOUT_SECONDS", 20)
    SOAP_MAX_RETRIES: int = _int("SOAP_MAX_RETRIES", 3)
    SOAP_SESSION_MAX_CALLS: int = _int("SOAP_SESSION_MAX_CALLS", 22)
    SOAP_SESSION_TTL_SECONDS: int = _int("SOAP_SESSION_TTL_SECONDS", 270)
    SOAP_USE_MOCK: bool = _bool("SOAP_USE_MOCK", False)

    # OCR / AI (India data residency enforced)
    OCR_PROVIDER: str = os.getenv("OCR_PROVIDER", "auto").strip().lower()
    OCR_API_KEY: str = os.getenv("OCR_API_KEY", "").strip()
    OCR_API_URL: str = os.getenv("OCR_API_URL", "https://api.ocr.space/parse/image").strip()
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "none").strip().lower()
    LLM_MODEL: str = os.getenv("LLM_MODEL", "").strip()
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "").strip()
    LLM_REGION: str = os.getenv("LLM_REGION", "ap-south-1").strip()
    ALLOW_NON_INDIA_LLM: bool = _bool("ALLOW_NON_INDIA_LLM", False)

    # Auth
    JWT_SECRET: str = os.getenv("JWT_SECRET", "dev-insecure-change-me-in-production-32bytes")
    JWT_EXPIRE_MINUTES: int = _int("JWT_EXPIRE_MINUTES", 480)
    AUTH_DEMO_ADMIN_PASSWORD: str = os.getenv("AUTH_DEMO_ADMIN_PASSWORD", "StarrAdmin@2026")
    AUTH_DEMO_OFFICER_PASSWORD: str = os.getenv("AUTH_DEMO_OFFICER_PASSWORD", "StarrOfficer@2026")

    # Policy versioning cutoff (M7)
    POLICY_CHANGE_CUTOFF_DATE: date = date.fromisoformat(
        os.getenv("POLICY_CHANGE_CUTOFF_DATE", "2027-01-01")
    )
    # Matches Starr gold-set convention where minor non-payables (<=5%) alone stay "approve"
    APPROVE_MINOR_DEDUCTION_TOLERANCE_PCT: float = _float(
        "APPROVE_MINOR_DEDUCTION_TOLERANCE_PCT", 5.0
    )

    # Data residency
    DATA_RESIDENCY_REGION: str = os.getenv("DATA_RESIDENCY_REGION", "ap-south-1")

    def ensure_dirs(self) -> None:
        try:
            self.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        except OSError:
            self.STORAGE_DIR = Path("/tmp/starr_storage").resolve()
            self.STORAGE_DIR.mkdir(parents=True, exist_ok=True)


settings = Settings()
settings.ensure_dirs()
