-- Skema PostgreSQL untuk Agen Screening Proposal PMW — UPAPKK
-- Dapat dijalankan langsung di Supabase Dashboard -> SQL Editor (opsional,
-- karena app/db.py juga membuat tabel otomatis saat aplikasi dijalankan).

CREATE TABLE IF NOT EXISTS batches (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    period TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS winners (
    id SERIAL PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    kategori TEXT,
    nama_usaha TEXT NOT NULL,
    nama_ketua TEXT NOT NULL,
    npm TEXT,
    prodi TEXT,
    anggota_json TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_winners_npm ON winners(npm);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS screenings (
    id SERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    engine TEXT NOT NULL,
    created_at TEXT NOT NULL,
    settings_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS proposals (
    id SERIAL PRIMARY KEY,
    screening_id INTEGER NOT NULL REFERENCES screenings(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    file_path TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued', -- queued | processing | done | error
    stage TEXT,
    error TEXT,
    result_json TEXT,
    total_score DOUBLE PRECISION,
    verdict TEXT,
    final_verdict TEXT,
    final_note TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_prop_scr ON proposals(screening_id);

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    email TEXT UNIQUE,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'reviewer',   -- admin | reviewer
    status TEXT NOT NULL DEFAULT 'pending',  -- active | pending | disabled
    created_at TEXT NOT NULL,
    approved_at TEXT,
    approved_by INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS audit_logs (
    id SERIAL PRIMARY KEY,
    created_at TEXT NOT NULL,
    event TEXT NOT NULL,
    actor_id INTEGER,
    actor_username TEXT,
    ip TEXT,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at);
