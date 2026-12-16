"""Validasi keuangan proposal secara deterministik.

AI hanya MENGEKSTRAK angka dari proposal; pengecekan benar/salahnya dilakukan di sini dengan aritmetika,
sehingga tidak bergantung pada "kesan" model terhadap angka.
"""
from __future__ import annotations

from typing import Any


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        s = str(v).lower().replace("rp", "").replace(" ", "")
        if s.count(",") and s.count("."):
            s = s.replace(".", "").replace(",", ".")
        elif s.count(".") > 1 or (s.count(".") == 1 and len(s.split(".")[-1]) == 3):
            s = s.replace(".", "")
        elif s.count(","):
            s = s.replace(",", ".") if len(s.split(",")[-1]) != 3 else s.replace(",", "")
        return float(s)
    except ValueError:
        return None


def _close(a: float, b: float, rel: float = 0.01, abs_tol: float = 1.0) -> bool:
    return abs(a - b) <= max(abs_tol, rel * max(abs(a), abs(b)))


def _fmt(n: float) -> str:
    return "Rp" + f"{n:,.0f}".replace(",", ".")


def validate(fin: dict | None, *, max_budget: float | None = None) -> dict:
    """Kembalikan {'checks': [...], 'fails': n, 'warns': n, 'coverage': 0..1}."""
    fin = fin or {}
    checks: list[dict] = []

    def add(key, label, status, detail):
        checks.append({"key": key, "label": label, "status": status, "detail": detail})

    # --- 1. RAB: qty x harga = subtotal
    items = [i for i in (fin.get("rab_items") or []) if isinstance(i, dict)]
    bad_rows, good_rows, sum_sub = [], 0, 0.0
    for it in items:
        q, h, s = _num(it.get("qty")), _num(it.get("harga_satuan")), _num(it.get("subtotal"))
        if s is not None:
            sum_sub += s
        if q is not None and h is not None and s is not None:
            if _close(q * h, s):
                good_rows += 1
            else:
                bad_rows.append(f"{it.get('nama', '?')}: {q:g} × {_fmt(h)} = {_fmt(q*h)}, tertulis {_fmt(s)}")
    if not items:
        add("rab_baris", "Perhitungan baris RAB", "na", "Rincian RAB tidak berhasil dibaca dari proposal.")
    elif bad_rows:
        add("rab_baris", "Perhitungan baris RAB", "fail",
            f"{len(bad_rows)} baris tidak cocok: " + "; ".join(bad_rows[:4]))
    elif good_rows:
        add("rab_baris", "Perhitungan baris RAB", "ok", f"{good_rows} baris RAB: jumlah × harga satuan = subtotal.")
    else:
        add("rab_baris", "Perhitungan baris RAB", "na", "Kolom jumlah/harga satuan tidak lengkap sehingga tidak bisa dihitung ulang.")

    # --- 2. Total RAB
    stated_total = _num(fin.get("rab_total_dinyatakan"))
    if stated_total is not None and sum_sub > 0:
        if _close(sum_sub, stated_total):
            add("rab_total", "Total RAB", "ok", f"Jumlah subtotal {_fmt(sum_sub)} = total tertulis {_fmt(stated_total)}.")
        else:
            add("rab_total", "Total RAB", "fail",
                f"Jumlah subtotal {_fmt(sum_sub)} ≠ total tertulis {_fmt(stated_total)} (selisih {_fmt(abs(sum_sub - stated_total))}).")
    else:
        add("rab_total", "Total RAB", "na", "Total RAB atau subtotal item tidak tersedia untuk dicocokkan.")

    total_rab = stated_total if stated_total is not None else (sum_sub or None)

    # --- 3. Dana hibah vs RAB / plafon
    hibah = _num(fin.get("dana_hibah_diajukan"))
    if hibah is not None and total_rab:
        if hibah > total_rab * 1.01:
            add("hibah_vs_rab", "Dana hibah vs RAB", "fail",
                f"Dana hibah diajukan {_fmt(hibah)} melebihi total RAB {_fmt(total_rab)}.")
        else:
            add("hibah_vs_rab", "Dana hibah vs RAB", "ok", f"Dana hibah {_fmt(hibah)} tidak melebihi RAB {_fmt(total_rab)}.")
    if max_budget and (hibah or total_rab):
        ref = hibah or total_rab
        if ref > max_budget * 1.001:
            add("plafon", "Plafon dana hibah", "fail", f"Pengajuan {_fmt(ref)} melebihi plafon {_fmt(max_budget)}.")
        else:
            add("plafon", "Plafon dana hibah", "ok", f"Pengajuan {_fmt(ref)} dalam plafon {_fmt(max_budget)}.")

    # --- 4. Harga, HPP, margin
    harga, hpp = _num(fin.get("harga_jual_per_unit")), _num(fin.get("hpp_per_unit"))
    if harga and hpp:
        margin = (harga - hpp) / harga * 100
        if margin <= 0:
            add("margin", "Margin per unit", "fail", f"HPP {_fmt(hpp)} ≥ harga jual {_fmt(harga)}: setiap penjualan merugi.")
        elif margin > 85:
            add("margin", "Margin per unit", "warn", f"Margin {margin:.0f}% sangat tinggi; HPP kemungkinan belum memuat seluruh biaya.")
        else:
            add("margin", "Margin per unit", "ok", f"Harga {_fmt(harga)}, HPP {_fmt(hpp)}, margin {margin:.0f}%.")
    else:
        add("margin", "Margin per unit", "na", "Harga jual / HPP per unit tidak ditemukan.")

    # --- 5. Pendapatan = harga x volume
    vol, rev = _num(fin.get("volume_penjualan")), _num(fin.get("pendapatan_dinyatakan"))
    if harga and vol and rev:
        if _close(harga * vol, rev, rel=0.02):
            add("pendapatan", "Pendapatan = harga × volume", "ok", f"{_fmt(harga)} × {vol:g} = {_fmt(harga*vol)} (sesuai).")
        else:
            add("pendapatan", "Pendapatan = harga × volume", "fail",
                f"{_fmt(harga)} × {vol:g} = {_fmt(harga*vol)}, tetapi proposal menulis {_fmt(rev)}.")

    # --- 6. BEP
    ft, vc, bep = _num(fin.get("biaya_tetap")), _num(fin.get("biaya_variabel_per_unit")), _num(fin.get("bep_unit_dinyatakan"))
    if ft and harga and vc is not None and harga > vc:
        calc = ft / (harga - vc)
        if bep:
            if _close(calc, bep, rel=0.1):
                add("bep", "Break Even Point (unit)", "ok", f"BEP dihitung ulang ≈ {calc:,.0f} unit (tertulis {bep:,.0f}).")
            else:
                add("bep", "Break Even Point (unit)", "fail", f"BEP dihitung ulang ≈ {calc:,.0f} unit, tertulis {bep:,.0f}.")
        else:
            add("bep", "Break Even Point (unit)", "ok", f"BEP hasil hitung ulang ≈ {calc:,.0f} unit (tidak tertulis di proposal).")
    elif bep is None:
        add("bep", "Break Even Point (unit)", "na", "Proposal tidak memuat BEP yang bisa diverifikasi.")

    # --- 7. Proyeksi laba-rugi
    proj = [p for p in (fin.get("proyeksi") or []) if isinstance(p, dict)]
    bad, ok, revs = [], 0, []
    for p in proj:
        r, c, l = _num(p.get("pendapatan")), _num(p.get("biaya")), _num(p.get("laba_dinyatakan"))
        if r is not None:
            revs.append(r)
        if r is not None and c is not None and l is not None:
            if _close(r - c, l):
                ok += 1
            else:
                bad.append(f"{p.get('periode', '?')}: {_fmt(r)} − {_fmt(c)} = {_fmt(r-c)}, tertulis {_fmt(l)}")
    if proj and (bad or ok):
        if bad:
            add("proyeksi", "Proyeksi laba-rugi", "fail", f"{len(bad)} periode salah hitung: " + "; ".join(bad[:3]))
        else:
            add("proyeksi", "Proyeksi laba-rugi", "ok", f"{ok} periode proyeksi: pendapatan − biaya = laba.")
    else:
        add("proyeksi", "Proyeksi laba-rugi", "na", "Tabel proyeksi laba-rugi tidak lengkap/tidak ditemukan.")

    if len(revs) >= 2 and revs[0] > 0:
        jumps = [revs[i + 1] / revs[i] for i in range(len(revs) - 1) if revs[i] > 0]
        if jumps and max(jumps) > 4:
            add("pertumbuhan", "Kewajaran pertumbuhan", "warn",
                f"Pendapatan melonjak hingga {max(jumps):.1f}× antar periode; asumsi pertumbuhan perlu dibuktikan.")

    fails = sum(c["status"] == "fail" for c in checks)
    warns = sum(c["status"] == "warn" for c in checks)
    checkable = sum(c["status"] != "na" for c in checks)
    return {
        "checks": checks,
        "fails": fails,
        "warns": warns,
        "coverage": round(checkable / max(len(checks), 1), 2),
    }


def cap_for_consistency(report: dict, max_points: int) -> int | None:
    """Batas atas skor sub-kriteria 'konsistensi' bila ada kesalahan hitung terbukti."""
    f = report.get("fails", 0)
    if f == 0:
        return None
    if f == 1:
        return max(1, round(max_points * 0.5))
    return max(1, round(max_points * 0.33))
