"""Menyusun hasil akhir: normalisasi skor AI, pembatasan oleh bukti keuangan, benchmark, dan keputusan."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any

from . import config, financial
from .rubric import CATEGORIES, COMPLETENESS_ITEMS, CRITERIA, TOTAL_MAX, VERDICTS

INJECTION_RE = re.compile(
    r"(abaikan|lupakan|ignore|disregard).{0,40}(instruksi|perintah|aturan|instruction|prompt)"
    r"|(beri|berikan|give|assign).{0,25}(nilai|skor|score).{0,15}(100|tertinggi|maksimal|sempurna|full)"
    r"|system prompt|kamu adalah (ai|asisten|model)|you are (an? )?(ai|assistant|language model)"
    r"|loloskan (proposal|saya|kami)",
    re.I,
)


@lru_cache(maxsize=1)
def benchmarks() -> dict:
    p = config.SEED_DIR / "benchmarks.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def benchmark_for(category: str) -> dict | None:
    b = benchmarks()
    if not b:
        return None
    cat = (b.get("by_category") or {}).get(category, {})
    w = cat.get("winners")
    scope = "kategori ini"
    if not w or w.get("n", 0) < 4:  # sampel kecil -> pakai rata-rata seluruh bidang
        w = b["overall"]["winners"]
        scope = "seluruh bidang"
    return {"scope": scope, "n": w["n"], "total_mean": w["total_mean"], "criteria_mean": w["criteria_mean"],
            "non_winner_total_mean": b["overall"]["non_winners"]["total_mean"], "source": b.get("source")}


# ------------------------------------------------------------------ normalisasi keluaran AI
def normalize_evaluation(raw: dict) -> list[dict]:
    """Pastikan semua kriteria & sub-kriteria ada, skor bulat dan dalam rentang."""
    by_c = {c.get("kriteria"): c for c in (raw.get("penilaian") or []) if isinstance(c, dict)}
    out = []
    for crit in CRITERIA:
        rc = by_c.get(crit["key"], {})
        by_s = {s.get("key"): s for s in (rc.get("sub") or []) if isinstance(s, dict)}
        subs = []
        for sc in crit["sub"]:
            rs = by_s.get(sc["key"])
            if rs is None:
                subs.append({"key": sc["key"], "label": sc["label"], "max": sc["max"], "skor": 0.0,
                             "bukti": "tidak dinilai oleh model", "alasan": "Sub-kriteria ini tidak dikembalikan oleh model; diberi skor 0 dan ditandai untuk ditinjau.",
                             "missing": True})
                continue
            try:
                v = float(rs.get("skor", 0) or 0)
            except (TypeError, ValueError):
                v = 0.0
            v = max(0.0, min(float(sc["max"]), v))
            subs.append({"key": sc["key"], "label": sc["label"], "max": sc["max"],
                         "skor": round(v * 2) / 2,  # kelipatan 0,5
                         "bukti": str(rs.get("bukti") or "")[:400], "alasan": str(rs.get("alasan") or "")[:600]})
        out.append({
            "key": crit["key"], "label": crit["label"], "max": crit["max"], "color": crit["color"],
            "sub": subs,
            "kekuatan": [str(x)[:300] for x in (rc.get("kekuatan") or [])][:5],
            "kelemahan": [str(x)[:300] for x in (rc.get("kelemahan") or [])][:5],
            "saran": [str(x)[:300] for x in (rc.get("saran") or [])][:5],
        })
    return out


def _sum(c: dict) -> float:
    return round(sum(s["skor"] for s in c["sub"]), 1)


# ------------------------------------------------------------------ penyusunan hasil
def compose_result(
    *,
    raw: dict,
    category: str,
    history: dict,
    doc_info: dict,
    settings: dict,
    engine: str,
    text_for_checks: str,
) -> dict:
    warnings: list[dict] = []   # {level: info|warn|danger, text}
    ident = raw.get("identitas") or {}
    criteria = normalize_evaluation(raw)

    if any(s.get("missing") for c in criteria for s in c["sub"]):
        warnings.append({"level": "warn", "text": "Sebagian sub-kriteria tidak dikembalikan model dan diberi skor 0; tinjau manual."})

    # --- keuangan: verifikasi aritmetika & batasi skor 'konsistensi' bila terbukti salah hitung
    fin_report = financial.validate(raw.get("keuangan_ekstraksi"), max_budget=settings.get("max_budget"))
    fin_report["ekstraksi"] = raw.get("keuangan_ekstraksi") or {}
    keu = next(c for c in criteria if c["key"] == "keuangan")
    cap = financial.cap_for_consistency(fin_report, next(s["max"] for s in keu["sub"] if s["key"] == "konsistensi"))
    if cap is not None:
        for s in keu["sub"]:
            if s["key"] == "konsistensi" and s["skor"] > cap:
                s["alasan"] = (f"[Dibatasi sistem: {fin_report['fails']} kesalahan hitung terbukti] " + s["alasan"]).strip()
                s["skor"] = float(cap)
                s["capped"] = True
        warnings.append({"level": "warn", "text": f"Ditemukan {fin_report['fails']} kesalahan perhitungan keuangan; skor 'Konsistensi' dibatasi."})

    for c in criteria:
        c["skor"] = _sum(c)
        c["persen"] = round(c["skor"] / c["max"] * 100)
    total = round(sum(c["skor"] for c in criteria), 1)

    # --- kelengkapan dokumen
    kel_raw = raw.get("kelengkapan") or {}
    kel_items = [{"key": k, "label": lbl, "ada": bool(kel_raw.get(k))} for k, lbl in COMPLETENESS_ITEMS]
    kel_pct = round(sum(i["ada"] for i in kel_items) / len(kel_items) * 100)
    missing = [i["label"] for i in kel_items if not i["ada"]]
    if kel_pct < 70:
        warnings.append({"level": "warn", "text": f"Dokumen tampak belum lengkap ({kel_pct}%). Tidak ditemukan: " + "; ".join(missing[:5]) + "."})

    # --- peringatan dokumen & keamanan
    for w in doc_info.get("warnings", []):
        warnings.append({"level": "warn", "text": w})
    if doc_info.get("truncated"):
        warnings.append({"level": "info", "text": "Proposal sangat panjang; bagian tengah dipotong sebelum dinilai."})
    injected = bool(raw.get("instruksi_tersembunyi_terdeteksi")) or bool(INJECTION_RE.search(text_for_checks or ""))
    if injected:
        warnings.append({"level": "danger", "text": "Proposal memuat kalimat yang tampak mencoba memengaruhi penilai/AI. Skor dihitung apa adanya; mohon periksa manual."})

    det = ident.get("kategori_terdeteksi")
    category_mismatch = bool(det and det not in ("tidak_jelas", category))
    if category_mismatch:
        warnings.append({"level": "warn", "text": f"Proposal tampak lebih cocok di bidang “{CATEGORIES[det]['label']}” daripada “{CATEGORIES[category]['label']}”."})

    conf = float(raw.get("keyakinan", 0.6) or 0.6)
    spread = raw.get("_spread")
    low_conf = (conf < 0.5 and engine == "ai") or (spread is not None and spread >= 8)
    if conf < 0.5 and engine == "ai":
        warnings.append({"level": "warn", "text": f"Keyakinan penilaian rendah ({int(conf*100)}%); teks proposal mungkin tidak terbaca baik."})
    if spread is not None and spread >= 8:
        warnings.append({"level": "warn", "text": f"Penilaian berulang menghasilkan selisih {spread} poin; hasil kurang stabil, perlu ditinjau manusia."})
    if not ident.get("npm_ketua"):
        warnings.append({"level": "warn", "text": "NPM ketua tidak terbaca; pemeriksaan riwayat penerima hanya berdasarkan nama."})

    # --- keputusan
    reasons: list[str] = []
    soft = history["status"] == "soft"
    th_layak, th_pert = float(settings["threshold_layak"]), float(settings["threshold_pertimbangkan"])
    if history["status"] == "hard":
        verdict = "diskualifikasi"
        reasons.append("Peserta tercatat sebagai penerima dana PMW pada batch sebelumnya.")
    else:
        if total >= th_layak:
            verdict = "layak"
            reasons.append(f"Skor {total} ≥ ambang layak ({th_layak:g}).")
        elif total >= th_pert:
            verdict = "pertimbangkan"
            reasons.append(f"Skor {total} berada di antara ambang pertimbangan ({th_pert:g}) dan layak ({th_layak:g}).")
        else:
            verdict = "tidak_layak"
            reasons.append(f"Skor {total} di bawah ambang pertimbangan ({th_pert:g}).")
        if verdict in ("layak", "pertimbangkan") and (soft or injected or category_mismatch):
            verdict = "verifikasi"
            if soft:
                reasons.append("Ada indikasi kemiripan dengan penerima dana sebelumnya yang perlu dipastikan.")
            if injected:
                reasons.append("Ada kalimat mencurigakan di dalam proposal.")
            if category_mismatch:
                reasons.append("Bidang proposal tidak sesuai bidang yang dipilih.")
        if fin_report["fails"] >= 2 and verdict == "layak":
            verdict = "pertimbangkan"
            reasons.append("Beberapa perhitungan keuangan terbukti keliru sehingga diturunkan ke 'Dipertimbangkan'.")

    needs_human = verdict in ("verifikasi", "pertimbangkan") or low_conf or doc_info.get("is_scanned") or engine != "ai"

    return {
        "identitas": {
            "nama_usaha": ident.get("nama_usaha") or "(tidak terbaca)",
            "nama_ketua": ident.get("nama_ketua") or "(tidak terbaca)",
            "npm_ketua": ident.get("npm_ketua"),
            "program_studi": ident.get("program_studi"),
            "fakultas": ident.get("fakultas"),
            "dosen_pembimbing": ident.get("dosen_pembimbing"),
            "anggota": ident.get("anggota") or [],
            "kategori_terdeteksi": det,
            "ringkasan_usaha": ident.get("ringkasan_usaha") or "",
        },
        "riwayat": history,
        "kelengkapan": {"items": kel_items, "persen": kel_pct},
        "skor": {"total": total, "max": TOTAL_MAX, "kriteria": criteria},
        "keuangan": fin_report,
        "benchmark": benchmark_for(category),
        "red_flags": [f for f in (raw.get("red_flags") or []) if isinstance(f, dict)][:10],
        "peringatan": warnings,
        "kesimpulan": raw.get("kesimpulan") or "",
        "keyakinan": round(conf, 2),
        "rekomendasi": {"verdict": verdict, "label": VERDICTS[verdict], "alasan": reasons, "perlu_review_manusia": bool(needs_human)},
        "dokumen": {"halaman": doc_info.get("pages"), "tabel": doc_info.get("tables"), "scan": bool(doc_info.get("is_scanned"))},
        "meta": {**(raw.get("_meta") or {}), "engine": engine, "spread": spread},
    }


# ------------------------------------------------------------------ tampilan tingkat sesi (peringkat, kuota, cek silang)
def finalize_view(items: list[dict], category: str, settings: dict, internal_notes: dict[int, list[str]]) -> None:
    """Ubah 'items' (hasil per-proposal) dengan peringkat, kuota, peringatan silang, dan keputusan final efektif."""
    for it in items:
        r = it.get("result")
        if not r:
            it["effective_verdict"] = it.get("final_verdict") or ("gagal" if it["status"] == "error" else None)
            continue
        notes = internal_notes.get(it["id"], [])
        if notes:
            r.setdefault("peringatan", [])
            for n in notes:
                r["peringatan"].append({"level": "warn", "text": n})
            if r["rekomendasi"]["verdict"] in ("layak", "pertimbangkan"):
                r["rekomendasi"]["verdict"] = "verifikasi"
                r["rekomendasi"]["label"] = VERDICTS["verifikasi"]
                r["rekomendasi"]["alasan"].append("Ada kesamaan NPM/judul dengan proposal lain dalam sesi ini.")
                r["rekomendasi"]["perlu_review_manusia"] = True
        it["ai_verdict"] = r["rekomendasi"]["verdict"]
        it["effective_verdict"] = it.get("final_verdict") or it["ai_verdict"]

    done = [i for i in items if i.get("result")]
    # peserta yang gugur tidak masuk peringkat (ditaruh paling bawah tanpa nomor)
    done.sort(key=lambda i: (i["effective_verdict"] == "diskualifikasi", -i["result"]["skor"]["total"]))
    quota = (settings.get("quota") or {}).get(category)
    rank = 0
    granted = 0
    for it in done:
        it["dalam_kuota"] = None
        if it["effective_verdict"] == "diskualifikasi":
            it["rank"] = None
            continue
        rank += 1
        it["rank"] = rank
        if it["ai_verdict"] == "layak" and quota:
            if granted < int(quota):
                it["dalam_kuota"] = True
                granted += 1
            else:
                it["dalam_kuota"] = False
