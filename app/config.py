"""Konfigurasi aplikasi. Semua bisa di-override lewat file .env atau environment variable."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = BASE_DIR / "app"
FRONTEND_DIR = BASE_DIR / "frontend"
DATA_DIR = Path(os.getenv("PMW_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "pmw.sqlite3"
SEED_DIR = APP_DIR / "seed"


def _load_dotenv() -> None:
    """Pembaca .env sederhana (tanpa dependensi tambahan)."""
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
# Model Gemini. Daftar model yang tersedia untuk akun Anda ada di https://aistudio.google.com/
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
# "auto" = Gemini bila GEMINI_API_KEY ada, jika tidak Claude bila ANTHROPIC_API_KEY ada.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "auto").lower()
# Nama model bisa diganti di .env jika Anthropic merilis model baru.
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")
# Jumlah penilaian independen per proposal. 2-3 = lebih stabil, tapi biaya x2-x3.
AI_PASSES = max(1, min(int(os.getenv("AI_PASSES", "1")), 3))
# Batas karakter teks proposal yang dikirim ke AI (sekitar 30 ribu token).
MAX_PROPOSAL_CHARS = int(os.getenv("MAX_PROPOSAL_CHARS", "120000"))
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "30"))
MAX_UPLOAD_FILES = max(1, int(os.getenv("PMW_MAX_FILES", "50")))
MAX_EXCEL_MB = max(1, int(os.getenv("PMW_MAX_EXCEL_MB", "10")))
DEBUG = os.getenv("PMW_DEBUG", "").lower() in ("1", "true", "yes")
WORKERS = max(1, int(os.getenv("PMW_WORKERS", "2")))  # kuota gratis Gemini kecil: jangan terlalu paralel
SESSION_TTL_DAYS = max(1, int(os.getenv("PMW_SESSION_DAYS", "7")))
# "auto" = pakai AI bila API key ada, jika tidak pakai mode heuristik (demo).
ENGINE = os.getenv("PMW_ENGINE", "auto").lower()

# Supabase (opsional — bila DATABASE_URL kosong, otomatis pakai SQLite lokal)
DATABASE_URL = (os.getenv("DATABASE_URL") or os.getenv("SUPABASE_DB_URL") or "").strip()
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
SUPABASE_STORAGE_BUCKET = os.getenv("SUPABASE_STORAGE_BUCKET", "proposals").strip() or "proposals"

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def use_postgres() -> bool:
    return bool(DATABASE_URL)


def use_supabase_storage() -> bool:
    return bool(SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY)


def provider() -> str | None:
    """Penyedia LLM yang aktif: 'gemini', 'anthropic', atau None (mode demo)."""
    if ENGINE == "heuristic":
        return None
    if LLM_PROVIDER == "gemini":
        return "gemini" if GEMINI_API_KEY else None
    if LLM_PROVIDER == "anthropic":
        return "anthropic" if ANTHROPIC_API_KEY else None
    if GEMINI_API_KEY:
        return "gemini"
    if ANTHROPIC_API_KEY:
        return "anthropic"
    return None


def ai_enabled() -> bool:
    return provider() is not None


def model_name() -> str | None:
    p = provider()
    return GEMINI_MODEL if p == "gemini" else CLAUDE_MODEL if p == "anthropic" else None
