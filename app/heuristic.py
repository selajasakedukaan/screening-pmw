"""Mesin penilai cadangan berbasis aturan/kata kunci (TANPA AI).

Dipakai hanya untuk demo & uji coba saat ANTHROPIC_API_KEY belum diisi. Kualitas penilaiannya jauh di bawah AI
(tidak memahami makna), sehingga setiap hasilnya diberi label "Mode Heuristik" dan tidak boleh dipakai sebagai
dasar keputusan pendanaan.
"""
from __future__ import annotations

import re

from .duplicates import find_npms_in_text
from .rubric import CATEGORIES, COMPLETENESS_ITEMS, CRITERIA

NUM_RE = re.compile(r"(?<![\w.])(?:rp\.?\s*)?(\d{1,3}(?:[.,]\d{3})+|\d+)(?![\w])", re.I)

KEYWORDS = {
    # sub_key: (kata kunci, jumlah pemicu penuh)
    "orisinalitas": (r"inovasi|unik|pertama|baru|berbeda|orisinal|kreatif|belum ada|terobosan|limbah|ramah lingkungan|berbasis", 5),
    "masalah_solusi": (r"masalah|permasalahan|kendala|solusi|latar belakang|kebutuhan|pain point", 4),
    "profil_tim": (r"visi|misi|tim|struktur organisasi|pembagian tugas|pengalaman|anggota|ketua|divisi", 5),
    "dampak": (r"dampak|sosial|lingkungan|berkelanjutan|lapangan kerja|memberdayakan|ekonomi sirkular|sdgs", 3),
    "keunikan": (r"keunggulan|fitur|inovasi|varian|unik|formula|teknologi|desain|bahan", 5),
    "nilai_diferensiasi": (r"dibandingkan|pesaing|keunggulan|nilai tambah|manfaat|diferensiasi|usp|lebih", 4),
    "kesiapan": (r"prototipe|prototype|uji coba|produksi|bahan baku|pirt|halal|bpom|hki|sop|supplier|pemasok|alur", 5),
    "visual_branding": (r"logo|kemasan|packaging|brand|merek|foto|desain kemasan|label", 3),
    "ukuran_pasar": (r"target pasar|segmen|segmentasi|tam|sam|som|populasi|jumlah penduduk|mahasiswa|pasar potensial|demografi", 5),
    "kompetitor": (r"kompetitor|pesaing|competitor|swot|analisis persaingan", 3),
    "strategi_pemasaran": (r"pemasaran|promosi|instagram|tiktok|marketplace|shopee|media sosial|4p|harga|distribusi|saluran", 5),
    "validasi": (r"survei|survey|kuesioner|responden|pre-?order|testimoni|uji pasar|terjual|penjualan awal|feedback", 3),
    "rab": (r"rab|rencana anggaran|anggaran biaya|total biaya|harga satuan", 4),
    "konsistensi": (r"total|jumlah|subtotal|pendapatan|biaya", 4),
    "kelayakan": (r"hpp|harga pokok|bep|break even|laba|rugi|arus kas|margin|payback|roi", 4),
    "dana_hibah": (r"dana hibah|modal sendiri|dana pmw|bantuan|modal awal|investasi", 2),
    "roadmap": (r"rencana pengembangan|target|bulan ke|tahun ke|tahap|roadmap|milestone|jangka (pendek|panjang)", 4),
    "skalabilitas": (r"ekspansi|skala|kemitraan|mitra|cabang|franchise|waralaba|kapasitas|diversifikasi", 3),
    "keberlanjutan": (r"berkelanjutan|keberlanjutan|loyal|repeat|langganan|pelanggan tetap|jangka panjang", 2),
    "manajemen_risiko": (r"risiko|mitigasi|kendala|antisipasi|contingency|sop|manajemen", 2),
}

