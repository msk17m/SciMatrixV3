"""Authentication, Argon2id password hashing, JWT/opaque tokens, RBAC, rate limiting, and audit logging."""

import hashlib
import json
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, Optional

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError
from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from backend import config
from backend.database import get_db
from backend.models import AuditLogModel, AuthTokenModel, UserModel, utcnow

_ph = PasswordHasher(time_cost=2, memory_cost=32768, parallelism=2)


# =====================================================================
# Password Hashing & Validation
# =====================================================================

def validate_password_strength(password: str) -> None:
    """Enforces OWASP-aligned password length and complexity baseline."""
    if len(password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters long.",
        )
    if len(password) > 128:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must not exceed 128 characters.",
        )
    has_letter = any(c.isalpha() for c in password)
    has_digit = any(c.isdigit() for c in password)
    if not (has_letter and has_digit):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must contain at least one letter and one number.",
        )


def hash_password(password: str) -> str:
    """Hashes a plaintext password with Argon2id."""
    return _ph.hash(password)


def verify_password(password: str, password_hash: Optional[str]) -> bool:
    """Verifies a plaintext password against an Argon2id hash in constant time."""
    if not password_hash:
        return False
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# =====================================================================
# JWT Access Tokens & Hashed Opaque Tokens
# =====================================================================

def hash_opaque_token(raw_token: str) -> str:
    """Computes SHA-256 hex digest of an opaque token for DB storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(user: UserModel) -> str:
    """Creates a short-lived signed JWT access token."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.id,
        "email": user.email,
        "role": user.role,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=config.ACCESS_TOKEN_EXPIRE_MINUTES)).timestamp()),
    }
    return jwt.encode(payload, config.JWT_SECRET_KEY, algorithm=config.JWT_ALGORITHM)


def decode_access_token(token: str) -> Dict[str, Any]:
    """Decodes and validates a signed JWT access token."""
    try:
        return jwt.decode(token, config.JWT_SECRET_KEY, algorithms=[config.JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Access token expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid access token.") from exc


def issue_opaque_token(
    db: Session,
    user_id: str,
    token_type: str,
    ttl: timedelta,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> str:
    """Generates a cryptographically random opaque token and stores only its SHA-256 hash."""
    raw = secrets.token_urlsafe(36)
    row = AuthTokenModel(
        user_id=user_id,
        token_hash=hash_opaque_token(raw),
        token_type=token_type,
        expires_at=utcnow() + ttl,
        ip_address=(ip_address or "")[:64] or None,
        user_agent=(user_agent or "")[:255] or None,
    )
    db.add(row)
    db.flush()
    return raw


def consume_opaque_token(db: Session, raw_token: str, expected_type: str) -> AuthTokenModel:
    """Validates and revokes a single-use or rotating opaque token."""
    if not raw_token or len(raw_token) < 16:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or malformed token.")

    digest = hash_opaque_token(raw_token.strip())
    tok = (
        db.query(AuthTokenModel)
        .filter(AuthTokenModel.token_hash == digest, AuthTokenModel.token_type == expected_type)
        .first()
    )
    now = utcnow()
    if not tok or tok.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Token is invalid or already used.")

    expires_at = tok.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Token has expired.")

    tok.revoked_at = now
    db.flush()
    return tok


# =====================================================================
# FastAPI Auth Dependencies & Client Helpers
# =====================================================================

def get_client_ip(request: Request) -> str:
    """Extracts client IP address safely."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    if request.client and request.client.host:
        return request.client.host[:64]
    return "unknown"


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> UserModel:
    """Authenticates request via Bearer JWT and verifies active account status."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    raw_jwt = authorization[7:].strip()
    claims = decode_access_token(raw_jwt)
    user_id = claims.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject.")

    user = db.query(UserModel).filter(UserModel.id == user_id).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account inactive or not found.")
    changed = False
    if config.is_admin_bootstrap_email(user.email) and user.role != "admin":
        user.role = "admin"
        changed = True
    if config.is_full_access_vip_email(user.email):
        if user.role != "admin":
            user.role = "admin"
            changed = True
        if (user.full_review_credits or 0) < 999:
            user.full_review_credits = 999
            changed = True
        if (user.search_credits or 0) < 999:
            user.search_credits = 999
            changed = True
        if (user.studio_credits or 0) < 999:
            user.studio_credits = 999
            changed = True
        if (user.audit_credits or 0) < 999:
            user.audit_credits = 999
            changed = True
        if (user.free_quick_runs_remaining or 0) < 999:
            user.free_quick_runs_remaining = 999
            changed = True
    if changed:
        db.add(user)
        try:
            db.commit()
        except Exception:
            db.rollback()
    return user


def require_admin(current_user: UserModel = Depends(get_current_user)) -> UserModel:
    """Restricts endpoint access strictly to administrators."""
    if current_user.role != "admin" and not config.is_admin_bootstrap_email(current_user.email):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator privileges required.")
    if current_user.role != "admin" and config.is_admin_bootstrap_email(current_user.email):
        current_user.role = "admin"
    return current_user


# =====================================================================
# Sliding-Window Rate Limiter
# =====================================================================

class SlidingWindowRateLimiter:
    """Thread-safe sliding-window rate limiter protecting auth, upload, and AI routes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self.enabled: bool = True

    def check(self, scope: str, identifier: str, limit: int, window_seconds: int) -> None:
        if not self.enabled:
            return
        now = time.monotonic()
        key = f"{scope}:{identifier}"
        cutoff = now - window_seconds
        with self._lock:
            if len(self._hits) > 5000:
                stale_cutoff = now - max(window_seconds, 3600)
                stale_keys = [
                    k for k, dq in self._hits.items()
                    if not dq or dq[-1] <= stale_cutoff
                ]
                for k in stale_keys:
                    self._hits.pop(k, None)
            q = self._hits[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(window_seconds - (now - q[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Rate limit exceeded ({limit} requests per {window_seconds}s). Retry in {retry_after}s.",
                    headers={"Retry-After": str(retry_after)},
                )
            q.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = SlidingWindowRateLimiter()


# =====================================================================
# Audit Trail Helper
# =====================================================================

def record_audit_log(
    db: Session,
    action: str,
    user_id: Optional[str] = None,
    target_type: Optional[str] = None,
    target_id: Optional[str] = None,
    ip_address: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Appends an immutable security/business event to audit_logs."""
    entry = AuditLogModel(
        user_id=user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        ip_address=ip_address,
        metadata_json=json.dumps(metadata, ensure_ascii=False) if metadata else None,
    )
    db.add(entry)

