"""Rubrik penilaian PMW.

5 kriteria inti dari UPAPKK (bobot mengikuti lembar penilaian batch 1 & 2: 20/25/20/20/15 = 100),
dikembangkan menjadi sub-kriteria yang bisa diperiksa dan dibuktikan dari isi proposal.
"""
from __future__ import annotations

CATEGORIES = {
    "makanan_minuman": {
        "label": "Makanan & Minuman",
        "short": "Makanan & Minuman",
        "aliases": ["makanan & minuman", "makanan dan minuman", "makanan", "food", "f&b"],
        "focus": (
            "Perhatikan: keamanan & legalitas pangan (PIRT/BPOM/halal), umur simpan, kehigienisan proses, "
            "kewajaran HPP bahan baku (harga bahan sesuai harga pasar), kapasitas produksi harian, "
            "uji coba rasa/uji konsumen, serta pembeda rasa/bahan/penyajian dari produk sejenis."
        ),
    },
    "jasa_perdagangan": {
        "label": "Jasa & Perdagangan",
        "short": "Jasa & Perdagangan",
        "aliases": ["jasa & perdagangan", "jasa dan perdagangan", "jasa", "perdagangan"],
        "focus": (
            "Perhatikan: model layanan/jual-beli yang jelas, sumber pasokan atau tenaga penyedia jasa, "
            "standar layanan (SOP/SLA), struktur harga & margin, retensi pelanggan, kanal akuisisi, "
            "serta bukti permintaan nyata (bukan asumsi)."
        ),
    },
    "teknologi_inovatif": {
        "label": "Teknologi Inovatif",
        "short": "Teknologi Inovatif",
        "aliases": ["teknologi inovatif", "teknologi kreatif", "teknologi", "tech"],
        "focus": (
            "Perhatikan: tingkat kesiapan teknologi (prototipe/MVP/uji coba), kelayakan teknis & arsitektur, "
            "diferensiasi dari solusi yang sudah ada, skalabilitas, model monetisasi, potensi HKI/paten, "
            "serta kompetensi tim untuk membangunnya. Hindari memberi nilai tinggi pada 'buzzword' tanpa bukti."
        ),
    },
    "industri_kreatif": {
        "label": "Industri Kreatif",
        "short": "Industri Kreatif",
        "aliases": ["industri kreatif", "kreatif", "creative"],
        "focus": (
            "Perhatikan: orisinalitas desain/konsep, nilai estetika & fungsi, identitas merek, kemungkinan "
            "ditiru kompetitor, potensi HKI, kapasitas produksi, dan kesesuaian harga dengan segmen. "
            "Waspadai produk yang hanya variasi dari produk pasaran tanpa pembeda yang jelas."
        ),
    },
    "industri_budidaya": {
        "label": "Industri Budidaya",
        "short": "Industri Budidaya",
        "aliases": [
            "industri budidaya", "industri budaya", "budidaya", "budaya",
            "pertanian", "peternakan", "perikanan",
        ],
        "focus": (
            "Perhatikan: siklus budidaya & jadwal panen, ketersediaan lahan/kolam/kandang, sumber bibit/benih/pakan, "
            "risiko (cuaca, hama, penyakit, mortalitas), perhitungan hasil panen dan harga jual, "
            "kontinuitas pasokan, serta nilai tambah/hilirisasi hasil budidaya."
        ),
    },
}