SECTION_PATTERNS = {
    "identitas": r"npm|nim|ketua|program studi|prodi",
    "deskripsi_usaha": r"deskripsi (usaha|bisnis)|profil (usaha|bisnis)|gambaran umum|latar belakang",
    "produk": r"produk|layanan|jasa|barang",
    "analisis_pasar": r"analisis pasar|target pasar|segmen|pesaing|kompetitor",
    "strategi_pemasaran": r"strategi pemasaran|promosi|bauran pemasaran|4p",
    "rencana_produksi": r"produksi|operasional|proses|alur kerja",
    "rab": r"\brab\b|rencana anggaran|anggaran biaya",
    "proyeksi_keuangan": r"laba rugi|laba-rugi|bep|break even|arus kas|proyeksi|payback",
    "rencana_pengembangan": r"rencana pengembangan|pengembangan usaha|rencana ke depan|roadmap|target jangka",
}


def _to_int(tok: str) -> float:
    return float(re.sub(r"[.,]", "", tok))


def _parse_amounts(line: str) -> list[float]:
    return [_to_int(m.group(1)) for m in NUM_RE.finditer(line)]


def _extract_identity(text: str, filename: str) -> dict:
    def grab(label_re: str) -> str | None:
        m = re.search(r"(?:" + label_re + r")\s*[:\-–]\s*([^\n|]{3,80})", text, re.I)
        if not m:
            return None
        val = re.split(r"\s+(?:npm|nim|prodi|program studi|fakultas)\b|\.\s|\s{2,}", m.group(1), flags=re.I)[0]
        return " ".join(val.split()).strip(" .,:;") or None

    nama_ketua = grab(r"nama ketua(?: tim)?|ketua(?: tim| kelompok)?")
    nama_usaha = grab(r"nama (?:usaha|bisnis|produk)|judul(?: proposal| usaha)?")
    if not nama_usaha:
        first = next((ln.strip() for ln in text.splitlines()
                      if len(ln.strip()) > 6 and not ln.startswith("[Halaman")), "")
        first = re.sub(r"^proposal\s+(?:pmw\s*)?(?:\d{4}\s*)?[—–\-:]*\s*", "", first, flags=re.I)
        nama_usaha = first[:160] or filename.rsplit(".", 1)[0]
    npms = find_npms_in_text(text)
    npm_ketua = None
    m = re.search(r"ketua[^\n]{0,80}?(\d{11})", text, re.I) or re.search(r"npm\s*[:\-]?\s*(\d{11})", text, re.I)
    if m:
        npm_ketua = m.group(1)
    elif npms:
        npm_ketua = npms[0]["npm"]
    anggota = []
    for mm in re.finditer(r"anggota(?:\s*\d+)?\s*[:\-–]\s*([^\n(|]{3,60}?)\s*(?:[\(|,\-–]?\s*(?:npm|nim)?\s*[:\-]?\s*(\d{11}))?\s*(?:\n|$|\))", text, re.I):
        anggota.append({"nama": " ".join(mm.group(1).split()), "npm": mm.group(2)})
    return {
        "nama_usaha": nama_usaha,
        "nama_ketua": nama_ketua or "(tidak terbaca)",
        "npm_ketua": npm_ketua,
        "program_studi": grab(r"program studi|prodi"),
        "fakultas": grab(r"fakultas"),
        "dosen_pembimbing": grab(r"dosen pembimbing|pembimbing"),
        "anggota": anggota[:6],
    }


