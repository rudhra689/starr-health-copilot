"""Officer authentication and RBAC using stdlib PBKDF2 + HMAC-SHA256 tokens.

Avoids external native bcrypt/passlib issues on newer Python versions while providing
strong cryptographic hashing and signed expiring bearer tokens.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User
from app.schemas import LoginRequest, LoginResponse, UserInfo
from app.services.audit import log_audit_event

router = APIRouter(prefix="/api/auth", tags=["auth"])


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 120_000)
    return f"pbkdf2_sha256${salt_hex}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        alg, salt_hex, expected_hex = stored_hash.split("$", 2)
        if alg != "pbkdf2_sha256":
            return False
        candidate = hash_password(password, salt=salt_hex)
        return hmac.compare_digest(candidate, stored_hash)
    except Exception:
        return False


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def create_access_token(user: User) -> str:
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode("utf-8"))
    exp = int(time.time()) + settings.JWT_EXPIRE_MINUTES * 60
    payload = _b64url(
        json.dumps({"sub": user.username, "role": user.role, "uid": user.id, "exp": exp}).encode("utf-8")
    )
    msg = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(settings.JWT_SECRET.encode("utf-8"), msg, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url(sig)}"


def decode_access_token(token: str) -> dict:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed token")
    header_b64, payload_b64, sig_b64 = parts
    msg = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = _b64url(hmac.new(settings.JWT_SECRET.encode("utf-8"), msg, hashlib.sha256).digest())
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise ValueError("Invalid token signature")
    payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    if int(payload.get("exp", 0)) < int(time.time()):
        raise ValueError("Token expired")
    return payload


def seed_default_users(db: Session) -> None:
    defaults = [
        ("admin", "Priya Sharma (Chief Claims Officer)", "admin", settings.AUTH_DEMO_ADMIN_PASSWORD),
        ("officer", "Rajesh Nair (Claims Officer)", "officer", settings.AUTH_DEMO_OFFICER_PASSWORD),
        ("senior", "Meera Iyer (Senior Officer)", "senior_officer", settings.AUTH_DEMO_OFFICER_PASSWORD),
    ]
    changed = False
    for username, full_name, role, pw in defaults:
        if not db.query(User).filter(User.username == username).first():
            db.add(User(username=username, full_name=full_name, role=role, password_hash=hash_password(pw)))
            changed = True
    if changed:
        db.commit()


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return None
    token = auth_header[7:].strip()
    try:
        payload = decode_access_token(token)
        return db.query(User).filter(User.username == payload.get("sub"), User.is_active == True).first()  # noqa: E712
    except Exception:
        return None


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = get_optional_user(request, db)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    return user


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == payload.username.strip()).first()
    if not user or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    token = create_access_token(user)
    log_audit_event(db, "officer_login", f"User '{user.username}' ({user.role}) signed in", actor=user.username, commit=True)
    return LoginResponse(
        access_token=token,
        user=UserInfo(id=user.id, username=user.username, full_name=user.full_name, role=user.role),
    )


@router.get("/me", response_model=UserInfo)
def me(user: User = Depends(get_current_user)):
    return UserInfo(id=user.id, username=user.username, full_name=user.full_name, role=user.role)