# Kriteria inti -> sub-kriteria. Jumlah maksimum sub-kriteria = bobot kriteria.
CRITERIA = [
    {
        "key": "deskripsi",
        "label": "Deskripsi Bisnis",
        "max": 20,
        "color": "#2F4B8F",
        "question": "Apakah deskripsi bisnisnya menarik dan idenya out of the box?",
        "sub": [
            {"key": "orisinalitas", "label": "Orisinalitas & keberanian ide (out of the box)", "max": 7,
             "guide": "7=ide baru/segar dengan sudut pandang unik; 4-5=ada pembeda tapi masih mirip yang ada; 0-2=ide umum/tiruan."},
            {"key": "masalah_solusi", "label": "Kejelasan masalah yang dipecahkan & solusi", "max": 5,
             "guide": "Masalah spesifik, terbukti nyata, dan solusi nyambung langsung ke masalah."},
            {"key": "profil_tim", "label": "Profil usaha, visi-misi, dan kesiapan tim", "max": 4,
             "guide": "Identitas usaha, visi-misi, pembagian peran tim, pengalaman relevan."},
            {"key": "dampak", "label": "Dampak sosial, ekonomi, dan lingkungan", "max": 4,
             "guide": "Manfaat terukur bagi masyarakat/lingkungan; bukan klaim kosong."},
        ],
    },
    {
        "key": "produk",
        "label": "Produk",
        "max": 25,
        "color": "#3F7CAC",
        "question": "Apakah produknya menarik, unik, dan siap dijual?",
        "sub": [
            {"key": "keunikan", "label": "Keunikan & inovasi produk", "max": 8,
             "guide": "Inovasi nyata pada bahan/fitur/proses/desain, bukan sekadar variasi rasa/warna."},
            {"key": "nilai_diferensiasi", "label": "Nilai guna & diferensiasi dari produk pesaing", "max": 7,
             "guide": "Alasan konkret pelanggan memilih produk ini dibanding alternatif."},
            {"key": "kesiapan", "label": "Kesiapan produk (prototipe, proses produksi, bahan, perizinan)", "max": 6,
             "guide": "Ada produk jadi/prototipe/uji coba, alur produksi, pemasok bahan, perizinan relevan."},
            {"key": "visual_branding", "label": "Kemasan, branding, dan dokumentasi produk", "max": 4,
             "guide": "Nama, logo, kemasan, foto produk nyata; bukan sekadar gambar ilustrasi internet."},
        ],
    },
    {
        "key": "pasar",
        "label": "Target Pasar",
        "max": 20,
        "color": "#3A9D9A",
        "question": "Apakah target pasarnya luas dan terbukti?",
        "sub": [
            {"key": "ukuran_pasar", "label": "Segmentasi & ukuran pasar (TAM/SAM/SOM atau setara)", "max": 7,
             "guide": "Segmen jelas, ukuran pasar dihitung/bersumber, target pasar cukup luas & berpotensi tumbuh."},
            {"key": "kompetitor", "label": "Analisis kompetitor", "max": 4,
             "guide": "Menyebut pesaing nyata (langsung & tidak langsung) dan posisi bersaing."},
            {"key": "strategi_pemasaran", "label": "Strategi pemasaran & kanal penjualan", "max": 5,
             "guide": "STP, bauran pemasaran, kanal online/offline, rencana promosi yang realistis."},
            {"key": "validasi", "label": "Bukti validasi pasar (survei, pre-order, penjualan, testimoni)", "max": 4,
             "guide": "Data primer: jumlah responden, hasil, penjualan awal. Klaim tanpa data = nilai rendah."},
        ],
    },
    {
        "key": "keuangan",
        "label": "Keuangan",
        "max": 20,
        "color": "#7BAE7F",
        "question": "Apakah perhitungan keuangannya benar dan masuk akal?",
        "sub": [
            {"key": "rab", "label": "Kelengkapan & kewajaran RAB", "max": 6,
             "guide": "Rincian item, jumlah, harga satuan wajar sesuai pasar, relevan dengan kegiatan usaha."},
            {"key": "konsistensi", "label": "Konsistensi & ketepatan perhitungan", "max": 6,
             "guide": "Angka antar tabel konsisten; harga x volume = pendapatan; total = jumlah komponen."},
            {"key": "kelayakan", "label": "Kelayakan usaha (HPP, margin, BEP, laba-rugi, arus kas)", "max": 5,
             "guide": "HPP dihitung per unit, margin positif realistis, BEP masuk akal, proyeksi tidak terlalu optimistis."},
            {"key": "dana_hibah", "label": "Penggunaan dana hibah & keberlanjutan modal", "max": 3,
             "guide": "Dana hibah dipakai untuk kebutuhan produktif; ada modal sendiri/rencana perputaran modal."},
        ],
    },
    {
        "key": "pengembangan",
        "label": "Pengembangan Bisnis",
        "max": 15,
        "color": "#C9A227",
        "question": "Apakah bisnis ini punya arah dan potensi berkembang?",
        "sub": [
            {"key": "roadmap", "label": "Roadmap & target/milestone terukur", "max": 5,
             "guide": "Tahapan 6-12-24 bulan dengan target angka dan waktu yang jelas."},
            {"key": "skalabilitas", "label": "Skalabilitas, ekspansi, dan kemitraan", "max": 4,
             "guide": "Rencana menambah kapasitas/varian/wilayah; mitra atau calon mitra disebut konkret."},
            {"key": "keberlanjutan", "label": "Keberlanjutan usaha setelah hibah", "max": 3,
             "guide": "Usaha tetap jalan tanpa hibah: sumber pendapatan berulang, loyalitas pelanggan."},
            {"key": "manajemen_risiko", "label": "Manajemen operasional & mitigasi risiko", "max": 3,
             "guide": "Risiko utama diidentifikasi dan ada mitigasinya; struktur operasional jelas."},
        ],
    },
]

