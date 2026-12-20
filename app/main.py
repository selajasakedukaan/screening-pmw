"""API & server web Agen Screening Proposal PMW — UPAPKK."""
from __future__ import annotations

import json
import re
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import auth, chat, config, db, importer, pipeline, security
from .duplicates import find_internal_duplicates
from .exporter import build_workbook
from .rubric import CATEGORIES, CRITERIA, VERDICTS, normalize_category
from .scoring import benchmarks, finalize_view


# --------------------------------------------------------------------------- startup
def seed_if_empty() -> None:
    if db.batch_summary():
        return
    seed = config.SEED_DIR / "winners_seed.json"
    if not seed.exists():
        return
    data = json.loads(seed.read_text(encoding="utf-8"))
    for b in data["batches"]:
        bid = db.get_or_create_batch(b["name"], b.get("period"))
        for w in b["winners"]:
            db.add_winner(bid, kategori=w.get("kategori"), nama_usaha=w["nama_usaha"], nama_ketua=w["nama_ketua"],
                          npm=w.get("npm"), prodi=w.get("prodi"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    auth.cleanup_expired_sessions()
    seed_if_empty()
    n = pipeline.requeue_unfinished()
    if n:
        print(f"[PMW] Melanjutkan {n} proposal yang belum selesai.")
    print(f"[PMW] Basis data: {'SUPABASE (PostgreSQL)' if config.use_postgres() else f'SQLITE ({config.DB_PATH.name})'}")
    print(f"[PMW] Mesin penilai: {pipeline.engine_name().upper()}"
          + (f" ({config.provider()}, model {config.model_name()})" if pipeline.engine_name() == "ai" else " — isi GEMINI_API_KEY di .env untuk mode AI"))
    yield


app = FastAPI(
    title="Agen Screening Proposal PMW — UPAPKK",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if config.DEBUG else None,
    redoc_url="/redoc" if config.DEBUG else None,
    openapi_url="/openapi.json" if config.DEBUG else None,
)
app.add_middleware(GZipMiddleware, minimum_size=500)


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    """Proteksi CSRF Origin/Referer + header keamanan OWASP + auto-audit aktivitas API."""
    security.reset_request_audit_flag()
    csrf_err = security.check_csrf_origin(request, auth.COOKIE_NAME)
    if csrf_err is not None:
        security.apply_security_headers(request, csrf_err)
        return csrf_err
    response = await call_next(request)
    security.apply_security_headers(request, response)

    # Catat otomatis aksi pengubah state yang belum dicatat eksplisit oleh endpoint
    path = request.url.path
    if (
        path.startswith("/api/")
        and not path.startswith("/api/audit-logs")
        and request.method in ("POST", "PUT", "PATCH", "DELETE")
        and not security.was_request_audited()
    ):
        actor = auth.get_optional_user(request)
        security.audit(
            "api_activity",
            actor=actor,
            ip=security.client_ip(request),
            detail=f"{request.method} {path} status={response.status_code}",
        )
    return response


# --------------------------------------------------------------------------- helpers
def _parse_result(row: dict) -> dict | None:
    if row.get("result_json"):
        try:
            return json.loads(row["result_json"])
        except json.JSONDecodeError:
            return None
    return None


def _screening_row(sid: int) -> dict:
    r = db.one("SELECT * FROM screenings WHERE id = ?", (sid,))
    if not r:
        raise HTTPException(404, "Sesi screening tidak ditemukan.")
    return r


def build_view(sid: int, full: bool = False) -> dict:
    with db.conn() as c:
        scr_rows = security._exec_rows(c, "SELECT * FROM screenings WHERE id = ?", [sid])
        if not scr_rows:
            raise HTTPException(404, "Sesi screening tidak ditemukan.")
        scr = scr_rows[0]
        props = security._exec_rows(c, "SELECT * FROM proposals WHERE screening_id = ? ORDER BY id", [sid])
    settings = {**db.DEFAULT_SETTINGS, **json.loads(scr["settings_json"] or "{}")}
    items = []
    for p in props:
        items.append({
            "id": p["id"], "filename": p["filename"], "status": p["status"], "stage": p["stage"], "error": p["error"],
            "total_score": p["total_score"], "final_verdict": p["final_verdict"], "final_note": p["final_note"],
            "result": _parse_result(p),
        })
    ident_list = []
    for it in items:
        if it["result"]:
            i = it["result"]["identitas"]
            ident_list.append({"id": it["id"], "filename": it["filename"], "nama_usaha": i["nama_usaha"],
                               "npm_ketua": i.get("npm_ketua"), "anggota": i.get("anggota", [])})
    finalize_view(items, scr["category"], settings, find_internal_duplicates(ident_list))

    counts = {"total": len(items), "done": 0, "error": 0, "active": 0}
    by_verdict: dict[str, int] = {}
    for it in items:
        if it["status"] == "done":
            counts["done"] += 1
        elif it["status"] == "error":
            counts["error"] += 1
        else:
            counts["active"] += 1
        v = it.get("effective_verdict")
        if v:
            by_verdict[v] = by_verdict.get(v, 0) + 1

    out_items = []
    for it in items:
        res = it["result"]
        row = {k: it.get(k) for k in ("id", "filename", "status", "stage", "error", "total_score", "final_verdict",
                                      "final_note", "rank", "dalam_kuota", "ai_verdict", "effective_verdict")}
        if res:
            row["ringkas"] = {
                "nama_usaha": res["identitas"]["nama_usaha"], "nama_ketua": res["identitas"]["nama_ketua"],
                "npm_ketua": res["identitas"].get("npm_ketua"), "program_studi": res["identitas"].get("program_studi"),
                "kriteria": [{"key": c["key"], "skor": c["skor"], "max": c["max"]} for c in res["skor"]["kriteria"]],
                "total": res["skor"]["total"],
                "riwayat": res["riwayat"]["status"],
                "n_peringatan": len([w for w in res["peringatan"] if w["level"] in ("warn", "danger")]),
                "peringatan": [w["text"] for w in res["peringatan"] if w["level"] in ("warn", "danger")][:2],
                "perlu_review": res["rekomendasi"]["perlu_review_manusia"],
            }
            if full:
                row["result"] = res
        out_items.append(row)
    return {
        "id": scr["id"], "title": scr["title"], "category": scr["category"], "engine": scr["engine"],
        "created_at": scr["created_at"], "settings": settings, "counts": counts, "by_verdict": by_verdict,
        "quota": (settings.get("quota") or {}).get(scr["category"]), "items": out_items,
    }


def _save_pdfs(sid: int, files: list[UploadFile]) -> tuple[list[int], list[str]]:
    if len(files) > config.MAX_UPLOAD_FILES:
        raise HTTPException(422, f"Maksimal {config.MAX_UPLOAD_FILES} file PDF per unggahan.")
    folder = config.UPLOAD_DIR / str(sid)
    folder.mkdir(parents=True, exist_ok=True)
    created, rejected = [], []
    max_bytes = config.MAX_UPLOAD_MB * 1024 * 1024
    for f in files:
        name = pipeline.safe_filename(f.filename or "proposal.pdf")
        data = f.file.read(max_bytes + 1)
        if not name.lower().endswith(".pdf"):
            rejected.append(f"{name}: bukan file PDF"); continue
        if len(data) > max_bytes:
            rejected.append(f"{name}: lebih dari {config.MAX_UPLOAD_MB} MB"); continue
        if not data.startswith(b"%PDF"):
            rejected.append(f"{name}: isi file bukan PDF yang valid"); continue
        path = folder / f"{uuid.uuid4().hex[:8]}_{name}"
        path.write_bytes(data)
        pid = db.execute(
            "INSERT INTO proposals(screening_id, filename, file_path, created_at) VALUES(?,?,?,?)",
            (sid, name, str(path), db.now()),
        )
        created.append(pid)
    return created, rejected


# --------------------------------------------------------------------------- auth & users
class RegisterIn(BaseModel):
    username: str
    email: str
    full_name: str
    password: str


class LoginIn(BaseModel):
    username: str
    password: str


class ProfileIn(BaseModel):
    full_name: str
    email: str


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str


class AdminCreateUserIn(BaseModel):
    username: str
    email: str
    full_name: str
    password: str
    role: str = "reviewer"


class AdminUpdateUserIn(BaseModel):
    role: Optional[str] = None
    status: Optional[str] = None
    password: Optional[str] = None


@app.get("/api/auth/me")
def auth_me(request: Request):
    user = auth.get_optional_user(request)
    return {
        "authenticated": bool(user),
        "user": user,
        "has_users": auth.has_any_users(),
    }


@app.post("/api/auth/register")
def auth_register(body: RegisterIn, request: Request, response: Response):
    ip = security.client_ip(request)
    security.limiter.check(f"reg:{ip}", limit=5, window_sec=900, message="Terlalu banyak percobaan pendaftaran. Coba lagi 15 menit lagi.")
    user, is_first_admin = auth.register_user(body.username, body.email, body.full_name, body.password)
    if is_first_admin:
        token = auth.create_session(user["id"])
        auth.set_session_cookie(response, request, token)
        security.audit("register_admin", actor=user, ip=ip, detail="Akun Admin pertama dibuat")
        return {"user": user, "auto_login": True, "first_admin": True, "message": "Akun Admin pertama berhasil dibuat."}
    security.audit("register_pending", actor=user, ip=ip, detail=f"email={user['email']}")
    return {
        "user": user,
        "auto_login": False,
        "first_admin": False,
        "message": "Pendaftaran berhasil. Akun Anda menunggu persetujuan Admin sebelum dapat digunakan.",
    }


@app.post("/api/auth/login")
def auth_login(body: LoginIn, request: Request, response: Response):
    ip = security.client_ip(request)
    ident = (body.username or "").strip().lower()[:80]
    try:
        security.limiter.check(f"login:{ip}:{ident}", limit=10, window_sec=300, message="Terlalu banyak percobaan masuk. Coba lagi 5 menit lagi.")
    except HTTPException:
        security.audit("login_rate_limited", ip=ip, detail=f"ident={ident}")
        raise
    try:
        user = auth.authenticate(body.username, body.password)
    except HTTPException as exc:
        security.audit("login_failed", ip=ip, detail=f"ident={ident} status={exc.status_code}")
        raise
    token = auth.create_session(user["id"])
    auth.set_session_cookie(response, request, token)
    security.audit("login_success", actor=user, ip=ip)
    return {"user": user}


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response):
    user = auth.get_optional_user(request)
    auth.delete_session(request.cookies.get(auth.COOKIE_NAME))
    auth.clear_session_cookie(response)
    if user:
        security.audit("logout", actor=user, ip=security.client_ip(request))
    return {"ok": True}


@app.patch("/api/auth/profile")
def auth_update_profile(body: ProfileIn, request: Request, user: dict = Depends(auth.get_current_user)):
    updated = auth.update_profile(user["id"], body.full_name, body.email)
    security.audit("profile_updated", actor=updated, ip=security.client_ip(request))
    return {"user": updated}


@app.post("/api/auth/change-password")
def auth_change_password(body: ChangePasswordIn, request: Request, response: Response, user: dict = Depends(auth.get_current_user)):
    auth.change_password(user["id"], body.current_password, body.new_password)
    # Terbitkan sesi baru setelah seluruh sesi lama dicabut
    token = auth.create_session(user["id"])
    auth.set_session_cookie(response, request, token)
    security.audit("password_changed", actor=user, ip=security.client_ip(request))
    return {"ok": True}


@app.get("/api/audit-logs")
def get_audit_logs(
    limit: int = 20,
    offset: int = 0,
    before_id: Optional[int] = None,
    event: Optional[str] = None,
    q: Optional[str] = None,
    include_total: bool = True,
    include_events: bool = True,
    _: dict = Depends(auth.require_admin),
):
    return security.query_audit_logs(
        limit=limit,
        offset=offset,
        before_id=before_id,
        event=event,
        q=q,
        include_total=include_total,
        include_events=include_events,
    )


@app.get("/api/users")
def list_users(_: dict = Depends(auth.require_admin)):
    users = auth.list_users()
    counts = {
        "total": len(users),
        "pending": sum(1 for u in users if u["status"] == "pending"),
        "active": sum(1 for u in users if u["status"] == "active"),
        "disabled": sum(1 for u in users if u["status"] == "disabled"),
    }
    return {"items": users, "counts": counts}


@app.post("/api/users")
def admin_create_user(body: AdminCreateUserIn, request: Request, admin: dict = Depends(auth.require_admin)):
    created = auth.create_user_by_admin(body.username, body.email, body.full_name, body.password, body.role, admin["id"])
    security.audit("user_created", actor=admin, ip=security.client_ip(request), detail=f"target={created['username']} role={created['role']}")
    return created


@app.patch("/api/users/{uid}")
def admin_update_user(uid: int, body: AdminUpdateUserIn, request: Request, admin: dict = Depends(auth.require_admin)):
    updated = auth.update_user_by_admin(
        uid,
        admin["id"],
        role=body.role,
        status=body.status,
        password=(body.password or "").strip() or None,
    )
    security.audit("user_updated", actor=admin, ip=security.client_ip(request), detail=f"target={updated['username']} role={updated['role']} status={updated['status']}")
    return updated


@app.delete("/api/users/{uid}")
def admin_delete_user(uid: int, request: Request, admin: dict = Depends(auth.require_admin)):
    auth.delete_user_by_admin(uid, admin["id"])
    security.audit("user_deleted", actor=admin, ip=security.client_ip(request), detail=f"target_id={uid}")
    return {"ok": True}


# --------------------------------------------------------------------------- meta & settings
@app.get("/api/meta")
def meta(user: dict = Depends(auth.get_current_user)):
    eng = pipeline.engine_name()
    with db.conn() as c:
        cat_rows = security._exec_rows(c, "SELECT category, COUNT(*) n FROM screenings GROUP BY category", [])
        batches = security._exec_rows(
            c,
            "SELECT b.id, b.name, b.period, b.created_at, COUNT(w.id) AS jumlah "
            "FROM batches b LEFT JOIN winners w ON w.batch_id = b.id GROUP BY b.id ORDER BY b.id",
            [],
        )
        pending = 0
        if user["role"] == "admin":
            prow = security._exec_one(c, "SELECT COUNT(*) AS n FROM users WHERE status = 'pending'", [])
            pending = int(prow["n"]) if prow else 0
    counts = {r["category"]: r["n"] for r in cat_rows}
    return {
        "categories": [{"key": k, "label": v["label"], "focus": v["focus"], "screenings": counts.get(k, 0)} for k, v in CATEGORIES.items()],
        "criteria": [{"key": c["key"], "label": c["label"], "max": c["max"], "color": c["color"], "question": c["question"],
                      "sub": [{"key": s["key"], "label": s["label"], "max": s["max"]} for s in c["sub"]]} for c in CRITERIA],
        "verdicts": VERDICTS,
        "limits": {"mb": config.MAX_UPLOAD_MB},
        "engine": {"mode": eng, "provider": config.provider(), "model": config.model_name(), "passes": config.AI_PASSES},
        "batches": batches,
        "benchmarks": benchmarks(),
        "settings": db.get_settings(),
        "user": user,
        "pending_users": pending,
    }


class SettingsIn(BaseModel):
    threshold_layak: Optional[float] = None
    threshold_pertimbangkan: Optional[float] = None
    quota: Optional[dict] = None
    custom_instructions: Optional[str] = None
    max_budget: Optional[float] = None
    name_match_threshold: Optional[int] = None
    title_similarity_threshold: Optional[int] = None


@app.put("/api/settings")
def put_settings(body: SettingsIn, request: Request, admin: dict = Depends(auth.require_admin)):
    data = body.model_dump(exclude_unset=True)
    if "custom_instructions" in data and data["custom_instructions"] is not None:
        data["custom_instructions"] = str(data["custom_instructions"]).strip()[:2000]
    cur = db.get_settings()
    tl = data.get("threshold_layak", cur["threshold_layak"])
    tp = data.get("threshold_pertimbangkan", cur["threshold_pertimbangkan"])
    if not (0 <= tp < tl <= 100):
        raise HTTPException(422, "Ambang 'Dipertimbangkan' harus lebih kecil dari ambang 'Layak', dan keduanya 0–100.")
    if "quota" in data:
        q = {}
        for k, v in (data["quota"] or {}).items():
            if k in CATEGORIES and v not in (None, "", 0):
                q[k] = max(0, int(v))
        data["quota"] = q
    saved = db.save_settings(data)
    security.audit("settings_updated", actor=admin, ip=security.client_ip(request))
    return saved


# --------------------------------------------------------------------------- penerima dana sebelumnya
@app.get("/api/batches")
def list_batches(_: dict = Depends(auth.get_current_user)):
    return db.batch_summary()


@app.get("/api/winners")
def list_winners(batch_id: Optional[int] = None, q: Optional[str] = None, kategori: Optional[str] = None, _: dict = Depends(auth.get_current_user)):
    out = db.all_winners()
    if batch_id:
        out = [w for w in out if w["batch_id"] == batch_id]
    if kategori:
        out = [w for w in out if w["kategori"] == kategori]
    if q:
        ql = q.lower()
        out = [w for w in out if ql in f"{w['nama_usaha']} {w['nama_ketua']} {w.get('npm') or ''}".lower()]
    return out


@app.get("/api/winners/audit")
def audit_winners(_: dict = Depends(auth.get_current_user)):
    """Temukan orang yang sama tercatat lolos di lebih dari satu batch (pelanggaran aturan pendanaan)."""
    winners = db.all_winners()
    by_npm: dict[str, list[dict]] = {}
    tanpa_npm: list[str] = []
    for w in winners:
        if w.get("npm"):
            by_npm.setdefault(w["npm"], []).append(w)
        else:
            tanpa_npm.append(w["nama_usaha"])
    out = []
    for npm, ws in by_npm.items():
        if len({w["batch_id"] for w in ws}) > 1:
            out.append({"npm": npm, "nama_ketua": ws[0]["nama_ketua"],
                        "riwayat": [{"batch": w["batch_name"], "nama_usaha": w["nama_usaha"], "kategori": w["kategori"]} for w in ws]})
    return {"ganda": out, "tanpa_npm": tanpa_npm}


@app.post("/api/batches/import")
def import_batch(request: Request, name: str = Form(...), period: str = Form(""), file: UploadFile = File(...), admin: dict = Depends(auth.require_admin)):
    name = name.strip()[:120]
    if not name:
        raise HTTPException(422, "Nama batch wajib diisi.")
    max_excel = config.MAX_EXCEL_MB * 1024 * 1024
    data = file.file.read(max_excel + 1)
    if len(data) > max_excel:
        raise HTTPException(422, f"Ukuran file Excel melebihi batas {config.MAX_EXCEL_MB} MB.")
    if not data.startswith(b"PK\x03\x04"):
        raise HTTPException(422, "File bukan format Excel .xlsx yang valid.")
    try:
        items = importer.parse_winners_workbook(data)
    except Exception:
        raise HTTPException(422, "File Excel tidak dapat dibaca. Pastikan formatnya .xlsx.")
    if not items:
        raise HTTPException(422, "Tidak ada data peserta. Pastikan ada kolom NAMA USAHA, NAMA KETUA, dan NPM.")
    existing = db.one("SELECT id FROM batches WHERE name = ?", (name,))
    if existing:
        raise HTTPException(409, f"Batch “{name}” sudah ada. Gunakan nama lain atau hapus batch lama terlebih dahulu.")
    bid = db.get_or_create_batch(name, period.strip()[:80] or None)
    for w in items:
        db.add_winner(bid, kategori=w["kategori"], nama_usaha=w["nama_usaha"], nama_ketua=w["nama_ketua"],
                      npm=w["npm"], prodi=w["prodi"])
    no_npm = sum(1 for w in items if not w["npm"])
    security.audit("batch_imported", actor=admin, ip=security.client_ip(request), detail=f"batch={name} count={len(items)}")
    return {"batch_id": bid, "imported": len(items), "tanpa_npm": no_npm}


class WinnerIn(BaseModel):
    batch_id: int
    kategori: Optional[str] = None
    nama_usaha: str
    nama_ketua: str
    npm: Optional[str] = None
    prodi: Optional[str] = None


@app.post("/api/winners")
def add_winner(body: WinnerIn, request: Request, admin: dict = Depends(auth.require_admin)):
    if not db.one("SELECT id FROM batches WHERE id = ?", (body.batch_id,)):
        raise HTTPException(404, "Batch tidak ditemukan.")
    npm = importer.clean_npm(body.npm)
    nama_usaha = importer.clean_name(body.nama_usaha)
    wid = db.add_winner(body.batch_id, kategori=normalize_category(body.kategori) or body.kategori,
                        nama_usaha=nama_usaha, nama_ketua=importer.clean_name(body.nama_ketua),
                        npm=npm, prodi=body.prodi)
    security.audit("winner_added", actor=admin, ip=security.client_ip(request), detail=f"id={wid} usaha={nama_usaha}")
    return {"id": wid}


@app.put("/api/winners/{wid}")
def update_winner(wid: int, body: WinnerIn, request: Request, admin: dict = Depends(auth.require_admin)):
    if not db.one("SELECT id FROM winners WHERE id = ?", (wid,)):
        raise HTTPException(404, "Penerima tidak ditemukan.")
    if not db.one("SELECT id FROM batches WHERE id = ?", (body.batch_id,)):
        raise HTTPException(404, "Batch tidak ditemukan.")
    nama_usaha = importer.clean_name(body.nama_usaha)
    db.execute(
        "UPDATE winners SET batch_id = ?, kategori = ?, nama_usaha = ?, nama_ketua = ?, npm = ?, prodi = ? WHERE id = ?",
        (body.batch_id, normalize_category(body.kategori) or body.kategori,
         nama_usaha, importer.clean_name(body.nama_ketua),
         importer.clean_npm(body.npm), body.prodi, wid),
    )
    security.audit("winner_updated", actor=admin, ip=security.client_ip(request), detail=f"id={wid} usaha={nama_usaha}")
    return {"ok": True}


@app.delete("/api/winners/{wid}")
def delete_winner(wid: int, request: Request, admin: dict = Depends(auth.require_admin)):
    w = db.one("SELECT nama_usaha FROM winners WHERE id = ?", (wid,))
    db.execute("DELETE FROM winners WHERE id = ?", (wid,))
    if w:
        security.audit("winner_deleted", actor=admin, ip=security.client_ip(request), detail=f"id={wid} usaha={w['nama_usaha']}")
    return {"ok": True}


@app.delete("/api/batches/{bid}")
def delete_batch(bid: int, request: Request, admin: dict = Depends(auth.require_admin)):
    b = db.one("SELECT name FROM batches WHERE id = ?", (bid,))
    db.execute("DELETE FROM batches WHERE id = ?", (bid,))
    if b:
        security.audit("batch_deleted", actor=admin, ip=security.client_ip(request), detail=f"id={bid} batch={b['name']}")
    return {"ok": True}


# --------------------------------------------------------------------------- screening
@app.post("/api/screenings")
def create_screening(request: Request, category: str = Form(...), title: str = Form(""), files: list[UploadFile] = File(...), user: dict = Depends(auth.get_current_user)):
    if category not in CATEGORIES:
        raise HTTPException(422, "Bidang tidak dikenal.")
    if not files:
        raise HTTPException(422, "Unggah minimal satu proposal PDF.")
    title = title.strip() or f"Screening {CATEGORIES[category]['label']} — {db.now()[:10]}"
    sid = db.execute(
        "INSERT INTO screenings(title, category, engine, created_at, settings_json) VALUES(?,?,?,?,?)",
        (title, category, pipeline.engine_name(), db.now(), json.dumps(db.get_settings())),
    )
    created, rejected = _save_pdfs(sid, files)
    if not created:
        db.execute("DELETE FROM screenings WHERE id = ?", (sid,))
        raise HTTPException(422, "Tidak ada PDF valid. " + "; ".join(rejected))
    for pid in created:
        pipeline.submit(pid)
    security.audit("screening_created", actor=user, ip=security.client_ip(request), detail=f"id={sid} title={title} count={len(created)}")
    return {"id": sid, "accepted": len(created), "rejected": rejected}


@app.post("/api/screenings/{sid}/files")
def add_files(sid: int, request: Request, files: list[UploadFile] = File(...), user: dict = Depends(auth.get_current_user)):
    scr = _screening_row(sid)
    created, rejected = _save_pdfs(sid, files)
    for pid in created:
        pipeline.submit(pid)
    security.audit("files_added", actor=user, ip=security.client_ip(request), detail=f"id={sid} title={scr['title']} count={len(created)}")
    return {"accepted": len(created), "rejected": rejected}


@app.get("/api/screenings")
def list_screenings(category: Optional[str] = None, _: dict = Depends(auth.get_current_user)):
    sql = ("SELECT s.id, s.title, s.category, s.engine, s.created_at, COUNT(p.id) AS total, "
           "COALESCE(SUM(CASE WHEN p.status='done' THEN 1 ELSE 0 END), 0) AS done, "
           "COALESCE(SUM(CASE WHEN p.status='error' THEN 1 ELSE 0 END), 0) AS error, "
           "COALESCE(SUM(CASE WHEN p.verdict='layak' AND p.final_verdict IS NULL THEN 1 ELSE 0 END), 0) AS layak, "
           "COALESCE(SUM(CASE WHEN p.verdict='diskualifikasi' AND p.final_verdict IS NULL THEN 1 ELSE 0 END), 0) AS gugur "
           "FROM screenings s LEFT JOIN proposals p ON p.screening_id = s.id ")
    params: tuple = ()
    if category:
        sql += "WHERE s.category = ? "
        params = (category,)
    sql += "GROUP BY s.id ORDER BY s.id DESC"
    return db.rows(sql, params)


class ScreeningUpdateIn(BaseModel):
    title: Optional[str] = None
    category: Optional[str] = None


@app.get("/api/screenings/{sid}")
def get_screening(sid: int, _: dict = Depends(auth.get_current_user)):
    return build_view(sid)


@app.patch("/api/screenings/{sid}")
def update_screening(sid: int, body: ScreeningUpdateIn, request: Request, user: dict = Depends(auth.get_current_user)):
    scr = _screening_row(sid)
    new_title = scr["title"] if body.title is None else body.title.strip()[:200]
    if not new_title:
        raise HTTPException(422, "Nama sesi wajib diisi.")
    new_cat = scr["category"] if body.category is None else body.category.strip()
    if new_cat not in CATEGORIES:
        raise HTTPException(422, "Bidang tidak dikenal.")
    db.execute("UPDATE screenings SET title = ?, category = ? WHERE id = ?", (new_title, new_cat, sid))
    security.audit("screening_updated", actor=user, ip=security.client_ip(request), detail=f"id={sid} title={new_title}")
    return {"id": sid, "title": new_title, "category": new_cat}


@app.delete("/api/screenings/{sid}")
def delete_screening(sid: int, request: Request, admin: dict = Depends(auth.require_admin)):
    scr = _screening_row(sid)
    db.execute("DELETE FROM screenings WHERE id = ?", (sid,))
    shutil.rmtree(config.UPLOAD_DIR / str(sid), ignore_errors=True)
    security.audit("screening_deleted", actor=admin, ip=security.client_ip(request), detail=f"id={sid} title={scr['title']}")
    return {"ok": True}


@app.get("/api/screenings/{sid}/export")
def export_screening(sid: int, request: Request, user: dict = Depends(auth.get_current_user)):
    view = build_view(sid, full=True)
    data = build_workbook(view)
    fname = re.sub(r"[^\w\-]+", "_", f"Hasil_{CATEGORIES[view['category']]['label']}_{view['id']}") + ".xlsx"
    security.audit("screening_exported", actor=user, ip=security.client_ip(request), detail=f"id={sid} title={view['title']}")
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


# --------------------------------------------------------------------------- proposal
def _proposal(pid: int) -> dict:
    p = db.one("SELECT * FROM proposals WHERE id = ?", (pid,))
    if not p:
        raise HTTPException(404, "Proposal tidak ditemukan.")
    return p


@app.get("/api/proposals/{pid}")
def get_proposal(pid: int, _: dict = Depends(auth.get_current_user)):
    p = _proposal(pid)
    view = build_view(p["screening_id"], full=True)
    item = next(i for i in view["items"] if i["id"] == pid)
    item["screening"] = {"id": view["id"], "title": view["title"], "category": view["category"], "engine": view["engine"],
                         "quota": view["quota"], "settings": {k: view["settings"][k] for k in ("threshold_layak", "threshold_pertimbangkan")}}
    return item


class DecisionIn(BaseModel):
    final_verdict: Optional[str] = None   # None = ikuti rekomendasi AI
    note: Optional[str] = None


@app.patch("/api/proposals/{pid}/decision")
def set_decision(pid: int, body: DecisionIn, request: Request, user: dict = Depends(auth.get_current_user)):
    p = _proposal(pid)
    if body.final_verdict is not None and body.final_verdict not in ("layak", "pertimbangkan", "tidak_layak", "diskualifikasi"):
        raise HTTPException(422, "Keputusan tidak valid.")
    db.execute("UPDATE proposals SET final_verdict=?, final_note=? WHERE id=?",
               (body.final_verdict, (body.note or "").strip()[:1000] or None, pid))
    security.audit(
        "proposal_decision",
        actor=user,
        ip=security.client_ip(request),
        detail=f"id={pid} file={p['filename']} verdict={body.final_verdict or 'ai'}",
    )
    return {"ok": True}


@app.post("/api/proposals/{pid}/retry")
def retry(pid: int, request: Request, user: dict = Depends(auth.get_current_user)):
    p = _proposal(pid)
    if p["status"] in ("queued", "processing"):
        raise HTTPException(409, "Proposal sedang diproses.")
    db.execute("UPDATE proposals SET status='queued', error=NULL, result_json=NULL, total_score=NULL, verdict=NULL WHERE id=?", (pid,))
    # gunakan mesin yang aktif saat ini (mis. setelah API key diisi)
    db.execute("UPDATE screenings SET engine=? WHERE id=?", (pipeline.engine_name(), p["screening_id"]))
    pipeline.submit(pid)
    security.audit("proposal_retried", actor=user, ip=security.client_ip(request), detail=f"id={pid} file={p['filename']}")
    return {"ok": True}


@app.delete("/api/proposals/{pid}")
def delete_proposal(pid: int, request: Request, admin: dict = Depends(auth.require_admin)):
    p = _proposal(pid)
    safe_path = security.ensure_within_dir(Path(p["file_path"]), config.UPLOAD_DIR)
    safe_path.unlink(missing_ok=True)
    db.execute("DELETE FROM proposals WHERE id = ?", (pid,))
    security.audit("proposal_deleted", actor=admin, ip=security.client_ip(request), detail=f"id={pid} file={p['filename']}")
    return {"ok": True}


@app.get("/api/proposals/{pid}/pdf")
def proposal_pdf(pid: int, request: Request, user: dict = Depends(auth.get_current_user)):
    p = _proposal(pid)
    path = security.ensure_within_dir(Path(p["file_path"]), config.UPLOAD_DIR)
    if not path.exists():
        raise HTTPException(404, "File proposal tidak ditemukan di server.")
    safe_name = pipeline.safe_filename(p["filename"])
    security.audit("proposal_pdf_viewed", actor=user, ip=security.client_ip(request), detail=f"id={pid} file={p['filename']}")
    return FileResponse(path, media_type="application/pdf", filename=safe_name,
                        content_disposition_type="inline")


class ChatIn(BaseModel):
    message: str
    history: list[dict] = []
    context: dict = {}


@app.post("/api/chat")
def post_chat(body: ChatIn, request: Request, user: dict = Depends(auth.get_current_user)):
    security.limiter.check(f"chat:{user['id']}", limit=30, window_sec=300, message="Terlalu banyak permintaan Asisten AI. Coba sebentar lagi.")
    msg = (body.message or "").strip()[:4000]
    if not msg:
        raise HTTPException(422, "Pesan tidak boleh kosong.")
    reply = chat.reply_chat(msg, body.history[-20:], body.context, build_view)
    security.audit("chat_asked", actor=user, ip=security.client_ip(request), detail=f"len={len(msg)} q={msg[:80]}")
    return reply


@app.exception_handler(Exception)
async def unhandled(_, exc: Exception):
    import traceback
    traceback.print_exception(exc)
    return JSONResponse({"detail": "Terjadi kesalahan internal server."}, status_code=500)


# --------------------------------------------------------------------------- frontend
app.mount("/", StaticFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
