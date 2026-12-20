"""Lapisan data SQLite / Supabase PostgreSQL (tanpa ORM supaya mudah dipasang dan dibaca)."""
from __future__ import annotations

import json
import queue
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterable

from . import config

_lock = threading.RLock()
_pg_pool: queue.LifoQueue = queue.LifoQueue(maxsize=8)
_PG_MAX_IDLE_SEC = 90.0
_settings_cache: tuple[float, dict] | None = None
_SETTINGS_CACHE_TTL = 30.0

SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    period TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS winners (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    kategori TEXT,
    nama_usaha TEXT NOT NULL,
    nama_ketua TEXT NOT NULL,
    npm TEXT,
    prodi TEXT,
    anggota_json TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_winners_npm ON winners(npm);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS screenings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    engine TEXT NOT NULL,
    created_at TEXT NOT NULL,
    settings_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    screening_id INTEGER NOT NULL REFERENCES screenings(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    file_path TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    stage TEXT,
    error TEXT,
    result_json TEXT,
    total_score REAL,
    verdict TEXT,
    final_verdict TEXT,
    final_note TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_prop_scr ON proposals(screening_id);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    email TEXT UNIQUE,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'reviewer',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    approved_at TEXT,
    approved_by INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    event TEXT NOT NULL,
    actor_id INTEGER,
    actor_username TEXT,
    ip TEXT,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at);
"""

PG_SCHEMA_STMTS = [
    """CREATE TABLE IF NOT EXISTS batches (
        id SERIAL PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        period TEXT,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS winners (
        id SERIAL PRIMARY KEY,
        batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
        kategori TEXT,
        nama_usaha TEXT NOT NULL,
        nama_ketua TEXT NOT NULL,
        npm TEXT,
        prodi TEXT,
        anggota_json TEXT NOT NULL DEFAULT '[]'
    )""",
    "CREATE INDEX IF NOT EXISTS idx_winners_npm ON winners(npm)",
    """CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS screenings (
        id SERIAL PRIMARY KEY,
        title TEXT NOT NULL,
        category TEXT NOT NULL,
        engine TEXT NOT NULL,
        created_at TEXT NOT NULL,
        settings_json TEXT NOT NULL DEFAULT '{}'
    )""",
    """CREATE TABLE IF NOT EXISTS proposals (
        id SERIAL PRIMARY KEY,
        screening_id INTEGER NOT NULL REFERENCES screenings(id) ON DELETE CASCADE,
        filename TEXT NOT NULL,
        file_path TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'queued',
        stage TEXT,
        error TEXT,
        result_json TEXT,
        total_score DOUBLE PRECISION,
        verdict TEXT,
        final_verdict TEXT,
        final_note TEXT,
        created_at TEXT NOT NULL,
        finished_at TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_prop_scr ON proposals(screening_id)",
    """CREATE TABLE IF NOT EXISTS users (
        id SERIAL PRIMARY KEY,
        username TEXT NOT NULL UNIQUE,
        email TEXT UNIQUE,
        full_name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'reviewer',
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL,
        approved_at TEXT,
        approved_by INTEGER REFERENCES users(id) ON DELETE SET NULL
    )""",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS email TEXT",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email)",
    """CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)",
    """CREATE TABLE IF NOT EXISTS audit_logs (
        id SERIAL PRIMARY KEY,
        created_at TEXT NOT NULL,
        event TEXT NOT NULL,
        actor_id INTEGER,
        actor_username TEXT,
        ip TEXT,
        detail TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at)",
]

DEFAULT_SETTINGS: dict[str, Any] = {
    "threshold_layak": 75,
    "threshold_pertimbangkan": 65,
    "quota": {},                 # {"makanan_minuman": 9, ...}  kosong = tanpa kuota
    "custom_instructions": "",   # catatan tambahan UPA untuk AI
    "max_budget": None,          # plafon dana hibah (Rp) - opsional
    "name_match_threshold": 90,  # 0-100, kemiripan nama orang
    "title_similarity_threshold": 78,
}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def backend_name() -> str:
    return "postgres" if config.use_postgres() else "sqlite"


def _to_pg(sql: str) -> str:
    return sql.replace("?", "%s")


def _new_pg_conn():
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(
        config.DATABASE_URL,
        row_factory=dict_row,
        prepare_threshold=None,
        connect_timeout=15,
    )


def _borrow_pg_conn():
    now_ts = time.monotonic()
    while True:
        try:
            c, ts = _pg_pool.get_nowait()
        except queue.Empty:
            return _new_pg_conn()
        if c.closed or (now_ts - ts) > _PG_MAX_IDLE_SEC:
            try:
                c.close()
            except Exception:
                pass
            continue
        return c


def _return_pg_conn(c, broken: bool = False) -> None:
    if broken or c.closed:
        try:
            c.close()
        except Exception:
            pass
        return
    try:
        _pg_pool.put_nowait((c, time.monotonic()))
    except queue.Full:
        try:
            c.close()
        except Exception:
            pass


@contextmanager
def conn():
    if config.use_postgres():
        c = _borrow_pg_conn()
        broken = False
        try:
            yield c
            c.commit()
        except Exception:
            try:
                c.rollback()
            except Exception:
                broken = True
            if c.closed:
                broken = True
            raise
        finally:
            _return_pg_conn(c, broken=broken)
        return

    with _lock:
        c = sqlite3.connect(config.DB_PATH, check_same_thread=False, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        try:
            yield c
            c.commit()
        finally:
            c.close()


def init() -> None:
    with conn() as c:
        if config.use_postgres():
            for stmt in PG_SCHEMA_STMTS:
                c.execute(stmt)
        else:
            c.executescript(SQLITE_SCHEMA)
            cols = {r["name"] for r in c.execute("PRAGMA table_info(users)").fetchall()}
            if "email" not in cols:
                c.execute("ALTER TABLE users ADD COLUMN email TEXT")
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email)")
            c.execute("PRAGMA journal_mode = WAL")


def rows(sql: str, params: Iterable = ()) -> list[dict]:
    with conn() as c:
        if config.use_postgres():
            return list(c.execute(_to_pg(sql), tuple(params)).fetchall())
        return [dict(r) for r in c.execute(sql, tuple(params)).fetchall()]


def one(sql: str, params: Iterable = ()) -> dict | None:
    r = rows(sql, params)
    return r[0] if r else None


def execute(sql: str, params: Iterable = ()) -> int:
    with conn() as c:
        if config.use_postgres():
            pg_sql = _to_pg(sql)
            wants_id = (
                bool(re.match(r"^\s*INSERT\s+INTO\s+", pg_sql, re.I))
                and not re.match(r"^\s*INSERT\s+INTO\s+(?:settings|sessions)\b", pg_sql, re.I)
                and "RETURNING" not in pg_sql.upper()
            )
            if wants_id:
                pg_sql = pg_sql.rstrip().rstrip(";") + " RETURNING id"
            cur = c.execute(pg_sql, tuple(params))
            if wants_id:
                row = cur.fetchone()
                return int(row["id"]) if row else 0
            return cur.rowcount or 0
        cur = c.execute(sql, tuple(params))
        return cur.lastrowid


# ---------- settings ----------
def _copy_settings(s: dict) -> dict:
    out = dict(s)
    if isinstance(out.get("quota"), dict):
        out["quota"] = dict(out["quota"])
    return out


def invalidate_settings_cache() -> None:
    global _settings_cache
    with _lock:
        _settings_cache = None


def get_settings() -> dict:
    global _settings_cache
    now_ts = time.monotonic()
    with _lock:
        if _settings_cache and now_ts < _settings_cache[0]:
            return _copy_settings(_settings_cache[1])
    s = _copy_settings(DEFAULT_SETTINGS)
    for r in rows("SELECT key, value FROM settings"):
        try:
            s[r["key"]] = json.loads(r["value"])
        except json.JSONDecodeError:
            pass
    with _lock:
        _settings_cache = (now_ts + _SETTINGS_CACHE_TTL, _copy_settings(s))
    return s


def save_settings(new: dict) -> dict:
    allowed = set(DEFAULT_SETTINGS)
    sql = (
        "INSERT INTO settings(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
    )
    with conn() as c:
        stmt = _to_pg(sql) if config.use_postgres() else sql
        for k, v in new.items():
            if k in allowed:
                c.execute(stmt, (k, json.dumps(v)))
    invalidate_settings_cache()
    return get_settings()


# ---------- batches & winners ----------
def get_or_create_batch(name: str, period: str | None = None) -> int:
    r = one("SELECT id FROM batches WHERE name = ?", (name,))
    if r:
        return r["id"]
    return execute(
        "INSERT INTO batches(name, period, created_at) VALUES(?,?,?)", (name, period, now())
    )


def add_winner(batch_id: int, *, kategori, nama_usaha, nama_ketua, npm, prodi=None, anggota=None) -> int:
    return execute(
        "INSERT INTO winners(batch_id,kategori,nama_usaha,nama_ketua,npm,prodi,anggota_json) "
        "VALUES(?,?,?,?,?,?,?)",
        (batch_id, kategori, nama_usaha, nama_ketua, npm, prodi, json.dumps(anggota or [])),
    )


def all_winners() -> list[dict]:
    out = rows(
        "SELECT w.*, b.name AS batch_name FROM winners w JOIN batches b ON b.id = w.batch_id "
        "ORDER BY b.id, w.id"
    )
    for r in out:
        r["anggota"] = json.loads(r.pop("anggota_json") or "[]")
    return out


def batch_summary() -> list[dict]:
    return rows(
        "SELECT b.id, b.name, b.period, b.created_at, COUNT(w.id) AS jumlah "
        "FROM batches b LEFT JOIN winners w ON w.batch_id = b.id GROUP BY b.id ORDER BY b.id"
    )
