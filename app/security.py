"""Lapisan keamanan aplikasi selaras OWASP Top 10:
- Header keamanan HTTP & Content-Security-Policy (A03, A05)
- Proteksi CSRF Origin/Referer untuk sesi berbasis cookie (A01)
- Rate limiter sliding-window untuk anti brute-force & penyalahgunaan (A04, A07)
- Validasi path berkas anti path-traversal (A01)
- Audit log kejadian keamanan (A09)
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from pathlib import Path
from urllib.parse import urlparse

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from . import db

logger = logging.getLogger("pmw.security")

# Strict CSP: script-src 'self' tanpa 'unsafe-inline'
CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)

_STATE_CHANGING = {"POST", "PUT", "PATCH", "DELETE"}


# --------------------------------------------------------------------------- IP & CSRF
def client_ip(request: Request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if xff:
        return xff[:64]
    return (request.client.host if request.client else "unknown")[:64]


def check_csrf_origin(request: Request, cookie_name: str) -> JSONResponse | None:
    """Tolak request pengubah state dari origin lintas-situs saat memakai sesi cookie."""
    if request.method not in _STATE_CHANGING:
        return None
    if not request.url.path.startswith("/api/"):
        return None
    # Hanya wajib cek bila request membawa sesi cookie atau menuju endpoint auth/state-changing
    has_cookie = cookie_name in request.cookies
    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    if not origin and not referer:
        # Klien non-browser (test/curl) atau same-origin tanpa header Origin: aman bila SameSite=Lax
        return None
    host = (request.headers.get("host") or "").lower()
    if not host:
        return None
    src = origin or referer
    try:
        parsed = urlparse(src)
        src_host = (parsed.netloc or "").lower()
    except Exception:
        return JSONResponse({"detail": "Origin permintaan tidak valid."}, status_code=403)
    if src_host and src_host != host:
        if has_cookie or request.url.path.startswith("/api/auth/"):
            audit("csrf_blocked", ip=client_ip(request), detail=f"{request.method} {request.url.path} origin={src_host}")
            return JSONResponse({"detail": "Permintaan lintas-origin ditolak (CSRF)."}, status_code=403)
    return None


def apply_security_headers(request: Request, response) -> None:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    response.headers["Content-Security-Policy"] = CSP_POLICY
    if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    else:
        response.headers["Cache-Control"] = "no-cache"


# --------------------------------------------------------------------------- Rate Limiter
class RateLimiter:
    """Sliding-window in-memory rate limiter (thread-safe)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()

    def check(self, key: str, limit: int, window_sec: int, message: str = "Terlalu banyak percobaan. Coba lagi nanti.") -> None:
        now = time.monotonic()
        cutoff = now - window_sec
        with self._lock:
            q = self._buckets.setdefault(key, deque())
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(q[0] + window_sec - now))
                raise HTTPException(
                    status_code=429,
                    detail=message,
                    headers={"Retry-After": str(retry_after)},
                )
            q.append(now)


limiter = RateLimiter()


# --------------------------------------------------------------------------- Path Containment
def ensure_within_dir(path: Path, base_dir: Path) -> Path:
    """Pastikan path berada di dalam base_dir untuk mencegah path traversal."""
    resolved_base = base_dir.resolve()
    resolved_target = path.resolve()
    if not resolved_target.is_relative_to(resolved_base):
        raise HTTPException(403, "Akses berkas tidak diizinkan.")
    return resolved_target


# --------------------------------------------------------------------------- Audit Log (A09)
def audit(
    event: str,
    *,
    actor: dict | None = None,
    ip: str | None = None,
    detail: str = "",
) -> None:
    actor_id = actor.get("id") if actor else None
    actor_user = actor.get("username") if actor else None
    clean_detail = (detail or "").strip()[:500]
    try:
        db.execute(
            "INSERT INTO audit_logs(created_at, event, actor_id, actor_username, ip, detail) VALUES(?,?,?,?,?,?)",
            (db.now(), event[:64], actor_id, actor_user, (ip or "")[:64] or None, clean_detail or None),
        )
    except Exception:
        logger.warning("Gagal menulis audit_log: %s", event)
    logger.info("[AUDIT] event=%s user=%s ip=%s %s", event, actor_user or "-", ip or "-", clean_detail)


def recent_audit_logs(limit: int = 100) -> list[dict]:
    lim = max(1, min(int(limit), 500))
    return db.rows(
        "SELECT id, created_at, event, actor_id, actor_username, ip, detail "
        "FROM audit_logs ORDER BY id DESC LIMIT ?",
        (lim,),
    )
