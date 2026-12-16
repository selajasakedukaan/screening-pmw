"""API & server web Agen Screening Proposal PMW — UPAPKK."""
from __future__ import annotations

import json
import re
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, db, importer, pipeline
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
    seed_if_empty()
    n = pipeline.requeue_unfinished()
    if n:
        print(f"[PMW] Melanjutkan {n} proposal yang belum selesai.")
    print(f"[PMW] Mesin penilai: {pipeline.engine_name().upper()}"
          + (f" ({config.provider()}, model {config.model_name()})" if pipeline.engine_name() == "ai" else " — isi GEMINI_API_KEY di .env untuk mode AI"))
    yield


app = FastAPI(title="Agen Screening Proposal PMW — UPAPKK", version="1.0.0", lifespan=lifespan)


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
    scr = _screening_row(sid)
    settings = {**db.DEFAULT_SETTINGS, **json.loads(scr["settings_json"] or "{}")}
    props = db.rows("SELECT * FROM proposals WHERE screening_id = ? ORDER BY id", (sid,))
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
    folder = config.UPLOAD_DIR / str(sid)
    folder.mkdir(parents=True, exist_ok=True)
    created, rejected = [], []
    for f in files:
        name = pipeline.safe_filename(f.filename or "proposal.pdf")
        data = f.file.read()
        if not name.lower().endswith(".pdf"):
            rejected.append(f"{name}: bukan file PDF"); continue
        if not data.startswith(b"%PDF"):
            rejected.append(f"{name}: isi file bukan PDF yang valid"); continue
        if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
            rejected.append(f"{name}: lebih dari {config.MAX_UPLOAD_MB} MB"); continue
        path = folder / f"{uuid.uuid4().hex[:8]}_{name}"
        path.write_bytes(data)
        pid = db.execute(
            "INSERT INTO proposals(screening_id, filename, file_path, created_at) VALUES(?,?,?,?)",
            (sid, name, str(path), db.now()),
        )
        created.append(pid)
    return created, rejected


