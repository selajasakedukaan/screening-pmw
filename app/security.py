"""Lapisan keamanan aplikasi selaras OWASP Top 10:
- Header keamanan HTTP & Content-Security-Policy (A03, A05)
- Proteksi CSRF Origin/Referer untuk sesi berbasis cookie (A01)
- Rate limiter sliding-window untuk anti brute-force & penyalahgunaan (A04, A07)
- Validasi path berkas anti path-traversal (A01)
- Audit log kejadian keamanan (A09)
"""
from __future__ import annotations

import contextvars
import logging
import queue
import threading
import time
from collections import deque
from pathlib import Path
from urllib.parse import urlparse

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from . import config, db

logger = logging.getLogger("pmw.security")

# Mutable list inside ContextVar so sync FastAPI threadpool endpoints share the flag with middleware
_req_audit_flag: contextvars.ContextVar[list[bool] | None] = contextvars.ContextVar("pmw_req_audit_flag", default=None)

# Async batched audit log writer (non-blocking O(1) on request path)
_audit_queue: queue.Queue[tuple | None] = queue.Queue(maxsize=2000)
_audit_flush_event = threading.Event()
_audit_flushed_event = threading.Event()
_audit_worker_lock = threading.Lock()
_audit_worker_started = False
_AUDIT_BATCH_SIZE = 50
_AUDIT_FLUSH_INTERVAL = 0.5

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
    elif request.url.path.startswith("/assets/"):
        response.headers["Cache-Control"] = "public, max-age=604800"
    elif request.query_params.get("v") and request.url.path.endswith((".js", ".css")):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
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
def reset_request_audit_flag() -> contextvars.Token:
    return _req_audit_flag.set([False])


def was_request_audited() -> bool:
    flag = _req_audit_flag.get()
    return bool(flag and flag[0])


def _write_audit_batch(batch: list[tuple]) -> None:
    if not batch:
        return
    sql = "INSERT INTO audit_logs(created_at, event, actor_id, actor_username, ip, detail) VALUES(?,?,?,?,?,?)"
    try:
        with db.conn() as c:
            stmt = db._to_pg(sql) if config.use_postgres() else sql
            if config.use_postgres():
                with c.cursor() as cur:
                    cur.executemany(stmt, batch)
            else:
                c.executemany(stmt, batch)
    except Exception:
        logger.warning("Gagal menulis batch audit_log (%d baris)", len(batch))


def _audit_worker() -> None:
    batch: list[tuple] = []
    while True:
        try:
            item = _audit_queue.get(timeout=_AUDIT_FLUSH_INTERVAL)
            if item is None:
                _write_audit_batch(batch)
                batch.clear()
                _audit_flushed_event.set()
                continue
            batch.append(item)
            # Kuras item lain yang sudah siap dalam antrean agar 1 transaksi DB
            while len(batch) < _AUDIT_BATCH_SIZE:
                try:
                    nxt = _audit_queue.get_nowait()
                    if nxt is None:
                        _write_audit_batch(batch)
                        batch.clear()
                        _audit_flushed_event.set()
                        break
                    batch.append(nxt)
                except queue.Empty:
                    break
            if len(batch) >= _AUDIT_BATCH_SIZE or _audit_flush_event.is_set():
                _write_audit_batch(batch)
                batch.clear()
                _audit_flush_event.clear()
        except queue.Empty:
            if batch:
                _write_audit_batch(batch)
                batch.clear()
            if _audit_flush_event.is_set():
                _audit_flush_event.clear()
                _audit_flushed_event.set()


def _ensure_audit_worker() -> None:
    global _audit_worker_started
    if _audit_worker_started:
        return
    with _audit_worker_lock:
        if _audit_worker_started:
            return
        t = threading.Thread(target=_audit_worker, name="pmw-audit-writer", daemon=True)
        t.start()
        _audit_worker_started = True


def flush_audit_queue(timeout: float = 2.0) -> None:
    """Tunggu hingga antrean log yang tertunda (termasuk batch aktif) selesai ditulis ke DB."""
    if not _audit_worker_started:
        return
    _audit_flushed_event.clear()
    _audit_flush_event.set()
    try:
        _audit_queue.put_nowait(None)
    except queue.Full:
        return
    _audit_flushed_event.wait(timeout=timeout)


