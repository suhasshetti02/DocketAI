"""
Server-side Evaluator Access authentication for Public Demo mode.

Enabled only when DOCKET_PUBLIC_DEMO=1 and DOCKET_EVALUATOR_PASSWORD is set to a
strong password in environment variables. Never exposes credentials or logs
passwords/tokens. Local development mode (DOCKET_PUBLIC_DEMO=0) stays unrestricted.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from collections import OrderedDict, deque
from contextvars import ContextVar
from threading import Lock
from time import monotonic

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.demo_policy import is_public_demo

router = APIRouter()

evaluator_authorized: ContextVar[bool] = ContextVar("evaluator_authorized", default=False)
evaluator_token_hash: ContextVar[str | None] = ContextVar("evaluator_token_hash", default=None)

_WEAK_PASSWORDS = frozenset({
    "",
    "replace_me",
    "changeme",
    "password",
    "admin",
    "12345678",
    "your_password_here",
    "none",
    "null",
})

_SESSIONS: OrderedDict[str, float] = OrderedDict()  # token -> expiry monotonic
_AUTH_ATTEMPTS: dict[str, deque[float]] = {}
_AUTH_LOCKOUTS: dict[str, float] = {}
_LOCK = Lock()

_MAX_SESSIONS = 64
_AUTH_WINDOW_SECONDS = 300.0
_AUTH_MAX_ATTEMPTS = 5
_AUTH_LOCKOUT_SECONDS = 300.0


def _clamped_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, str(default)).strip()
    if raw.isascii() and raw.isdigit() and len(raw) <= 9:
        return max(minimum, min(maximum, int(raw)))
    return default


def evaluator_ttl_seconds() -> int:
    return _clamped_int("DOCKET_EVALUATOR_TTL_MINUTES", 30, 5, 120) * 60


def evaluator_upload_mb() -> int:
    return _clamped_int("DOCKET_EVALUATOR_UPLOAD_MB", 3, 1, 5)


def evaluator_upload_bytes() -> int:
    return evaluator_upload_mb() * 1024 * 1024


def evaluator_max_pages() -> int:
    return _clamped_int("DOCKET_EVALUATOR_MAX_PAGES", 40, 1, 200)


def evaluator_max_chars() -> int:
    return _clamped_int("DOCKET_EVALUATOR_MAX_CHARS", 250_000, 1000, 1_000_000)


def evaluator_limits_payload() -> dict[str, int]:
    return {
        "maxUploadMb": evaluator_upload_mb(),
        "maxPages": evaluator_max_pages(),
        "maxChars": evaluator_max_chars(),
        "sessionTtlMinutes": evaluator_ttl_seconds() // 60,
    }


def _configured_password() -> str:
    return os.getenv("DOCKET_EVALUATOR_PASSWORD", "").strip()


def is_evaluator_configured() -> bool:
    pw = _configured_password()
    return len(pw) >= 8 and pw.lower() not in _WEAK_PASSWORDS


def is_evaluator_authorized() -> bool:
    return bool(evaluator_authorized.get())


def current_evaluator_token_hash() -> str | None:
    return evaluator_token_hash.get()


def hash_evaluator_token(token: str | None) -> str | None:
    if not token:
        return None
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def _prune_sessions(now: float) -> None:
    for tok, exp in list(_SESSIONS.items()):
        if exp <= now:
            _SESSIONS.pop(tok, None)


def clear_evaluator_sessions() -> None:
    with _LOCK:
        _SESSIONS.clear()
        _AUTH_ATTEMPTS.clear()
        _AUTH_LOCKOUTS.clear()


def verify_evaluator_token(token: str | None) -> bool:
    if not token or not is_public_demo() or not is_evaluator_configured():
        return False
    clean = token.strip()
    if len(clean) < 16 or len(clean) > 128:
        return False
    now = monotonic()
    with _LOCK:
        _prune_sessions(now)
        exp = _SESSIONS.get(clean)
        if exp is None or exp <= now:
            _SESSIONS.pop(clean, None)
            return False
        _SESSIONS.move_to_end(clean)
        return True


def _client_ip(request: Request) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",", 1)[0].strip()
    return forwarded or (request.client.host if request.client else "unknown")


def _check_auth_rate_limit(ip: str, now: float) -> None:
    lock_until = _AUTH_LOCKOUTS.get(ip)
    if lock_until is not None:
        if lock_until > now:
            raise HTTPException(
                status_code=429,
                detail="AUTH_RATE_LIMITED: Too many failed login attempts. Wait a few minutes and try again.",
            )
        _AUTH_LOCKOUTS.pop(ip, None)

    bucket = _AUTH_ATTEMPTS.get(ip)
    if bucket is not None:
        cutoff = now - _AUTH_WINDOW_SECONDS
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= _AUTH_MAX_ATTEMPTS:
            _AUTH_LOCKOUTS[ip] = now + _AUTH_LOCKOUT_SECONDS
            raise HTTPException(
                status_code=429,
                detail="AUTH_RATE_LIMITED: Too many failed login attempts. Wait a few minutes and try again.",
            )


def _record_auth_failure(ip: str, now: float) -> None:
    if len(_AUTH_ATTEMPTS) > 2048:
        _AUTH_ATTEMPTS.clear()
    if len(_AUTH_LOCKOUTS) > 2048:
        _AUTH_LOCKOUTS.clear()
    bucket = _AUTH_ATTEMPTS.setdefault(ip, deque())
    cutoff = now - _AUTH_WINDOW_SECONDS
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    bucket.append(now)
    if len(bucket) >= _AUTH_MAX_ATTEMPTS:
        _AUTH_LOCKOUTS[ip] = now + _AUTH_LOCKOUT_SECONDS


class EvaluatorLoginRequest(BaseModel, extra="forbid", strict=True):
    password: str = Field(min_length=1, max_length=256)


@router.get("/api/evaluator/status")
def evaluator_status():
    return {
        "publicDemo": is_public_demo(),
        "configured": is_evaluator_configured(),
        "authenticated": is_evaluator_authorized(),
        "limits": evaluator_limits_payload(),
    }


@router.post("/api/evaluator/login")
def evaluator_login(req: EvaluatorLoginRequest, request: Request):
    if not is_public_demo():
        raise HTTPException(
            status_code=400,
            detail="EVALUATOR_NOT_REQUIRED: Local mode is already unrestricted.",
        )
    if not is_evaluator_configured():
        raise HTTPException(
            status_code=503,
            detail="EVALUATOR_UNCONFIGURED: Evaluator access is not configured on this server.",
        )

    ip = _client_ip(request)
    now = monotonic()
    with _LOCK:
        _check_auth_rate_limit(ip, now)

    expected_digest = hashlib.sha256(_configured_password().encode("utf-8")).digest()
    actual_digest = hashlib.sha256(req.password.encode("utf-8")).digest()
    if not hmac.compare_digest(actual_digest, expected_digest):
        with _LOCK:
            _record_auth_failure(ip, now)
        raise HTTPException(
            status_code=401,
            detail="EVALUATOR_AUTH_FAILED: Invalid evaluator password.",
        )

    ttl = evaluator_ttl_seconds()
    token = secrets.token_urlsafe(32)
    with _LOCK:
        _AUTH_ATTEMPTS.pop(ip, None)
        _AUTH_LOCKOUTS.pop(ip, None)
        _prune_sessions(now)
        while len(_SESSIONS) >= _MAX_SESSIONS:
            _SESSIONS.popitem(last=False)
        _SESSIONS[token] = now + ttl

    return {
        "authenticated": True,
        "token": token,
        "expiresInSeconds": ttl,
        "limits": evaluator_limits_payload(),
    }


@router.post("/api/evaluator/logout")
def evaluator_logout(request: Request):
    token = (request.headers.get("X-Docket-Evaluator") or "").strip()
    if token:
        with _LOCK:
            _SESSIONS.pop(token, None)
    return {"authenticated": False}
