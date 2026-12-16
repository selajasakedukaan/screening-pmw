"""Ekstraksi teks dari PDF proposal.

Menggunakan pdfplumber (lebih baik untuk tabel RAB/keuangan) dengan cadangan pypdf.
PDF hasil scan (hampir tanpa teks) ditandai agar bisa dikirim ke AI sebagai dokumen utuh.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ExtractedDoc:
    text: str = ""
    pages: int = 0
    chars_per_page: float = 0.0
    is_scanned: bool = False
    table_count: int = 0
    warnings: list[str] = field(default_factory=list)


def _clean(text: str) -> str:
    text = text.replace("\x00", " ").replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _table_to_text(table: list[list[str | None]]) -> str:
    lines = []
    for row in table:
        cells = [" ".join(str(c or "").split()) for c in row]
        if any(cells):
            lines.append(" | ".join(cells))
    return "\n".join(lines)


def extract_pdf(path: str | Path) -> ExtractedDoc:
    path = Path(path)
    doc = ExtractedDoc()
    parts: list[str] = []
    try:
        import pdfplumber

        with pdfplumber.open(str(path)) as pdf:
            doc.pages = len(pdf.pages)
            for i, page in enumerate(pdf.pages, start=1):
                try:
                    body = page.extract_text() or ""
                except Exception:  # halaman rusak: lanjutkan
                    body = ""
                tables_txt = []
                try:
                    for t in page.extract_tables() or []:
                        tt = _table_to_text(t)
                        if tt:
                            tables_txt.append(tt)
                            doc.table_count += 1
                except Exception:
                    pass
                chunk = f"[Halaman {i}]\n{body}"
                if tables_txt:
                    chunk += "\n[Tabel pada halaman ini]\n" + "\n---\n".join(tables_txt)
                parts.append(chunk)
    except Exception as exc:  # pdfplumber gagal -> pypdf
        doc.warnings.append(f"pdfplumber gagal ({exc.__class__.__name__}); memakai pypdf.")
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            doc.pages = len(reader.pages)
            parts = [f"[Halaman {i}]\n{(p.extract_text() or '')}" for i, p in enumerate(reader.pages, 1)]
        except Exception as exc2:
            doc.warnings.append(f"PDF tidak dapat dibaca: {exc2.__class__.__name__}")
            return doc

    doc.text = _clean("\n\n".join(parts))
    # hitung karakter bermakna (tanpa penanda halaman)
    meaningful = re.sub(r"\[Halaman \d+\]|\[Tabel pada halaman ini\]", "", doc.text)
    meaningful = re.sub(r"\s+", "", meaningful)
    doc.chars_per_page = len(meaningful) / max(doc.pages, 1)
    if doc.pages and doc.chars_per_page < 200:
        doc.is_scanned = True
        doc.warnings.append(
            "PDF tampaknya hasil scan/gambar (teks sangat sedikit). Pembacaan teks kurang andal; "
            "disarankan verifikasi manual."
        )
    return doc


def truncate_middle(text: str, limit: int) -> tuple[str, bool]:
    """Potong bagian tengah jika terlalu panjang (awal = profil, akhir = keuangan/lampiran)."""
    if len(text) <= limit:
        return text, False
    head = int(limit * 0.6)
    tail = limit - head
    return text[:head] + "\n\n[... bagian tengah dipotong karena terlalu panjang ...]\n\n" + text[-tail:], True