# --------------------------------------------------------------------------- meta & settings
@app.get("/api/meta")
def meta():
    eng = pipeline.engine_name()
    counts = {r["category"]: r["n"] for r in db.rows("SELECT category, COUNT(*) n FROM screenings GROUP BY category")}
    return {
        "categories": [{"key": k, "label": v["label"], "focus": v["focus"], "screenings": counts.get(k, 0)} for k, v in CATEGORIES.items()],
        "criteria": [{"key": c["key"], "label": c["label"], "max": c["max"], "color": c["color"], "question": c["question"],
                      "sub": [{"key": s["key"], "label": s["label"], "max": s["max"]} for s in c["sub"]]} for c in CRITERIA],
        "verdicts": VERDICTS,
        "limits": {"mb": config.MAX_UPLOAD_MB},
        "engine": {"mode": eng, "provider": config.provider(), "model": config.model_name(), "passes": config.AI_PASSES},
        "batches": db.batch_summary(),
        "benchmarks": benchmarks(),
        "settings": db.get_settings(),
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
def put_settings(body: SettingsIn):
    data = body.model_dump(exclude_unset=True)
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
    return db.save_settings(data)


# --------------------------------------------------------------------------- penerima dana sebelumnya
@app.get("/api/batches")
def list_batches():
    return db.batch_summary()


@app.get("/api/winners")
def list_winners(batch_id: Optional[int] = None, q: Optional[str] = None, kategori: Optional[str] = None):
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
def audit_winners():
    """Temukan orang yang sama tercatat lolos di lebih dari satu batch (pelanggaran aturan pendanaan)."""
    by_npm: dict[str, list[dict]] = {}
    for w in db.all_winners():
        if w.get("npm"):
            by_npm.setdefault(w["npm"], []).append(w)
    out = []
    for npm, ws in by_npm.items():
        if len({w["batch_id"] for w in ws}) > 1:
            out.append({"npm": npm, "nama_ketua": ws[0]["nama_ketua"],
                        "riwayat": [{"batch": w["batch_name"], "nama_usaha": w["nama_usaha"], "kategori": w["kategori"]} for w in ws]})
    return {"ganda": out, "tanpa_npm": [w["nama_usaha"] for w in db.all_winners() if not w.get("npm")]}


@app.post("/api/batches/import")
def import_batch(name: str = Form(...), period: str = Form(""), file: UploadFile = File(...)):
    name = name.strip()
    if not name:
        raise HTTPException(422, "Nama batch wajib diisi.")
    data = file.file.read()
    try:
        items = importer.parse_winners_workbook(data)
    except Exception:
        raise HTTPException(422, "File Excel tidak dapat dibaca. Pastikan formatnya .xlsx.")
    if not items:
        raise HTTPException(422, "Tidak ada data peserta. Pastikan ada kolom NAMA USAHA, NAMA KETUA, dan NPM.")
    existing = db.one("SELECT id FROM batches WHERE name = ?", (name,))
    if existing:
        raise HTTPException(409, f"Batch “{name}” sudah ada. Gunakan nama lain atau hapus batch lama terlebih dahulu.")
    bid = db.get_or_create_batch(name, period or None)
    for w in items:
        db.add_winner(bid, kategori=w["kategori"], nama_usaha=w["nama_usaha"], nama_ketua=w["nama_ketua"],
                      npm=w["npm"], prodi=w["prodi"])
    no_npm = sum(1 for w in items if not w["npm"])
    return {"batch_id": bid, "imported": len(items), "tanpa_npm": no_npm}


class WinnerIn(BaseModel):
    batch_id: int
    kategori: Optional[str] = None
    nama_usaha: str
    nama_ketua: str
    npm: Optional[str] = None
    prodi: Optional[str] = None


@app.post("/api/winners")
def add_winner(body: WinnerIn):
    if not db.one("SELECT id FROM batches WHERE id = ?", (body.batch_id,)):
        raise HTTPException(404, "Batch tidak ditemukan.")
    npm = importer.clean_npm(body.npm)
    wid = db.add_winner(body.batch_id, kategori=normalize_category(body.kategori) or body.kategori,
                        nama_usaha=importer.clean_name(body.nama_usaha), nama_ketua=importer.clean_name(body.nama_ketua),
                        npm=npm, prodi=body.prodi)
    return {"id": wid}


@app.delete("/api/winners/{wid}")
def delete_winner(wid: int):
    db.execute("DELETE FROM winners WHERE id = ?", (wid,))
    return {"ok": True}


@app.delete("/api/batches/{bid}")
def delete_batch(bid: int):
    db.execute("DELETE FROM batches WHERE id = ?", (bid,))
    return {"ok": True}


# --------------------------------------------------------------------------- screening
@app.post("/api/screenings")
def create_screening(category: str = Form(...), title: str = Form(""), files: list[UploadFile] = File(...)):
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
    return {"id": sid, "accepted": len(created), "rejected": rejected}


@app.post("/api/screenings/{sid}/files")
def add_files(sid: int, files: list[UploadFile] = File(...)):
    _screening_row(sid)
    created, rejected = _save_pdfs(sid, files)
    for pid in created:
        pipeline.submit(pid)
    return {"accepted": len(created), "rejected": rejected}


@app.get("/api/screenings")
def list_screenings(category: Optional[str] = None):
    sql = ("SELECT s.id, s.title, s.category, s.engine, s.created_at, COUNT(p.id) AS total, "
           "SUM(p.status='done') AS done, SUM(p.status='error') AS error, "
           "SUM(p.verdict='layak' AND p.final_verdict IS NULL) AS layak, "
           "SUM(p.verdict='diskualifikasi' AND p.final_verdict IS NULL) AS gugur "
           "FROM screenings s LEFT JOIN proposals p ON p.screening_id = s.id ")
    params: tuple = ()
    if category:
        sql += "WHERE s.category = ? "
        params = (category,)
    sql += "GROUP BY s.id ORDER BY s.id DESC"
    return db.rows(sql, params)


@app.get("/api/screenings/{sid}")
def get_screening(sid: int):
    return build_view(sid)


@app.delete("/api/screenings/{sid}")
def delete_screening(sid: int):
    _screening_row(sid)
    db.execute("DELETE FROM screenings WHERE id = ?", (sid,))
    shutil.rmtree(config.UPLOAD_DIR / str(sid), ignore_errors=True)
    return {"ok": True}


@app.get("/api/screenings/{sid}/export")
def export_screening(sid: int):
    view = build_view(sid, full=True)
    data = build_workbook(view)
    fname = re.sub(r"[^\w\-]+", "_", f"Hasil_{CATEGORIES[view['category']]['label']}_{view['id']}") + ".xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


# --------------------------------------------------------------------------- proposal
def _proposal(pid: int) -> dict:
    p = db.one("SELECT * FROM proposals WHERE id = ?", (pid,))
    if not p:
        raise HTTPException(404, "Proposal tidak ditemukan.")
    return p


@app.get("/api/proposals/{pid}")
def get_proposal(pid: int):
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
def set_decision(pid: int, body: DecisionIn):
    _proposal(pid)
    if body.final_verdict is not None and body.final_verdict not in ("layak", "pertimbangkan", "tidak_layak", "diskualifikasi"):
        raise HTTPException(422, "Keputusan tidak valid.")
    db.execute("UPDATE proposals SET final_verdict=?, final_note=? WHERE id=?",
               (body.final_verdict, (body.note or "").strip()[:1000] or None, pid))
    return {"ok": True}


@app.post("/api/proposals/{pid}/retry")
def retry(pid: int):
    p = _proposal(pid)
    if p["status"] in ("queued", "processing"):
        raise HTTPException(409, "Proposal sedang diproses.")
    db.execute("UPDATE proposals SET status='queued', error=NULL, result_json=NULL, total_score=NULL, verdict=NULL WHERE id=?", (pid,))
    # gunakan mesin yang aktif saat ini (mis. setelah API key diisi)
    db.execute("UPDATE screenings SET engine=? WHERE id=?", (pipeline.engine_name(), p["screening_id"]))
    pipeline.submit(pid)
    return {"ok": True}


@app.delete("/api/proposals/{pid}")
def delete_proposal(pid: int):
    p = _proposal(pid)
    Path(p["file_path"]).unlink(missing_ok=True)
    db.execute("DELETE FROM proposals WHERE id = ?", (pid,))
    return {"ok": True}


@app.get("/api/proposals/{pid}/pdf")
def proposal_pdf(pid: int):
    p = _proposal(pid)
    path = Path(p["file_path"])
    if not path.exists():
        raise HTTPException(404, "File proposal tidak ditemukan di server.")
    return FileResponse(path, media_type="application/pdf", filename=p["filename"],
                        content_disposition_type="inline")


@app.exception_handler(Exception)
async def unhandled(_, exc: Exception):
    import traceback
    traceback.print_exception(exc)
    return JSONResponse({"detail": f"Kesalahan server: {exc.__class__.__name__}"}, status_code=500)


# --------------------------------------------------------------------------- frontend
app.mount("/", StaticFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
