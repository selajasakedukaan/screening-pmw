"""Bangun seed daftar peserta lolos (batch 1 & 2) + benchmark skor dari Excel UPAPKK.

Pemakaian:
    python scripts/seed_from_excel.py <folder_berisi_xlsx>

Hasil: app/seed/winners_seed.json dan app/seed/benchmarks.json
"""
from __future__ import annotations

import json
import re
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.importer import clean_name, clean_npm, parse_winners_workbook  # noqa: E402
from app.rubric import normalize_category  # noqa: E402

SEED = ROOT / "app" / "seed"


def find(folder: Path, pattern: str) -> Path:
    hits = [p for p in folder.rglob("*.xlsx") if re.search(pattern, p.name, re.I) and not p.name.startswith("~$")]
    if not hits:
        raise SystemExit(f"File dengan pola '{pattern}' tidak ditemukan di {folder}")
    return hits[0]


def batch2_scores(path: Path, winner_npms: set[str]):
    """Baca nilai per-kriteria batch 2 (2 reviewer) untuk membuat benchmark."""
    wb = openpyxl.load_workbook(path, data_only=True)
    out = []
    for ws in wb.worksheets:
        if ws.title == "Final" or ws.title.upper().startswith(("PAK", "BU ")):
            continue
        cat = normalize_category(ws.title)
        if not cat:
            continue
        for r in ws.iter_rows(min_row=3, values_only=True):
            if not (r[1] and r[3] and isinstance(r[8], (int, float)) and isinstance(r[22], (int, float))):
                continue
            crit = [(a + b) / 2 for a, b in zip(r[8:13], r[15:20])]
            out.append({"cat": cat, "npm": clean_npm(r[3]), "crit": crit, "total": float(r[22]),
                        "gap": abs((r[13] or 0) - (r[20] or 0))})
    return out


def main(folder: str):
    folder = Path(folder)
    b1 = find(folder, r"Data Lolos.*batch 1")
    b2 = find(folder, r"LENGKAP Data Diri.*Batch 2")
    b2_scores = find(folder, r"Penilaian PMW 2025 Batch 2")

    w1 = parse_winners_workbook(b1.read_bytes())
    w2 = parse_winners_workbook(b2.read_bytes())
    seed = {
        "batches": [
            {"name": "PMW 2025 Batch 1", "period": "Juni 2025", "winners": w1},
            {"name": "PMW 2025 Batch 2", "period": "September 2025", "winners": w2},
        ]
    }
    SEED.mkdir(parents=True, exist_ok=True)
    (SEED / "winners_seed.json").write_text(json.dumps(seed, ensure_ascii=False, indent=1), encoding="utf-8")
    print("batch1:", len(w1), "batch2:", len(w2))

    # ---- benchmark dari batch 2 (satu-satunya batch dengan nilai 2 reviewer per-kriteria)
    win_npms = {w["npm"] for w in w2}
    rows = batch2_scores(b2_scores, win_npms)
    keys = ["deskripsi", "produk", "pasar", "keuangan", "pengembangan"]
    def agg(sel):
        if not sel:
            return None
        return {
            "n": len(sel),
            "total_mean": round(st.mean(x["total"] for x in sel), 1),
            "total_min": min(x["total"] for x in sel),
            "total_max": max(x["total"] for x in sel),
            "criteria_mean": {k: round(st.mean(x["crit"][i] for x in sel), 1) for i, k in enumerate(keys)},
        }
    bench = {"source": "Penilaian PMW 2025 Batch 2 (rata-rata 2 reviewer)", "overall": {}, "by_category": {}}
    wins = [x for x in rows if x["npm"] in win_npms]
    non = [x for x in rows if x["npm"] not in win_npms]
    bench["overall"] = {"winners": agg(wins), "non_winners": agg(non),
                        "reviewer_gap_mean": round(st.mean(x["gap"] for x in rows), 1)}
    by = defaultdict(list)
    for x in rows:
        by[x["cat"]].append(x)
    for cat, xs in by.items():
        bench["by_category"][cat] = {
            "winners": agg([x for x in xs if x["npm"] in win_npms]),
            "non_winners": agg([x for x in xs if x["npm"] not in win_npms]),
        }
    (SEED / "benchmarks.json").write_text(json.dumps(bench, ensure_ascii=False, indent=1), encoding="utf-8")
    print("benchmark rows:", len(rows), "winners:", len(wins))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/home/claude/data")