def audit(
    event: str,
    *,
    actor: dict | None = None,
    ip: str | None = None,
    detail: str = "",
) -> None:
    flag = _req_audit_flag.get()
    if flag is not None:
        flag[0] = True
    actor_id = actor.get("id") if actor else None
    actor_user = actor.get("username") if actor else None
    clean_detail = (detail or "").strip()[:500]
    row = (db.now(), event[:64], actor_id, actor_user, (ip or "")[:64] or None, clean_detail or None)
    _ensure_audit_worker()
    try:
        _audit_queue.put_nowait(row)
    except queue.Full:
        logger.warning("Antrean audit_log penuh, melewatkan event: %s", event)
    logger.info("[AUDIT] event=%s user=%s ip=%s %s", event, actor_user or "-", ip or "-", clean_detail)


def recent_audit_logs(limit: int = 100) -> list[dict]:
    flush_audit_queue()
    lim = max(1, min(int(limit), 500))
    return db.rows(
        "SELECT id, created_at, event, actor_id, actor_username, ip, detail "
        "FROM audit_logs ORDER BY id DESC LIMIT ?",
        (lim,),
    )


def _exec_rows(c, sql: str, params: list) -> list[dict]:
    if config.use_postgres():
        return list(c.execute(db._to_pg(sql), tuple(params)).fetchall())
    return [dict(r) for r in c.execute(sql, tuple(params)).fetchall()]


def _exec_one(c, sql: str, params: list) -> dict | None:
    res = _exec_rows(c, sql, params)
    return res[0] if res else None


def query_audit_logs(
    *,
    limit: int = 50,
    offset: int = 0,
    before_id: int | None = None,
    event: str | None = None,
    q: str | None = None,
    include_total: bool = True,
    include_events: bool = True,
) -> dict:
    flush_audit_queue()
    lim = max(1, min(int(limit), 200))
    off = max(0, int(offset))

    # Filter umum (untuk COUNT & data)
    base_where: list[str] = []
    base_params: list = []
    if event and event.strip():
        base_where.append("event = ?")
        base_params.append(event.strip()[:64])
    if q and q.strip():
        like = f"%{q.strip().lower()[:120]}%"
        base_where.append(
            "(LOWER(event) LIKE ? OR LOWER(COALESCE(actor_username, '')) LIKE ? "
            "OR LOWER(COALESCE(ip, '')) LIKE ? OR LOWER(COALESCE(detail, '')) LIKE ?)"
        )
        base_params.extend([like, like, like, like])

    # Keyset filter (untuk halaman cepat tanpa OFFSET scan)
    page_where = list(base_where)
    page_params = list(base_params)
    if before_id is not None and before_id > 0:
        page_where.append("id < ?")
        page_params.append(int(before_id))

    page_clause = (" WHERE " + " AND ".join(page_where)) if page_where else ""
    base_clause = (" WHERE " + " AND ".join(base_where)) if base_where else ""

    # Jalankan semua query yang dibutuhkan dalam SATU koneksi & SATU transaksi
    with db.conn() as c:
        if before_id is not None and before_id > 0:
            fetched = _exec_rows(
                c,
                "SELECT id, created_at, event, actor_id, actor_username, ip, detail "
                f"FROM audit_logs{page_clause} ORDER BY id DESC LIMIT ?",
                [*page_params, lim + 1],
            )
        else:
            fetched = _exec_rows(
                c,
                "SELECT id, created_at, event, actor_id, actor_username, ip, detail "
                f"FROM audit_logs{page_clause} ORDER BY id DESC LIMIT ? OFFSET ?",
                [*page_params, lim + 1, off],
            )

        has_more = len(fetched) > lim
        items = fetched[:lim]
        next_cursor = items[-1]["id"] if (has_more and items) else None

        total: int | None = None
        if include_total:
            total_row = _exec_one(c, f"SELECT COUNT(*) AS n FROM audit_logs{base_clause}", base_params)
            total = int(total_row["n"]) if total_row else 0

        events: list[str] | None = None
        if include_events:
            ev_rows = _exec_rows(c, "SELECT DISTINCT event FROM audit_logs ORDER BY event ASC", [])
            events = [r["event"] for r in ev_rows if r.get("event")]

    out: dict = {
        "items": items,
        "has_more": has_more,
        "next_cursor": next_cursor,
    }
    if total is not None:
        out["total"] = total
    if events is not None:
        out["events"] = events
    return out
