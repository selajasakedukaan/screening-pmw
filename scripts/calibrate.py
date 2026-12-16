"""Uji kalibrasi: bandingkan nilai AI dengan nilai reviewer manusia pada proposal lama.

Siapkan folder berisi PDF proposal lama + file labels.csv dengan kolom:  file,kategori,nilai_manusia
(kategori: makanan_minuman | jasa_perdagangan | teknologi_inovatif | industri_kreatif | industri_budidaya)

    python scripts/calibrate.py folder_proposal_lama/

Keluaran: selisih rata-rata (MAE), korelasi, dan apakah urutan peringkat AI mirip dengan manusia.
Gunakan 15-30 proposal (campuran lolos & tidak lolos) SEBELUM memercayai AI untuk batch baru.
"""
import csv
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import config, heuristic  # noqa: E402
from app.pipeline import get_evaluator  # noqa: E402
from app.pdf_extract import extract_pdf, truncate_middle  # noqa: E402
from app.scoring import normalize_evaluation  # noqa: E402


def rank_corr(a, b):
    def ranks(x):
        order = sorted(range(len(x)), key=lambda i: x[i])
        r = [0] * len(x)
        for pos, i in enumerate(order):
            r[i] = pos
        return r
    ra, rb = ranks(a), ranks(b)
    n = len(a)
    return 1 - 6 * sum((x - y) ** 2 for x, y in zip(ra, rb)) / (n * (n * n - 1)) if n > 2 else float("nan")


def main(folder):
    folder = Path(folder)
    use_ai = config.ai_enabled()
    ev = get_evaluator() if use_ai else None
    print("Mesin:", f"AI {config.provider()} / {config.model_name()}" if use_ai else "heuristik (isi GEMINI_API_KEY untuk uji sebenarnya)")
    human, ai = [], []
    for row in csv.DictReader(open(folder / "labels.csv", encoding="utf-8")):
        doc = extract_pdf(folder / row["file"])
        text, _ = truncate_middle(doc.text, config.MAX_PROPOSAL_CHARS)
        raw = (ev.evaluate(text=text, pdf_bytes=None, filename=row["file"], category=row["kategori"])
               if use_ai else heuristic.evaluate(text=text, filename=row["file"], category=row["kategori"]))
        total = sum(s["skor"] for c in normalize_evaluation(raw) for s in c["sub"])
        human.append(float(row["nilai_manusia"])); ai.append(total)
        print(f"{row['file'][:50]:50} manusia {float(row['nilai_manusia']):5.1f}  AI {total:5.1f}  selisih {total - float(row['nilai_manusia']):+5.1f}")
    err = [a - h for a, h in zip(ai, human)]
    print(f"\nMAE {st.mean(abs(e) for e in err):.1f} poin | bias rata-rata {st.mean(err):+.1f} | korelasi peringkat {rank_corr(ai, human):.2f}")
    print("Target sehat: MAE ≤ 7 poin dan korelasi peringkat ≥ 0,7. Bila bias besar, sesuaikan ambang di menu Pengaturan.")


if __name__ == "__main__":
    main(sys.argv[1])