def _extract_financials(text: str) -> dict:
    items, proj, rab_total = [], [], None
    for ln in text.splitlines():
        if "|" not in ln:
            continue
        cells = [c.strip() for c in ln.split("|")]
        nums = _parse_amounts(ln)
        first = cells[0].lower()
        if re.match(r"^(total|jumlah)\b", first) and nums:
            rab_total = nums[-1]
        elif re.match(r"^(bulan|tahun|periode|triwulan|semester)\b", first) and len(nums) >= 3:
            proj.append({"periode": cells[0], "pendapatan": nums[-3], "biaya": nums[-2], "laba_dinyatakan": nums[-1]})
        elif len(nums) >= 3 and not re.fullmatch(r"[\d\s.,]*", cells[0]) and cells[0].lower() not in ("item", "periode"):
            items.append({"nama": cells[0][:60], "qty": nums[-3], "harga_satuan": nums[-2], "subtotal": nums[-1]})
    harga = hpp = None
    m = re.search(r"harga jual[^\n\d]{0,25}(?:rp\.?\s*)?(\d[\d.,]*)", text, re.I)
    if m:
        harga = _to_int(m.group(1))
    m = re.search(r"(?:hpp|harga pokok[^\n\d]{0,20})[^\n\d]{0,25}(?:rp\.?\s*)?(\d[\d.,]*)", text, re.I)
    if m:
        hpp = _to_int(m.group(1))
    return {
        "rab_items": items,
        "rab_total_dinyatakan": rab_total,
        "harga_jual_per_unit": harga,
        "hpp_per_unit": hpp,
        "proyeksi": proj,
    }


def evaluate(*, text: str, filename: str, category: str) -> dict:
    low = text.lower()
    words = len(low.split())
    pages = max(len(re.findall(r"\[halaman \d+\]", low)), 1)
    identity = _extract_identity(text, filename)
    identity["kategori_terdeteksi"] = _guess_category(low, category)
    identity["ringkasan_usaha"] = "(Mode heuristik) Ringkasan otomatis tidak tersedia tanpa AI."

    kel = {k: bool(re.search(pat, low)) for k, pat in SECTION_PATTERNS.items()}
    fin = _extract_financials(text)
    has_numbers = len(NUM_RE.findall(text)) > 25

    penilaian = []
    for c in CRITERIA:
        subs, kuat, lemah = [], [], []
        for s in c["sub"]:
            pat, full = KEYWORDS[s["key"]]
            hits = len(re.findall(pat, low))
            ratio = min(hits / (full * max(pages / 6, 1)), 1.0)
            richness = min(words / 2500, 1.0)  # proposal sangat pendek jarang lengkap
            frac = 0.15 + 0.6 * ratio + 0.15 * richness
            if c["key"] == "keuangan" and not has_numbers:
                frac = min(frac, 0.3)
            skor = round(s["max"] * min(frac, 0.92))
            subs.append({
                "key": s["key"], "skor": skor,
                "bukti": f"{hits} kemunculan kata kunci terkait" if hits else "tidak ditemukan",
                "alasan": "Skor perkiraan berdasarkan kemunculan kata kunci (mode heuristik).",
            })
            (kuat if skor >= 0.7 * s["max"] else lemah if skor <= 0.4 * s["max"] else []).append(s["label"])
        penilaian.append({
            "kriteria": c["key"], "sub": subs,
            "kekuatan": [f"Bagian “{x}” tampak tercakup" for x in kuat[:2]],
            "kelemahan": [f"Bagian “{x}” kurang terlihat" for x in lemah[:2]],
            "saran": ["Gunakan mode AI untuk analisis mendalam."] if lemah else [],
        })

    return {
        "identitas": identity,
        "kelengkapan": kel,
        "penilaian": penilaian,
        "keuangan_ekstraksi": fin,
        "red_flags": [],
        "instruksi_tersembunyi_terdeteksi": False,
        "kesimpulan": "Penilaian awal berbasis kata kunci (Mode Heuristik, tanpa AI). Hanya untuk demo; lakukan peninjauan manual.",
        "keyakinan": 0.25,
        "_meta": {"model": "heuristic-v1", "passes": 1, "prompt_version": "n/a"},
    }


def _guess_category(low: str, selected: str) -> str:
    scores = {}
    for key, meta in CATEGORIES.items():
        scores[key] = sum(low.count(a) for a in meta["aliases"])
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else selected
