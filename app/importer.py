"""Impor daftar peserta lolos dari Excel UPAPKK.

Hanya kolom yang dibutuhkan untuk pengecekan (kategori, nama usaha, nama ketua, NPM, prodi) yang dibaca.
Kolom sensitif (NIK, NPWP, nomor rekening, no HP) sengaja TIDAK diimpor.
"""
from __future__ import annotations

import io
import re
from typing import BinaryIO

import openpyxl

from .rubric import normalize_category

HEADER_ALIASES = {
    "kategori": ["kategori", "bidang"],
    "nama_usaha": ["nama usaha", "judul usaha", "nama bisnis"],
    "nama_ketua": ["nama ketua", "ketua", "nama ketua tim"],
    "npm": ["npm", "nim"],
    "prodi": ["program studi", "prodi"],
}


def clean_npm(value) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if re.fullmatch(r"\d+\.0", s):
        s = s[:-2]
    digits = re.sub(r"\D", "", s)
    return digits or None


def clean_name(value) -> str:
    return " ".join(str(value or "").replace("\xa0", " ").split())


def _norm_header(v) -> str:
    return " ".join(str(v or "").replace("\n", " ").replace("\xa0", " ").lower().split())


def _find_header(ws) -> tuple[int, dict[str, int]] | None:
    for r_idx, row in enumerate(ws.iter_rows(min_row=1, max_row=15, values_only=True), start=1):
        headers = [_norm_header(c) for c in row]
        mapping: dict[str, int] = {}
        for field, names in HEADER_ALIASES.items():
            for i, h in enumerate(headers):
                if h in names:
                    mapping.setdefault(field, i)
                    break
        if {"nama_usaha", "nama_ketua", "npm"} <= set(mapping):
            return r_idx, mapping
    return None


def parse_winners_workbook(data: bytes | BinaryIO) -> list[dict]:
    """Kembalikan daftar peserta lolos dari file Excel (format apa pun yang punya kolom wajib)."""
    stream = io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else data
    wb = openpyxl.load_workbook(stream, data_only=True)
    best: list[dict] = []
    best_key = (False, -1)
    for ws in wb.worksheets:
        found = _find_header(ws)
        if not found:
            continue
        header_row, m = found
        items: list[dict] = []
        kategori = None
        for row in ws.iter_rows(min_row=header_row + 1, values_only=True):
            def cell(field):
                i = m.get(field)
                return row[i] if i is not None and i < len(row) else None

            kat_raw = cell("kategori")
            if kat_raw:
                kategori = normalize_category(kat_raw) or kategori
            usaha, ketua = clean_name(cell("nama_usaha")), clean_name(cell("nama_ketua"))
            if not usaha or not ketua:
                continue
            items.append(
                {
                    "kategori": kategori,
                    "nama_usaha": usaha,
                    "nama_ketua": ketua,
                    "npm": clean_npm(cell("npm")),
                    "prodi": clean_name(cell("prodi")) or None,
                }
            )
        # Utamakan sheet yang punya kolom kategori (= daftar final lolos), baru yang datanya terbanyak.
        key = ("kategori" in m, len(items))
        if key > best_key:
            best, best_key = items, key
    return best
