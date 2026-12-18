"""Ekspor hasil screening ke Excel (format kolom mengikuti lembar penilaian UPAPKK)."""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .rubric import CATEGORIES, CRITERIA, VERDICTS

HEAD_FILL = PatternFill("solid", fgColor="16213A")
HEAD_FONT = Font(bold=True, color="FFFFFF")
THIN = Side(style="thin", color="D5D8DE")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
FILLS = {
    "layak": "D9F0E6", "pertimbangkan": "FBEFCF", "tidak_layak": "ECEEF1",
    "diskualifikasi": "F7D9D3", "verifikasi": "FBE3C7", "gagal": "ECEEF1",
}


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_cell(val):
    """Cegah Excel/CSV Formula Injection (OWASP A03) pada sel bertipe teks."""
    if isinstance(val, str) and val and val[0] in _FORMULA_PREFIXES:
        return "'" + val
    return val


def _append_safe(ws, values: list) -> None:
    ws.append([_safe_cell(v) for v in values])


def _header(ws, row: int, labels: list[str]) -> None:
    for i, lbl in enumerate(labels, start=1):
        c = ws.cell(row=row, column=i, value=lbl)
        c.fill, c.font, c.border = HEAD_FILL, HEAD_FONT, BORDER
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 34


def _widths(ws, widths: list[int]) -> None:
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def build_workbook(view: dict) -> bytes:
    cat_label = CATEGORIES[view["category"]]["label"]
    items = view["items"]
    wb = Workbook()

    # ---- Sheet 1: peringkat
    ws = wb.active
    ws.title = "Hasil Screening"
    ws["A1"] = f"HASIL SCREENING PROPOSAL PMW — {cat_label.upper()}"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = _safe_cell(f"{view['title']}  |  dibuat {view['created_at']}  |  mesin: {'AI' if view['engine']=='ai' else 'Heuristik (demo)'}")
    ws["A3"] = "Catatan: rekomendasi AI adalah alat bantu; keputusan akhir ada pada panitia UPAPKK."
    ws["A3"].font = Font(italic=True, color="666666")
    labels = ["PERINGKAT", "NAMA USAHA", "NAMA KETUA", "NPM", "PRODI"] + [
        f"{c['label']} ({c['max']})" for c in CRITERIA
    ] + ["TOTAL (100)", "REKOMENDASI AI", "KEPUTUSAN FINAL UPA", "CATATAN UPA", "PERINGATAN UTAMA", "FILE"]
    _header(ws, 5, labels)
    r = 6
    for it in sorted(items, key=lambda x: (x.get("rank") or 9999)):
        res = it.get("result")
        if not res:
            _append_safe(ws, [None, it["filename"], "-", "-", "-"] + [None] * 5 + [None, "Gagal diproses", None, None, it.get("error"), it["filename"]])
        else:
            idn = res["identitas"]
            crit = {c["key"]: c["skor"] for c in res["skor"]["kriteria"]}
            warn = "; ".join(w["text"] for w in res["peringatan"] if w["level"] in ("danger", "warn"))[:400]
            final = VERDICTS.get(it.get("final_verdict") or "", "") if it.get("final_verdict") else "(mengikuti AI)"
            _append_safe(ws, [
                it.get("rank"), idn["nama_usaha"], idn["nama_ketua"], idn.get("npm_ketua"), idn.get("program_studi"),
                *[crit[c["key"]] for c in CRITERIA], res["skor"]["total"],
                res["rekomendasi"]["label"], final, it.get("final_note"), warn, it["filename"],
            ])
            fill = PatternFill("solid", fgColor=FILLS.get(it.get("effective_verdict") or "", "FFFFFF"))
            for col in (12, 13):
                ws.cell(row=r, column=col).fill = fill
        for c in range(1, len(labels) + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        r += 1
    _widths(ws, [10, 44, 28, 15, 20, 12, 12, 12, 12, 14, 12, 20, 22, 28, 50, 34])
    ws.freeze_panes = "C6"

    # ---- Sheet 2: pemeriksaan riwayat
    h = wb.create_sheet("Pemeriksaan Riwayat")
    _header(h, 1, ["NAMA USAHA PELAMAR", "KETUA", "TINGKAT", "JENIS", "PERAN", "COCOK DENGAN (BATCH)", "USAHA TERDAHULU", "PENJELASAN"])
    for it in items:
        res = it.get("result")
        if not res:
            continue
        ms = res["riwayat"]["matches"]
        if not ms:
            _append_safe(h, [res["identitas"]["nama_usaha"], res["identitas"]["nama_ketua"], "BERSIH", "-", "-", "-", "-", "Tidak ditemukan kecocokan dengan penerima dana sebelumnya."])
        for m in ms:
            _append_safe(h, [res["identitas"]["nama_usaha"], res["identitas"]["nama_ketua"],
                      "GUGUR" if m["level"] == "hard" else "VERIFIKASI", m["type"], m["role"],
                      f"{m['winner']['nama_ketua']} ({m['winner']['batch']})", m["winner"]["nama_usaha"], m["reason"]])
    _widths(h, [38, 26, 13, 10, 20, 40, 44, 90])
    for row in h.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(vertical="top", wrap_text=True)

    # ---- Sheet 3: detail skor
    d = wb.create_sheet("Detail Skor")
    _header(d, 1, ["NAMA USAHA", "KRITERIA", "SUB-KRITERIA", "SKOR", "MAKS", "BUKTI DI PROPOSAL", "ALASAN"])
    for it in items:
        res = it.get("result")
        if not res:
            continue
        for c in res["skor"]["kriteria"]:
            for s in c["sub"]:
                _append_safe(d, [res["identitas"]["nama_usaha"], c["label"], s["label"], s["skor"], s["max"], s["bukti"], s["alasan"]])
    _widths(d, [38, 20, 48, 8, 8, 60, 80])
    for row in d.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(vertical="top", wrap_text=True)

    # ---- Sheet 4: keuangan
    f = wb.create_sheet("Verifikasi Keuangan")
    _header(f, 1, ["NAMA USAHA", "PEMERIKSAAN", "STATUS", "RINCIAN"])
    for it in items:
        res = it.get("result")
        if not res:
            continue
        for c in res["keuangan"]["checks"]:
            _append_safe(f, [res["identitas"]["nama_usaha"], c["label"], {"ok": "SESUAI", "fail": "SALAH", "warn": "PERHATIAN", "na": "TIDAK ADA DATA"}[c["status"]], c["detail"]])
    _widths(f, [38, 32, 16, 110])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
