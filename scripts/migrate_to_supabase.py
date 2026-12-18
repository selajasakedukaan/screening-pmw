"""Salin data lokal SQLite (data/pmw.sqlite3) ke Supabase PostgreSQL (DATABASE_URL di .env).

Penggunaan:
    .venv/bin/python scripts/migrate_to_supabase.py
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config, db  # noqa: E402


def main() -> None:
    if not config.use_postgres():
        print("DATABASE_URL belum diisi di .env. Isi connection string Supabase terlebih dahulu.")
        sys.exit(1)
    if not config.DB_PATH.exists():
        print(f"File SQLite lokal tidak ditemukan: {config.DB_PATH}")
        sys.exit(1)

    print("Menginisialisasi tabel di Supabase PostgreSQL...")
    db.init()

    src = sqlite3.connect(config.DB_PATH)
    src.row_factory = sqlite3.Row

    with db.conn() as pg:
        # 1. batches
        batches = [dict(r) for r in src.execute("SELECT * FROM batches ORDER BY id")]
        for b in batches:
            pg.execute(
                "INSERT INTO batches(id, name, period, created_at) VALUES(%s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                (b["id"], b["name"], b["period"], b["created_at"]),
            )
        # 2. winners
        winners = [dict(r) for r in src.execute("SELECT * FROM winners ORDER BY id")]
        for w in winners:
            pg.execute(
                "INSERT INTO winners(id, batch_id, kategori, nama_usaha, nama_ketua, npm, prodi, anggota_json) "
                "VALUES(%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                (w["id"], w["batch_id"], w["kategori"], w["nama_usaha"], w["nama_ketua"], w["npm"], w["prodi"], w["anggota_json"]),
            )
        # 3. settings
        settings = [dict(r) for r in src.execute("SELECT * FROM settings")]
        for s in settings:
            pg.execute(
                "INSERT INTO settings(key, value) VALUES(%s, %s) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (s["key"], s["value"]),
            )
        # 4. screenings
        screenings = [dict(r) for r in src.execute("SELECT * FROM screenings ORDER BY id")]
        for sc in screenings:
            pg.execute(
                "INSERT INTO screenings(id, title, category, engine, created_at, settings_json) "
                "VALUES(%s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                (sc["id"], sc["title"], sc["category"], sc["engine"], sc["created_at"], sc["settings_json"]),
            )
        # 5. proposals
        proposals = [dict(r) for r in src.execute("SELECT * FROM proposals ORDER BY id")]
        for p in proposals:
            pg.execute(
                "INSERT INTO proposals(id, screening_id, filename, file_path, status, stage, error, result_json, "
                "total_score, verdict, final_verdict, final_note, created_at, finished_at) "
                "VALUES(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                (
                    p["id"], p["screening_id"], p["filename"], p["file_path"], p["status"], p["stage"],
                    p["error"], p["result_json"], p["total_score"], p["verdict"], p["final_verdict"],
                    p["final_note"], p["created_at"], p["finished_at"],
                ),
            )
        # Reset Postgres SERIAL sequences agar INSERT berikutnya tidak bentrok ID
        for tbl in ("batches", "winners", "screenings", "proposals"):
            pg.execute(
                f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), COALESCE((SELECT MAX(id) FROM {tbl}), 1), "
                f"(SELECT COUNT(*) > 0 FROM {tbl}))"
            )

    src.close()
    print(
        f"Selesai: {len(batches)} batch, {len(winners)} penerima, {len(settings)} pengaturan, "
        f"{len(screenings)} sesi, {len(proposals)} proposal disalin ke Supabase."
    )


if __name__ == "__main__":
    main()
