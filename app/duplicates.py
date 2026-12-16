"""Pengecekan kelayakan administratif: apakah peserta pernah lolos pendanaan di batch sebelumnya?

Aturan ini DETERMINISTIK (tanpa AI) agar hasilnya konsisten dan bisa diaudit:

* HARD  -> NPM peserta (ketua/anggota) sama dengan NPM penerima dana batch sebelumnya  => gugur otomatis.
* SOFT  -> nama orang sangat mirip/sama tanpa bukti NPM, atau judul/ide usaha sangat mirip => perlu verifikasi manusia.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable

from rapidfuzz import fuzz

NPM_RE = re.compile(r"(?<!\d)(\d{11})(?!\d)")
NPM_LABELED_RE = re.compile(r"(?:npm|nim)\s*[:\-–]?\s*((?:\d[\s\.\-]?){10,14})", re.I)
CONTEXT_WORDS = re.compile(r"npm|nim|ketua|anggota|nama|mahasiswa|tim|prodi|program studi", re.I)

STOP_TITLE = set(
    "dan atau yang untuk dengan dari di ke pada sebagai berbasis inovasi produk usaha bisnis the of "
    "a an in on for to by solusi platform pemanfaatan menggunakan serta bagi dalam sebuah menjadi ramah".split()
)


def normalize_name(name: str | None) -> str:
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    s = s.lower()
    s = re.sub(r"\b(s\.?\s?(kom|t|e|p|h|sos|ak|ab|si)|m\.?\s?(kom|m|t|si|sc|ak|ab)|dr|ir|prof|ph\.?d)\b\.?", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())


def clean_npm(value: str | None) -> str | None:
    if not value:
        return None
    d = re.sub(r"\D", "", str(value))
    return d or None


def is_plausible_npm(d: str) -> bool:
    """NPM UPN 'Veteran' Jatim: 11 digit, diawali angkatan (mis. 21..25)."""
    return len(d) == 11 and 17 <= int(d[:2]) <= 28


def find_npms_in_text(text: str) -> list[dict]:
    """Semua kandidat NPM di teks proposal beserta konteks sekitar (untuk bukti)."""
    found: dict[str, dict] = {}
    for m in NPM_LABELED_RE.finditer(text):
        d = re.sub(r"\D", "", m.group(1))
        if is_plausible_npm(d):
            found.setdefault(d, {"npm": d, "labeled": True, "context": _ctx(text, m.start(), m.end())})
    for m in NPM_RE.finditer(text):
        d = m.group(1)
        if not is_plausible_npm(d) or d in found:
            continue
        ctx = _ctx(text, m.start(), m.end())
        near = text[max(0, m.start() - 80): m.end() + 20]
        found[d] = {"npm": d, "labeled": bool(CONTEXT_WORDS.search(near)), "context": ctx}
    return list(found.values())


def _ctx(text: str, a: int, b: int, w: int = 60) -> str:
    return " ".join(text[max(0, a - w): b + w].split())


def _title_tokens(title: str) -> set[str]:
    t = normalize_name(title)
    return {w for w in t.split() if len(w) > 2 and w not in STOP_TITLE}


def brand_of(title: str) -> str:
    """Bagian merek dari judul, mis. 'COCOLEAF: Produk Pembersih ...' -> 'cocoleaf'."""
    head = re.split(r"[:\-–—|(]", title or "", maxsplit=1)[0]
    return normalize_name(head)


def _winner_view(w: dict) -> dict:
    return {
        "nama_usaha": w["nama_usaha"],
        "nama_ketua": w["nama_ketua"],
        "npm": w.get("npm"),
        "batch": w.get("batch_name"),
        "kategori": w.get("kategori"),
    }


def check_history(
    *,
    text: str,
    extracted: dict,
    winners: list[dict],
    name_threshold: int = 90,
    title_threshold: int = 78,
) -> dict:
    """Bandingkan proposal dengan daftar penerima dana sebelumnya."""
    matches: list[dict] = []
    seen: set[tuple] = set()

    def add(level, mtype, role, w, reason, evidence="", score=100):
        key = (level, mtype, w["id"] if "id" in w else w["npm"], role)
        if key in seen:
            return
        seen.add(key)
        matches.append(
            {"level": level, "type": mtype, "role": role, "winner": _winner_view(w),
             "reason": reason, "evidence": evidence, "score": score}
        )

    by_npm: dict[str, list[dict]] = {}
    for w in winners:
        if w.get("npm"):
            by_npm.setdefault(w["npm"], []).append(w)

    ketua_npm = clean_npm(extracted.get("npm_ketua"))
    member_npms = {clean_npm(a.get("npm")): a for a in extracted.get("anggota", []) if clean_npm(a.get("npm"))}

    # 1) NPM -- bukti terkuat
    candidates = {c["npm"]: c for c in find_npms_in_text(text)}
    if ketua_npm:
        candidates.setdefault(ketua_npm, {"npm": ketua_npm, "labeled": True, "context": "NPM ketua (hasil ekstraksi)"})
    for m in member_npms:
        candidates.setdefault(m, {"npm": m, "labeled": True, "context": "NPM anggota (hasil ekstraksi)"})

    for npm, info in candidates.items():
        for w in by_npm.get(npm, []):
            if npm == ketua_npm:
                role = "ketua"
            elif npm in member_npms:
                role = "anggota"
            else:
                role = "tercantum di proposal"
            hard = role in ("ketua", "anggota") or info.get("labeled")
            reason = (
                f"NPM {npm} ({role}) tercatat sebagai penerima dana {w.get('batch_name')} "
                f"melalui usaha “{w['nama_usaha']}” atas nama {w['nama_ketua']}."
            )
            add("hard" if hard else "soft", "npm", role, w, reason, info.get("context", ""))

    # 2) Nama orang (ketua + anggota + nama penerima yang muncul utuh di teks)
    people = []
    if extracted.get("nama_ketua"):
        people.append(("ketua", extracted["nama_ketua"]))
    for a in extracted.get("anggota", []):
        if a.get("nama"):
            people.append(("anggota", a["nama"]))
    norm_text = " " + normalize_name(text) + " "
    for w in winners:
        wn = normalize_name(w["nama_ketua"])
        if not wn:
            continue
        # a) nama diekstrak vs penerima
        for role, pname in people:
            pn = normalize_name(pname)
            if not pn or len(pn.split()) < 2:
                continue
            score = max(fuzz.token_sort_ratio(pn, wn), fuzz.token_set_ratio(pn, wn) - 5)
            if score >= name_threshold and not _already_npm_matched(matches, w, role):
                same_npm = ketua_npm and w.get("npm") == ketua_npm
                if same_npm:
                    continue
                npm_conflict = (
                    role == "ketua" and ketua_npm and w.get("npm") and ketua_npm != w["npm"]
                )
                reason = (
                    f"Nama {role} “{pname}” sangat mirip dengan penerima dana {w.get('batch_name')} "
                    f"“{w['nama_ketua']}” (kemiripan {int(score)}%)."
                )
                if npm_conflict:
                    reason += f" NPM berbeda ({ketua_npm} vs {w['npm']}): kemungkinan orang berbeda bernama mirip, mohon verifikasi."
                add("soft", "nama", role, w, reason, score=int(score))
        # b) nama penerima muncul utuh di dokumen (mis. disebut sebagai anggota)
        if len(wn.split()) >= 2 and len(wn) >= 8 and f" {wn} " in norm_text:
            if not any(m["winner"]["npm"] == w.get("npm") and m["type"] in ("npm", "nama") for m in matches):
                add(
                    "soft", "nama", "tercantum di proposal", w,
                    f"Nama “{w['nama_ketua']}” (penerima dana {w.get('batch_name')}) tertulis di dalam proposal.",
                    score=100,
                )

    # 3) Kemiripan judul/ide usaha
    title = extracted.get("nama_usaha") or ""
    if title:
        tt, tb = _title_tokens(title), brand_of(title)
        for w in winners:
            wt, wb = _title_tokens(w["nama_usaha"]), brand_of(w["nama_usaha"])
            score = fuzz.token_sort_ratio(normalize_name(title), normalize_name(w["nama_usaha"]))
            brand_same = len(tb) >= 4 and tb == wb
            shared = tt & wt
            jacc = len(shared) / max(len(tt | wt), 1)
            overlap = len(shared) / max(min(len(tt), len(wt)), 1)  # berapa % kata kunci judul terpendek yang sama
            if brand_same or score >= title_threshold or (overlap >= 0.5 and len(shared) >= 3):
                add(
                    "soft", "usaha", "ide usaha", w,
                    f"Judul/ide usaha mirip dengan “{w['nama_usaha']}” ({w.get('batch_name')}); "
                    f"kata kunci sama: {', '.join(sorted(shared)[:6]) or '-'}. Periksa apakah ini pengembangan ide yang sama.",
                    score=int(max(score, overlap * 100)),
                )

    status = "hard" if any(m["level"] == "hard" for m in matches) else ("soft" if matches else "clear")
    matches.sort(key=lambda m: (m["level"] != "hard", -m["score"]))
    return {"status": status, "matches": matches}


def _already_npm_matched(matches: list[dict], w: dict, role: str) -> bool:
    return any(m["type"] == "npm" and m["winner"]["npm"] == w.get("npm") for m in matches)


def find_internal_duplicates(items: Iterable[dict]) -> dict[int, list[str]]:
    """Cari NPM/judul yang sama antar proposal dalam satu sesi screening (kirim ganda / satu orang di dua usaha)."""
    items = list(items)
    notes: dict[int, list[str]] = {}
    by_npm: dict[str, list[dict]] = {}
    for it in items:
        ids = set()
        if it.get("npm_ketua"):
            ids.add(clean_npm(it["npm_ketua"]))
        for a in it.get("anggota", []):
            if a.get("npm"):
                ids.add(clean_npm(a["npm"]))
        for i in ids:
            by_npm.setdefault(i, []).append(it)
    for npm, group in by_npm.items():
        if len({g["id"] for g in group}) > 1:
            for g in group:
                others = ", ".join(f"“{o['nama_usaha'] or o['filename']}”" for o in group if o["id"] != g["id"])
                notes.setdefault(g["id"], []).append(
                    f"NPM {npm} juga muncul di proposal lain pada sesi ini: {others}."
                )
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if a.get("nama_usaha") and b.get("nama_usaha"):
                if fuzz.token_sort_ratio(normalize_name(a["nama_usaha"]), normalize_name(b["nama_usaha"])) >= 90:
                    notes.setdefault(a["id"], []).append(f"Judul sangat mirip dengan proposal lain: “{b['nama_usaha']}”.")
                    notes.setdefault(b["id"], []).append(f"Judul sangat mirip dengan proposal lain: “{a['nama_usaha']}”.")
    return notes
