"""Autentikasi & otorisasi berbasis sesi cookie (scrypt + SHA-256 token)."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from datetime import datetime, timedelta

from fastapi import Depends, HTTPException, Request, Response

from . import config, db

COOKIE_NAME = "pmw_session"
VALID_ROLES = ("admin", "reviewer")
VALID_STATUSES = ("active", "pending", "disabled")
_USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,39}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_register_lock = threading.Lock()
_cache_lock = threading.Lock()
_session_cache: dict[str, tuple[float, dict]] = {}
_SESSION_CACHE_TTL = 15.0


def _invalidate_user_cache(user_id: int) -> None:
    with _cache_lock:
        stale = [k for k, (_, u) in _session_cache.items() if u.get("id") == user_id]
        for k in stale:
            _session_cache.pop(k, None)


# --------------------------------------------------------------------------- password hashing
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = 2**14, 8, 1
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${dk.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        alg, n_s, r_s, p_s, salt_hex, dk_hex = encoded.split("$")
        if alg != "scrypt":
            return False
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=32,
        )
        return hmac.compare_digest(dk, bytes.fromhex(dk_hex))
    except Exception:
        return False


# Hash tiruan untuk mencegah timing attack enumerasi username/email (A07)
_DUMMY_HASH = hash_password("pmw-dummy-timing-guard-value")


def _token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _public_user(row: dict) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "email": row.get("email") or "",
        "full_name": row["full_name"],
        "role": row["role"],
        "status": row["status"],
        "created_at": row["created_at"],
        "approved_at": row.get("approved_at"),
    }


# --------------------------------------------------------------------------- validation
def normalize_username(username: str) -> str:
    u = (username or "").strip().lower()
    if not _USERNAME_RE.match(u):
        raise HTTPException(
            422,
            "Username harus 3–40 karakter (huruf kecil, angka, titik, garis bawah, atau tanda hubung).",
        )
    return u


def normalize_email(email: str) -> str:
    e = (email or "").strip().lower()
    if not e or len(e) > 120 or not _EMAIL_RE.match(e):
        raise HTTPException(422, "Format email tidak valid.")
    return e


def validate_full_name(full_name: str) -> str:
    name = " ".join((full_name or "").strip().split())
    if len(name) < 2 or len(name) > 80:
        raise HTTPException(422, "Nama lengkap harus 2–80 karakter.")
    return name


def validate_password(password: str, *, disallow: tuple[str, ...] = ()) -> str:
    if not password or not password.strip() or len(password) < 8:
        raise HTTPException(422, "Kata sandi minimal 8 karakter dan tidak boleh hanya spasi.")
    if len(password) > 128:
        raise HTTPException(422, "Kata sandi maksimal 128 karakter.")
    pl = password.strip().lower()
    for d in disallow:
        if d and pl == d.strip().lower():
            raise HTTPException(422, "Kata sandi tidak boleh sama dengan username atau email.")
    return password


# --------------------------------------------------------------------------- sessions & cookies
def cleanup_expired_sessions() -> None:
    db.execute("DELETE FROM sessions WHERE expires_at <= ?", (db.now(),))


def create_session(user_id: int) -> str:
    cleanup_expired_sessions()
    raw = secrets.token_urlsafe(32)
    now_dt = datetime.now()
    exp_dt = now_dt + timedelta(days=config.SESSION_TTL_DAYS)
    db.execute(
        "INSERT INTO sessions(token_hash, user_id, created_at, expires_at) VALUES(?,?,?,?)",
        (_token_hash(raw), user_id, now_dt.isoformat(timespec="seconds"), exp_dt.isoformat(timespec="seconds")),
    )
    return raw


def delete_session(raw: str | None) -> None:
    if raw:
        th = _token_hash(raw)
        with _cache_lock:
            _session_cache.pop(th, None)
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (th,))


def delete_user_sessions(user_id: int) -> None:
    _invalidate_user_cache(user_id)
    db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def set_session_cookie(response: Response, request: Request, raw_token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=raw_token,
        max_age=config.SESSION_TTL_DAYS * 86400,
        httponly=True,
        samesite="lax",
        secure=(request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"),
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=COOKIE_NAME, path="/")


def _extract_token(request: Request) -> str | None:
    tok = request.cookies.get(COOKIE_NAME)
    if tok:
        return tok
    hdr = request.headers.get("authorization") or ""
    if hdr.lower().startswith("bearer "):
        return hdr[7:].strip() or None
    return None


def get_optional_user(request: Request) -> dict | None:
    raw = _extract_token(request)
    if not raw:
        return None
    th = _token_hash(raw)
    now_ts = time.monotonic()
    with _cache_lock:
        hit = _session_cache.get(th)
        if hit and now_ts < hit[0]:
            return dict(hit[1])
    row = db.one(
        "SELECT u.id, u.username, u.email, u.full_name, u.role, u.status, u.created_at, u.approved_at, s.expires_at "
        "FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ?",
        (th,),
    )
    if not row:
        return None
    if row["expires_at"] <= db.now() or row["status"] != "active":
        delete_session(raw)
        return None
    pub = _public_user(row)
    with _cache_lock:
        _session_cache[th] = (now_ts + _SESSION_CACHE_TTL, pub)
    return dict(pub)


def get_current_user(request: Request) -> dict:
    user = get_optional_user(request)
    if not user:
        raise HTTPException(401, "Silakan masuk terlebih dahulu.")
    return user


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(403, "Akses khusus Admin.")
    return user


# --------------------------------------------------------------------------- user operations
def has_any_users() -> bool:
    r = db.one("SELECT COUNT(*) AS n FROM users")
    return bool(r and r["n"] > 0)


def pending_count() -> int:
    r = db.one("SELECT COUNT(*) AS n FROM users WHERE status = 'pending'")
    return int(r["n"]) if r else 0


def register_user(username: str, email: str, full_name: str, password: str) -> tuple[dict, bool]:
    """Daftarkan akun baru. Akun pertama otomatis Admin aktif; sisanya Reviewer menunggu persetujuan."""
    u = normalize_username(username)
    em = normalize_email(email)
    fn = validate_full_name(full_name)
    pw = validate_password(password, disallow=(u, em))
    with _register_lock:
        if db.one("SELECT id FROM users WHERE username = ?", (u,)):
            raise HTTPException(409, f"Username “{u}” sudah terdaftar.")
        if db.one("SELECT id FROM users WHERE email = ?", (em,)):
            raise HTTPException(409, f"Email “{em}” sudah terdaftar.")
        first = not has_any_users()
        role = "admin" if first else "reviewer"
        status = "active" if first else "pending"
        now = db.now()
        uid = db.execute(
            "INSERT INTO users(username, email, full_name, password_hash, role, status, created_at, approved_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (u, em, fn, hash_password(pw), role, status, now, now if first else None),
        )
    row = db.one("SELECT * FROM users WHERE id = ?", (uid,))
    return _public_user(row), first


def create_user_by_admin(username: str, email: str, full_name: str, password: str, role: str, admin_id: int) -> dict:
    u = normalize_username(username)
    em = normalize_email(email)
    fn = validate_full_name(full_name)
    pw = validate_password(password, disallow=(u, em))
    if role not in VALID_ROLES:
        raise HTTPException(422, "Peran tidak valid (pilih admin atau reviewer).")
    with _register_lock:
        if db.one("SELECT id FROM users WHERE username = ?", (u,)):
            raise HTTPException(409, f"Username “{u}” sudah terdaftar.")
        if db.one("SELECT id FROM users WHERE email = ?", (em,)):
            raise HTTPException(409, f"Email “{em}” sudah terdaftar.")
        now = db.now()
        uid = db.execute(
            "INSERT INTO users(username, email, full_name, password_hash, role, status, created_at, approved_at, approved_by) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (u, em, fn, hash_password(pw), role, "active", now, now, admin_id),
        )
    row = db.one("SELECT * FROM users WHERE id = ?", (uid,))
    return _public_user(row)


def authenticate(identifier: str, password: str) -> dict:
    ident = (identifier or "").strip().lower()
    if not ident or not password:
        raise HTTPException(401, "Username/email dan kata sandi wajib diisi.")
    row = db.one("SELECT * FROM users WHERE username = ? OR email = ?", (ident, ident))
    if not row:
        verify_password(password, _DUMMY_HASH)
        raise HTTPException(401, "Username/email atau kata sandi salah.")
    if not verify_password(password, row["password_hash"]):
        raise HTTPException(401, "Username/email atau kata sandi salah.")
    if row["status"] == "pending":
        raise HTTPException(403, "Akun Anda masih menunggu persetujuan Admin.")
    if row["status"] != "active":
        raise HTTPException(403, "Akun Anda dinonaktifkan. Hubungi Admin.")
    return _public_user(row)


def update_profile(user_id: int, full_name: str, email: str) -> dict:
    fn = validate_full_name(full_name)
    em = normalize_email(email)
    with _register_lock:
        other = db.one("SELECT id FROM users WHERE email = ? AND id <> ?", (em, user_id))
        if other:
            raise HTTPException(409, f"Email “{em}” sudah digunakan akun lain.")
        db.execute("UPDATE users SET full_name = ?, email = ? WHERE id = ?", (fn, em, user_id))
    _invalidate_user_cache(user_id)
    row = db.one("SELECT * FROM users WHERE id = ?", (user_id,))
    return _public_user(row)


def change_password(user_id: int, current_password: str, new_password: str) -> None:
    row = db.one("SELECT * FROM users WHERE id = ?", (user_id,))
    if not row or not verify_password(current_password, row["password_hash"]):
        raise HTTPException(400, "Kata sandi saat ini tidak sesuai.")
    validate_password(new_password, disallow=(row["username"], row.get("email") or ""))
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new_password), user_id))
    # Cabut semua sesi lama agar sesi yang mungkin bocor tidak lagi berlaku (A02/A07)
    delete_user_sessions(user_id)


def list_users() -> list[dict]:
    rows = db.rows(
        "SELECT id, username, email, full_name, role, status, created_at, approved_at "
        "FROM users ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'active' THEN 1 ELSE 2 END, id DESC"
    )
    return [_public_user(r) for r in rows]


def _active_admin_count() -> int:
    r = db.one("SELECT COUNT(*) AS n FROM users WHERE role = 'admin' AND status = 'active'")
    return int(r["n"]) if r else 0


def update_user_by_admin(
    target_id: int,
    admin_id: int,
    *,
    role: str | None = None,
    status: str | None = None,
    password: str | None = None,
) -> dict:
    target = db.one("SELECT * FROM users WHERE id = ?", (target_id,))
    if not target:
        raise HTTPException(404, "Pengguna tidak ditemukan.")
    new_role = role if role is not None else target["role"]
    new_status = status if status is not None else target["status"]
    if new_role not in VALID_ROLES:
        raise HTTPException(422, "Peran tidak valid.")
    if new_status not in VALID_STATUSES:
        raise HTTPException(422, "Status tidak valid.")
    if target_id == admin_id and (new_role != "admin" or new_status != "active"):
        raise HTTPException(400, "Anda tidak dapat menurunkan peran atau menonaktifkan akun sendiri.")
    if target["role"] == "admin" and target["status"] == "active" and (new_role != "admin" or new_status != "active"):
        if _active_admin_count() <= 1:
            raise HTTPException(400, "Harus ada minimal satu Admin aktif.")

    approved_at = target.get("approved_at")
    approved_by = target.get("approved_by")
    if new_status == "active" and not approved_at:
        approved_at = db.now()
        approved_by = admin_id

    if password:
        validate_password(password, disallow=(target["username"], target.get("email") or ""))
        db.execute(
            "UPDATE users SET role=?, status=?, password_hash=?, approved_at=?, approved_by=? WHERE id=?",
            (new_role, new_status, hash_password(password), approved_at, approved_by, target_id),
        )
        delete_user_sessions(target_id)
    else:
        db.execute(
            "UPDATE users SET role=?, status=?, approved_at=?, approved_by=? WHERE id=?",
            (new_role, new_status, approved_at, approved_by, target_id),
        )
    if new_status != "active":
        delete_user_sessions(target_id)
    else:
        _invalidate_user_cache(target_id)
    updated = db.one("SELECT * FROM users WHERE id = ?", (target_id,))
    return _public_user(updated)


def delete_user_by_admin(target_id: int, admin_id: int) -> None:
    target = db.one("SELECT * FROM users WHERE id = ?", (target_id,))
    if not target:
        raise HTTPException(404, "Pengguna tidak ditemukan.")
    if target_id == admin_id:
        raise HTTPException(400, "Anda tidak dapat menghapus akun sendiri.")
    if target["role"] == "admin" and target["status"] == "active" and _active_admin_count() <= 1:
        raise HTTPException(400, "Harus ada minimal satu Admin aktif.")
    delete_user_sessions(target_id)
    db.execute("DELETE FROM users WHERE id = ?", (target_id,))