TOTAL_MAX = sum(c["max"] for c in CRITERIA)
assert TOTAL_MAX == 100
for _c in CRITERIA:
    assert sum(s["max"] for s in _c["sub"]) == _c["max"], _c["key"]

# Checklist kelengkapan dokumen proposal (administrasi).
COMPLETENESS_ITEMS = [
    ("identitas", "Identitas ketua & tim (nama, NPM, prodi)"),
    ("deskripsi_usaha", "Deskripsi/profil usaha"),
    ("produk", "Uraian produk/jasa"),
    ("analisis_pasar", "Analisis pasar & pesaing"),
    ("strategi_pemasaran", "Strategi pemasaran"),
    ("rencana_produksi", "Rencana produksi/operasional"),
    ("rab", "Rencana Anggaran Biaya (RAB)"),
    ("proyeksi_keuangan", "Proyeksi keuangan (laba-rugi/BEP/arus kas)"),
    ("rencana_pengembangan", "Rencana pengembangan usaha"),
]

# Jangkar kalibrasi dari lembar penilaian PMW 2025 (batch 1 & 2) -> dipakai agar AI tidak menilai terlalu longgar.
# Diisi/diperbarui oleh scripts/build_benchmarks.py (lihat app/seed/benchmarks.json).
VERDICTS = {
    "layak": "Layak Didanai",
    "pertimbangkan": "Dipertimbangkan",
    "tidak_layak": "Tidak Layak",
    "diskualifikasi": "Gugur: Pernah Lolos",
    "verifikasi": "Perlu Verifikasi",
    "gagal": "Gagal Diproses",
}


def criteria_by_key() -> dict:
    return {c["key"]: c for c in CRITERIA}


def normalize_category(text: str | None) -> str | None:
    """Petakan label kategori bebas (dari Excel/AI) ke key baku."""
    if not text:
        return None
    t = str(text).strip().lower().replace("&amp;", "&")
    t = " ".join(t.split())
    for key, meta in CATEGORIES.items():
        if t == key or t == meta["label"].lower() or t in meta["aliases"]:
            return key
    for key, meta in CATEGORIES.items():
        for al in meta["aliases"]:
            if al in t:
                return key
    return None


def rubric_for_prompt() -> str:
    lines = []
    for c in CRITERIA:
        lines.append(f"### {c['label']} (maks {c['max']}) — {c['question']}")
        for s in c["sub"]:
            lines.append(f"- `{s['key']}` {s['label']} (maks {s['max']}). {s['guide']}")
        lines.append("")
    return "\n".join(lines)
