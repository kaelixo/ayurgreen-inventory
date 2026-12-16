"""In-memory limit on failed logins, per client IP and username.

After LOGIN_MAX_FAILURES failed attempts inside LOGIN_LOCKOUT_SECONDS, further
attempts for that IP + username are refused with 429 until the window passes.
A successful login clears the counter. State is per process: with several
workers or servers, use a shared store (for example Redis) instead.
"""
import threading
import time

from fastapi import HTTPException, status

from app.core.config import settings

_lock = threading.Lock()
_failures: dict[tuple[str, str], list[float]] = {}


def _key(client_ip: str, username: str) -> tuple[str, str]:
    return (client_ip or "unknown", (username or "").strip().lower())


def _recent(key: tuple[str, str], now: float) -> list[float]:
    window_start = now - settings.LOGIN_LOCKOUT_SECONDS
    attempts = [t for t in _failures.get(key, []) if t > window_start]
    if attempts:
        _failures[key] = attempts
    else:
        _failures.pop(key, None)
    return attempts


def check_allowed(client_ip: str, username: str) -> None:
    now = time.monotonic()
    with _lock:
        attempts = _recent(_key(client_ip, username), now)
        if len(attempts) >= settings.LOGIN_MAX_FAILURES:
            retry_after = int(attempts[0] + settings.LOGIN_LOCKOUT_SECONDS - now) + 1
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please wait and try again.",
                headers={"Retry-After": str(max(retry_after, 1))},
            )


def record_failure(client_ip: str, username: str) -> None:
    with _lock:
        key = _key(client_ip, username)
        _recent(key, time.monotonic())
        _failures.setdefault(key, []).append(time.monotonic())


def record_success(client_ip: str, username: str) -> None:
    with _lock:
        _failures.pop(_key(client_ip, username), None)


def reset() -> None:
    with _lock:
        _failures.clear()
