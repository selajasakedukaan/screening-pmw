"""Tes autentikasi (login username/email, register + persetujuan admin, profil) dan otorisasi 2 peran."""
from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("SUPABASE_DB_URL", "")

import pytest
from fastapi.testclient import TestClient

from app import db, security
from app.main import app


@pytest.fixture()
def fresh_client():
    with TestClient(app) as c:
        security.limiter.clear()
        db.execute("DELETE FROM sessions")
        db.execute("DELETE FROM users")
        yield c


def test_unauthenticated_blocked(fresh_client: TestClient):
    me = fresh_client.get("/api/auth/me").json()
    assert me == {"authenticated": False, "user": None, "has_users": False}
    assert fresh_client.get("/api/meta").status_code == 401
    assert fresh_client.get("/api/screenings").status_code == 401
    assert fresh_client.get("/api/users").status_code == 401


def test_first_register_is_admin_and_second_requires_approval(fresh_client: TestClient):
    # Email tidak valid ditolak
    bad_email = fresh_client.post("/api/auth/register", json={
        "username": "admin.upa",
        "email": "bukan-email",
        "full_name": "Admin UPAPKK",
        "password": "password123",
    })
    assert bad_email.status_code == 422

    # 1. Akun pertama otomatis Admin & langsung login
    r1 = fresh_client.post("/api/auth/register", json={
        "username": "admin.upa",
        "email": "admin@upnjatim.ac.id",
        "full_name": "Admin UPAPKK",
        "password": "password123",
    })
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["auto_login"] is True
    assert body1["first_admin"] is True
    assert body1["user"]["role"] == "admin"
    assert body1["user"]["email"] == "admin@upnjatim.ac.id"
    assert body1["user"]["status"] == "active"

    # Admin sudah terautentikasi
    assert fresh_client.get("/api/meta").status_code == 200

    # 2. Pendaftar kedua memakai client terpisah -> status pending, tidak bisa login dulu
    with TestClient(app) as c2:
        # Email duplikat ditolak
        dup = c2.post("/api/auth/register", json={
            "username": "panitia1",
            "email": "admin@upnjatim.ac.id",
            "full_name": "Panitia Satu",
            "password": "password123",
        })
        assert dup.status_code == 409

        r2 = c2.post("/api/auth/register", json={
            "username": "panitia1",
            "email": "panitia1@upnjatim.ac.id",
            "full_name": "Panitia Satu",
            "password": "password123",
        })
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2["auto_login"] is False
        assert b2["user"]["role"] == "reviewer"
        assert b2["user"]["status"] == "pending"
        uid = b2["user"]["id"]

        # Coba login sebelum disetujui -> 403
        login_pending = c2.post("/api/auth/login", json={"username": "panitia1@upnjatim.ac.id", "password": "password123"})
        assert login_pending.status_code == 403

        # 3. Admin melihat pending_users == 1 di /api/meta dan menyetujui
        meta = fresh_client.get("/api/meta").json()
        assert meta["pending_users"] == 1
        ap = fresh_client.patch(f"/api/users/{uid}", json={"status": "active", "role": "reviewer"})
        assert ap.status_code == 200
        assert ap.json()["status"] == "active"

        # 4. Sekarang reviewer bisa login memakai EMAIL
        login_ok = c2.post("/api/auth/login", json={"username": "panitia1@upnjatim.ac.id", "password": "password123"})
        assert login_ok.status_code == 200
        assert login_ok.json()["user"]["role"] == "reviewer"

        # 5. Hak akses reviewer: boleh baca meta/winners/screenings, ditolak (403) pada endpoint admin
        assert c2.get("/api/meta").status_code == 200
        assert c2.get("/api/winners").status_code == 200
        assert c2.get("/api/screenings").status_code == 200
        assert c2.put("/api/settings", json={"threshold_layak": 80}).status_code == 403
        assert c2.get("/api/users").status_code == 403
        assert c2.delete("/api/batches/999").status_code == 403

        # 6. Admin tidak bisa menonaktifkan/menghapus diri sendiri
        admin_id = body1["user"]["id"]
        assert fresh_client.patch(f"/api/users/{admin_id}", json={"status": "disabled"}).status_code == 400
        assert fresh_client.delete(f"/api/users/{admin_id}").status_code == 400

        # 7. Admin menonaktifkan reviewer -> sesi reviewer langsung tidak berlaku
        assert fresh_client.patch(f"/api/users/{uid}", json={"status": "disabled"}).status_code == 200
        assert c2.get("/api/meta").status_code == 401


def test_profile_update_change_password_and_logout(fresh_client: TestClient):
    fresh_client.post("/api/auth/register", json={
        "username": "ketua",
        "email": "ketua@upnjatim.ac.id",
        "full_name": "Ketua Panitia",
        "password": "oldpassword1",
    })
    # Update profil (nama & email)
    up = fresh_client.patch("/api/auth/profile", json={
        "full_name": "Ketua UPAPKK",
        "email": "ketua.baru@upnjatim.ac.id",
    })
    assert up.status_code == 200
    assert up.json()["user"]["full_name"] == "Ketua UPAPKK"
    assert up.json()["user"]["email"] == "ketua.baru@upnjatim.ac.id"

    # Ganti kata sandi
    assert fresh_client.post("/api/auth/change-password", json={
        "current_password": "wrongpassword",
        "new_password": "newpassword2",
    }).status_code == 400
    assert fresh_client.post("/api/auth/change-password", json={
        "current_password": "oldpassword1",
        "new_password": "newpassword2",
    }).status_code == 200

    # Logout lalu login lagi dengan email baru & sandi baru
    assert fresh_client.post("/api/auth/logout").status_code == 200
    assert fresh_client.get("/api/meta").status_code == 401
    assert fresh_client.post("/api/auth/login", json={"username": "ketua.baru@upnjatim.ac.id", "password": "oldpassword1"}).status_code == 401
    assert fresh_client.post("/api/auth/login", json={"username": "ketua.baru@upnjatim.ac.id", "password": "newpassword2"}).status_code == 200


def test_update_screening_session(fresh_client: TestClient):
    fresh_client.post("/api/auth/register", json={
        "username": "admin1",
        "email": "admin1@upnjatim.ac.id",
        "full_name": "Admin Satu",
        "password": "password123",
    })
    sid = db.execute(
        "INSERT INTO screenings(title, category, engine, created_at, settings_json) VALUES(?,?,?,?,?)",
        ("Sesi Lama", "makanan_minuman", "heuristic", db.now(), "{}"),
    )
    res = fresh_client.patch(f"/api/screenings/{sid}", json={
        "title": "Sesi Baru 2026",
        "category": "teknologi_inovatif",
    })
    assert res.status_code == 200
    assert res.json() == {"id": sid, "title": "Sesi Baru 2026", "category": "teknologi_inovatif"}

    bad = fresh_client.patch(f"/api/screenings/{sid}", json={"title": "   "})
    assert bad.status_code == 422

