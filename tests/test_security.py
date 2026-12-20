"""Tes keamanan aplikasi selaras OWASP Top 10."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("SUPABASE_DB_URL", "")

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import config, db, exporter, security
from app.main import app


@pytest.fixture()
def sec_client():
    with TestClient(app) as c:
        security.limiter.clear()
        security.flush_audit_queue()
        db.execute("DELETE FROM audit_logs")
        db.execute("DELETE FROM sessions")
        db.execute("DELETE FROM users")
        yield c


def test_security_headers_and_docs_disabled(sec_client: TestClient):
    res = sec_client.get("/api/auth/me")
    assert res.status_code == 200
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "script-src 'self'" in res.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in res.headers["content-security-policy"]
    assert res.headers["cache-control"] == "no-store"

    # OpenAPI / Swagger tidak terbuka di mode non-debug (A05)
    assert sec_client.get("/docs").status_code == 404
    assert sec_client.get("/openapi.json").status_code == 404


def test_csrf_cross_origin_blocked(sec_client: TestClient):
    r = sec_client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "password123"},
        headers={"Origin": "https://evil.example"},
    )
    assert r.status_code == 403


def test_login_rate_limiting_and_audit_log(sec_client: TestClient):
    sec_client.post("/api/auth/register", json={
        "username": "secadmin",
        "email": "secadmin@upnjatim.ac.id",
        "full_name": "Security Admin",
        "password": "StrongPassword123",
    })
    with TestClient(app) as attacker:
        for _ in range(10):
            r = attacker.post("/api/auth/login", json={"username": "secadmin", "password": "wrongpassword"})
            assert r.status_code == 401
        blocked = attacker.post("/api/auth/login", json={"username": "secadmin", "password": "wrongpassword"})
        assert blocked.status_code == 429
        assert "retry-after" in blocked.headers

    # Admin bisa melihat audit logs yang mencatat kegagalan & rate limit (A09)
    logs = sec_client.get("/api/audit-logs").json()["items"]
    events = {l["event"] for l in logs}
    assert "register_admin" in events
    assert "login_failed" in events
    assert "login_rate_limited" in events


def test_audit_log_filter_search_pagination_and_rbac(sec_client: TestClient):
    sec_client.post("/api/auth/register", json={
        "username": "logadmin",
        "email": "logadmin@upnjatim.ac.id",
        "full_name": "Log Admin",
        "password": "StrongPassword123",
    })
    # Tambah beberapa log melalui aksi admin
    r_user = sec_client.post("/api/users", json={
        "username": "revuser",
        "email": "revuser@upnjatim.ac.id",
        "full_name": "Reviewer User",
        "password": "ReviewerPassword123",
        "role": "reviewer",
    })
    assert r_user.status_code == 200
    sec_client.put("/api/settings", json={"threshold_layak": 80, "threshold_pertimbangkan": 65})

    # Filter by event
    filtered = sec_client.get("/api/audit-logs?event=user_created").json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["event"] == "user_created"
    assert "settings_updated" in filtered["events"]

    # Search by detail text
    searched = sec_client.get("/api/audit-logs?q=revuser").json()
    assert searched["total"] == 1
    assert "revuser" in (searched["items"][0]["detail"] or "")

    # Pagination (offset)
    page1 = sec_client.get("/api/audit-logs?limit=1&offset=0").json()
    page2 = sec_client.get("/api/audit-logs?limit=1&offset=1").json()
    assert page1["total"] >= 3
    assert len(page1["items"]) == 1
    assert len(page2["items"]) == 1
    assert page1["items"][0]["id"] != page2["items"][0]["id"]

    # Cursor pagination (fast path: tanpa COUNT & DISTINCT events)
    cur_p1 = sec_client.get("/api/audit-logs?limit=1&include_total=1&include_events=1").json()
    assert cur_p1["has_more"] is True
    assert cur_p1["next_cursor"] == cur_p1["items"][0]["id"]
    cur_p2 = sec_client.get(
        f"/api/audit-logs?limit=1&before_id={cur_p1['next_cursor']}&include_total=0&include_events=0"
    ).json()
    assert len(cur_p2["items"]) == 1
    assert cur_p2["items"][0]["id"] < cur_p1["items"][0]["id"]
    assert "total" not in cur_p2
    assert "events" not in cur_p2

    # Reviewer tidak boleh mengakses audit logs (403)
    with TestClient(app) as reviewer:
        assert reviewer.post("/api/auth/login", json={
            "username": "revuser",
            "password": "ReviewerPassword123",
        }).status_code == 200
        assert reviewer.get("/api/audit-logs").status_code == 403


def test_password_change_revokes_other_sessions(sec_client: TestClient):
    sec_client.post("/api/auth/register", json={
        "username": "bos",
        "email": "bos@upnjatim.ac.id",
        "full_name": "Bos UPA",
        "password": "passwordAwal1",
    })
    with TestClient(app) as device2:
        assert device2.post("/api/auth/login", json={"username": "bos", "password": "passwordAwal1"}).status_code == 200
        assert device2.get("/api/meta").status_code == 200

        # Device 1 mengganti kata sandi -> sesi di device 2 otomatis dicabut
        assert sec_client.post("/api/auth/change-password", json={
            "current_password": "passwordAwal1",
            "new_password": "passwordBaru2",
        }).status_code == 200
        # Device 1 tetap aktif dengan cookie baru
        assert sec_client.get("/api/meta").status_code == 200
        # Device 2 ditolak (401)
        assert device2.get("/api/meta").status_code == 401


def test_excel_formula_injection_and_path_traversal():
    assert exporter._safe_cell("=CMD|' /C calc'!A0").startswith("'")
    assert exporter._safe_cell("+1+1").startswith("'")
    assert exporter._safe_cell("-2+3").startswith("'")
    assert exporter._safe_cell("@SUM(1,2)").startswith("'")
    assert exporter._safe_cell("Kopi Nusantara") == "Kopi Nusantara"
    assert exporter._safe_cell(85.5) == 85.5

    with pytest.raises(HTTPException) as exc:
        security.ensure_within_dir(Path("/etc/passwd"), config.UPLOAD_DIR)
    assert exc.value.status_code == 403
