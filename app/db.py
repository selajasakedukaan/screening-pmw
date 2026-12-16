"""Lapisan data SQLite (tanpa ORM supaya mudah dipasang & dibaca)."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterable

from . import config

_lock = threading.RLock()

SCHEMA = """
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
    status TEXT NOT NULL DEFAULT 'queued',   -- queued | processing | done | error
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
"""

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


@contextmanager
def conn():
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
        c.executescript(SCHEMA)
        c.execute("PRAGMA journal_mode = WAL")


def rows(sql: str, params: Iterable = ()) -> list[dict]:
    with conn() as c:
        return [dict(r) for r in c.execute(sql, tuple(params)).fetchall()]


def one(sql: str, params: Iterable = ()) -> dict | None:
    r = rows(sql, params)
    return r[0] if r else None


def execute(sql: str, params: Iterable = ()) -> int:
    with conn() as c:
        cur = c.execute(sql, tuple(params))
        return cur.lastrowid


# ---------- settings ----------
def get_settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    for r in rows("SELECT key, value FROM settings"):
        try:
            s[r["key"]] = json.loads(r["value"])
        except json.JSONDecodeError:
            pass
    return s


def save_settings(new: dict) -> dict:
    allowed = set(DEFAULT_SETTINGS)
    with conn() as c:
        for k, v in new.items():
            if k in allowed:
                c.execute(
                    "INSERT INTO settings(key,value) VALUES(?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (k, json.dumps(v)),
                )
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
