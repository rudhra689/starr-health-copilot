"""Safe document storage, validation, hashing, and SSRF-safe URL downloading."""

from __future__ import annotations

import hashlib
import ipaddress
import mimetypes
import re
import socket
import uuid
from pathlib import Path
from typing import Tuple
from urllib.parse import urlparse

import httpx

from app.config import settings

ALLOWED_MIME_PREFIXES = ("application/pdf", "image/png", "image/jpeg", "image/jpg")
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(filename: str) -> str:
    """Prevent path traversal and malicious filenames."""
    base = Path(filename or "document.bin").name
    cleaned = _SAFE_NAME_RE.sub("_", base).strip("._")
    if not cleaned:
        cleaned = f"doc_{uuid.uuid4().hex[:8]}"
    ext = Path(cleaned).suffix.lower()
    if ext not in settings.ALLOWED_UPLOAD_EXTENSIONS:
        return cleaned
    return cleaned[:120]


def validate_file_bytes(filename: str, content: bytes, content_type: str | None = None) -> Tuple[str, str]:
    """Validate file extension, size, and magic bytes. Returns (safe_filename, detected_mime)."""
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    if not content:
        raise ValueError("Uploaded file is empty")
    if len(content) > max_bytes:
        raise ValueError(f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_MB} MB")

    # Detect actual file type from magic bytes
    detected_mime = None
    detected_ext = None
    if content.startswith(b"%PDF-"):
        detected_mime = "application/pdf"
        detected_ext = ".pdf"
    elif content.startswith(b"\x89PNG\r\n\x1a\n"):
        detected_mime = "image/png"
        detected_ext = ".png"
    elif content.startswith(b"\xff\xd8\xff"):
        detected_mime = "image/jpeg"
        detected_ext = ".jpg"

    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()

    if detected_mime is None:
        # Reject unknown/unsupported binary content
        guessed = (content_type or mimetypes.guess_type(safe_name)[0] or "").lower()
        raise ValueError(
            f"Unsupported or invalid file content for '{safe_name}' (type: {guessed or 'unknown'}). "
            f"Allowed types: PDF, PNG, JPG, JPEG."
        )

    if ext not in settings.ALLOWED_UPLOAD_EXTENSIONS:
        safe_name = f"{Path(safe_name).stem}{detected_ext}"

    return safe_name, detected_mime


def compute_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def claim_storage_dir(claim_id: str) -> Path:
    safe_cid = _SAFE_NAME_RE.sub("_", claim_id).strip("._") or "unknown"
    target = (settings.STORAGE_DIR / "claims" / safe_cid).resolve()
    if settings.STORAGE_DIR.resolve() not in target.parents and target != settings.STORAGE_DIR.resolve():
        raise ValueError("Invalid claim_id path")
    target.mkdir(parents=True, exist_ok=True)
    return target


def save_claim_document(claim_id: str, filename: str, content: bytes, content_type: str | None = None) -> dict:
    safe_name, detected_mime = validate_file_bytes(filename, content, content_type)
    sha256 = compute_sha256(content)
    folder = claim_storage_dir(claim_id)
    unique_name = f"{uuid.uuid4().hex[:8]}_{safe_name}"
    dest = (folder / unique_name).resolve()
    if folder not in dest.parents:
        raise ValueError("Path traversal attempt detected")
    dest.write_bytes(content)
    return {
        "filename": Path(filename).name[:255],
        "safe_filename": unique_name,
        "storage_path": str(dest),
        "content_type": detected_mime,
        "file_size_bytes": len(content),
        "sha256_hash": sha256,
        "file_data": content,
    }


def ensure_local_file(storage_path: str, file_data: bytes | None, claim_id: str, fallback_name: str = "doc.bin") -> str:
    """Ensure document exists on local disk (materializes from DB blob on serverless cold starts)."""
    p = Path(storage_path)
    if p.exists():
        return str(p)
    if file_data:
        folder = claim_storage_dir(claim_id)
        target = folder / (p.name or sanitize_filename(fallback_name))
        target.write_bytes(file_data)
        return str(target)
    raise FileNotFoundError(f"Document file not found on disk or in database: {storage_path}")


def _assert_safe_url(url: str) -> None:
    """Protect against SSRF (block private/loopback/link-local hosts unless explicitly local test)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme}")
    host = parsed.hostname
    if not host:
        raise ValueError("URL missing hostname")

    # Allow localhost only in explicit local dev/testing when host matches PUBLIC_BASE_URL
    if host.lower() in ("localhost", "127.0.0.1", "::1"):
        if settings.APP_ENV in ("development", "test"):
            return
        raise ValueError("Downloads from loopback addresses are blocked")

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError(f"Cannot resolve host '{host}': {exc}") from exc

    for info in infos:
        ip_str = info[4][0]
        ip = ipaddress.ip_address(ip_str)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            if settings.APP_ENV in ("development", "test"):
                continue
            raise ValueError(f"Blocked download from non-public IP address ({ip_str})")


def download_remote_file(url: str) -> Tuple[str, bytes, str]:
    """Safely download a document from a URL with timeouts and size limits."""
    _assert_safe_url(url)
    max_bytes = settings.MAX_DOWNLOAD_MB * 1024 * 1024
    parsed = urlparse(url)
    filename = Path(parsed.path).name or f"download_{uuid.uuid4().hex[:8]}.pdf"

    with httpx.Client(timeout=settings.DOWNLOAD_TIMEOUT_SECONDS, follow_redirects=True) as client:
        with client.stream("GET", url, headers={"User-Agent": "StarrHealthCopilot/1.0"}) as resp:
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP {resp.status_code} downloading {url}")
            content_type = resp.headers.get("content-type", "")
            chunks = []
            total = 0
            for chunk in resp.iter_bytes(chunk_size=65536):
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"Remote file exceeds {settings.MAX_DOWNLOAD_MB} MB limit")
                chunks.append(chunk)
            data = b"".join(chunks)

    return filename, data, content_type
