
"""Orkestrasi alur kerja agen untuk satu proposal.

Langkah:
baca PDF -> AI/heuristik -> fallback model otomatis ->
cek riwayat penerima dana -> verifikasi keuangan -> susun keputusan.
"""
from __future__ import annotations

import json
import os
import re
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config, db, heuristic
from .duplicates import check_history, find_npms_in_text
from .llm import ClaudeEvaluator, GeminiEvaluator
from .pdf_extract import extract_pdf, truncate_middle
from .scoring import compose_result


_executor: ThreadPoolExecutor | None = None
_evaluators = None


# ---------------------------------------------------------------------------
# ENGINE
# ---------------------------------------------------------------------------

def engine_name() -> str:
    return "ai" if config.ai_enabled() else "heuristic"


def get_executor() -> ThreadPoolExecutor:
    global _executor

    if _executor is None:
        _executor = ThreadPoolExecutor(
            max_workers=config.WORKERS,
            thread_name_prefix="pmw",
        )

    return _executor


# ---------------------------------------------------------------------------
# AI RECOVERY CONFIGURATION
# ---------------------------------------------------------------------------

def _model_list(env_name: str) -> list[str]:
    """Membaca daftar model cadangan dari environment."""
    value = os.getenv(env_name, "")

    return [
        model.strip()
        for model in value.split(",")
        if model.strip()
    ]


def get_evaluators():
    """
    Menyiapkan urutan AI evaluator.

    Jika provider utama Gemini:
    1. Gemini utama
    2. Gemini cadangan
    3. Claude utama
    4. Claude cadangan

    Jika provider utama Claude:
    1. Claude utama
    2. Claude cadangan
    3. Gemini utama
    4. Gemini cadangan
    """
    global _evaluators

    if _evaluators is not None:
        return _evaluators

    primary = config.provider().lower()

    evaluators = []

    gemini_key = getattr(config, "GEMINI_API_KEY", None)
    claude_key = getattr(config, "ANTHROPIC_API_KEY", None)

    gemini_main = getattr(config, "GEMINI_MODEL", None)
    claude_main = getattr(config, "CLAUDE_MODEL", None)

    gemini_models = []
    claude_models = []

    if gemini_main:
        gemini_models.append(gemini_main)

    if claude_main:
        claude_models.append(claude_main)

    gemini_models.extend(
        _model_list("GEMINI_FALLBACK_MODELS")
    )

    claude_models.extend(
        _model_list("CLAUDE_FALLBACK_MODELS")
    )

    # Hilangkan model duplikat.
    gemini_models = list(dict.fromkeys(gemini_models))
    claude_models = list(dict.fromkeys(claude_models))

    # Prioritas provider.
    if primary == "gemini":
        provider_order = ["gemini", "claude"]
    else:
        provider_order = ["claude", "gemini"]

    for provider in provider_order:

        if provider == "gemini" and gemini_key:

            for model in gemini_models:
                evaluators.append(
                    GeminiEvaluator(model=model)
                )

        elif provider == "claude" and claude_key:

            for model in claude_models:
                evaluators.append(
                    ClaudeEvaluator(model=model)
                )

    if not evaluators:
        raise RuntimeError(
            "Tidak ada AI evaluator yang tersedia. "
            "Periksa API key dan konfigurasi provider di .env."
        )

    _evaluators = evaluators

    print(
        "[AI RECOVERY] Urutan model tersedia: "
        + " -> ".join(
            f"{type(e).__name__}({e.model})"
            for e in evaluators
        )
    )

    return _evaluators


# ---------------------------------------------------------------------------
# STAGE & QUEUE
# ---------------------------------------------------------------------------

def set_stage(pid: int, stage: str) -> None:
    db.execute(
        "UPDATE proposals SET stage=? WHERE id=?",
        (stage, pid),
    )


def submit(pid: int) -> None:
    get_executor().submit(process_proposal, pid)


def requeue_unfinished() -> int:
    """Melanjutkan proposal yang terhenti ketika server mati."""

    pending = db.rows(
        "SELECT id FROM proposals "
        "WHERE status IN ('queued','processing')"
    )

    for row in pending:
        db.execute(
            "UPDATE proposals SET status='queued', stage=NULL "
            "WHERE id=?",
            (row["id"],),
        )

        submit(row["id"])

    return len(pending)


# ---------------------------------------------------------------------------
# AI AUTOMATIC FALLBACK
# ---------------------------------------------------------------------------

def evaluate_with_fallback(
    *,
    pid: int,
    text: str | None,
    pdf_bytes: bytes | None,
    filename: str,
    category: str,
    custom_instructions: str = "",
) -> dict:
    """
    Mencoba seluruh evaluator secara berurutan.

    Setiap evaluator memiliki retry sendiri dari llm.py.
    Jika seluruh retry satu model gagal, lanjut ke model berikutnya.
    """

    ai_errors = []

    evaluators = get_evaluators()

    for index, evaluator in enumerate(evaluators):

        try:
            set_stage(
                pid,
                f"Menilai proposal dengan {evaluator.model}"
            )

            print(
                f"[AI RECOVERY] Mencoba model "
                f"{index + 1}/{len(evaluators)}: "
                f"{evaluator.model}"
            )

            result = evaluator.evaluate(
                text=text,
                pdf_bytes=pdf_bytes,
                filename=filename,
                category=category,
                custom_instructions=custom_instructions,
            )

            print(
                f"[AI RECOVERY] Berhasil menggunakan "
                f"{evaluator.model}"
            )

            return result

        except Exception as exc:

            error_message = str(exc)

            ai_errors.append(
                f"{evaluator.model}: {error_message[:200]}"
            )

            print(
                f"[AI RECOVERY] Model {evaluator.model} gagal: "
                f"{error_message}"
            )

            if index < len(evaluators) - 1:

                print(
                    "[AI RECOVERY] Mengaktifkan model cadangan..."
                )

    raise RuntimeError(
        "Semua model AI gagal memproses proposal.\n"
        + "\n".join(ai_errors)
    )


# ---------------------------------------------------------------------------
# MAIN PROCESS
# ---------------------------------------------------------------------------

def process_proposal(pid: int) -> None:

    row = db.one(
        "SELECT p.*, s.category, s.engine, s.settings_json "
        "FROM proposals p "
        "JOIN screenings s ON s.id = p.screening_id "
        "WHERE p.id = ?",
        (pid,),
    )

    if not row:
        return

    try:

        db.execute(
            "UPDATE proposals "
            "SET status='processing', stage='Membaca PDF', error=NULL "
            "WHERE id=?",
            (pid,),
        )

        settings = {
            **db.DEFAULT_SETTINGS,
            **json.loads(row["settings_json"] or "{}"),
        }

        category = row["category"]
        engine = row["engine"]
        path = Path(row["file_path"])

        # 1. Membaca PDF.
        doc = extract_pdf(path)

        if doc.pages == 0:
            raise ValueError(
                "PDF tidak dapat dibaca "
                "(rusak, terenkripsi, atau bukan PDF)."
            )

        text, truncated = truncate_middle(
            doc.text,
            config.MAX_PROPOSAL_CHARS,
        )

        # 2. Penilaian proposal.
        if engine == "ai":

            send_pdf = (
                doc.is_scanned
                and doc.pages <= 100
                and path.stat().st_size < 30 * 1024 * 1024
            )

            pdf_bytes = (
                path.read_bytes()
                if send_pdf
                else None
            )

            set_stage(pid, "Memulai AI Recovery")

            raw = evaluate_with_fallback(
                pid=pid,
                text=None if send_pdf else text,
                pdf_bytes=pdf_bytes,
                filename=row["filename"],
                category=category,
                custom_instructions=settings.get(
                    "custom_instructions", ""
                ),
            )

        else:

            set_stage(
                pid,
                "Menilai proposal (mode heuristik)"
            )

            raw = heuristic.evaluate(
                text=text,
                filename=row["filename"],
                category=category,
            )

        # 3. Identitas dan cadangan NPM.
        ident = raw.setdefault("identitas", {})

        if not ident.get("npm_ketua"):

            npms = find_npms_in_text(doc.text)

            if npms:
                ident["npm_ketua"] = npms[0]["npm"]

        # 4. Pemeriksaan riwayat penerima dana.
        set_stage(
            pid,
            "Memeriksa riwayat penerima dana"
        )

        history = check_history(
            text=doc.text,
            extracted=ident,
            winners=db.all_winners(),
            name_threshold=int(
                settings["name_match_threshold"]
            ),
            title_threshold=int(
                settings["title_similarity_threshold"]
            ),
        )

        # 5. Verifikasi keuangan dan penyusunan hasil.
        set_stage(
            pid,
            "Memverifikasi keuangan & menyusun hasil"
        )

        result = compose_result(
            raw=raw,
            category=category,
            history=history,
            doc_info={
                "pages": doc.pages,
                "tables": doc.table_count,
                "is_scanned": doc.is_scanned,
                "warnings": doc.warnings,
                "truncated": truncated,
            },
            settings=settings,
            engine=engine,
            text_for_checks=doc.text,
        )

        # 6. Simpan hasil.
        db.execute(
            "UPDATE proposals SET "
            "status='done', "
            "stage=NULL, "
            "result_json=?, "
            "total_score=?, "
            "verdict=?, "
            "finished_at=? "
            "WHERE id=?",
            (
                json.dumps(result, ensure_ascii=False),
                result["skor"]["total"],
                result["rekomendasi"]["verdict"],
                db.now(),
                pid,
            ),
        )

        print(
            f"[PIPELINE] Proposal {pid} berhasil diselesaikan."
        )

    except Exception as exc:

        traceback.print_exc()

        msg = _friendly_error(exc)

        db.execute(
            "UPDATE proposals "
            "SET status='error', stage=NULL, error=?, finished_at=? "
            "WHERE id=?",
            (msg, db.now(), pid),
        )

        print(
            f"[PIPELINE] Proposal {pid} gagal: {msg}"
        )


# ---------------------------------------------------------------------------
# ERROR HANDLING
# ---------------------------------------------------------------------------

def _friendly_error(exc: Exception) -> str:

    name = exc.__class__.__name__
    text = str(exc)

    code = (
        getattr(exc, "code", None)
        or getattr(exc, "status_code", None)
    )

    up = text.upper()

    if (
        name in ("AuthenticationError", "PermissionDeniedError")
        or code in (401, 403)
        or "API_KEY_INVALID" in up
        or "API KEY NOT VALID" in up
    ):
        return (
            "API key ditolak. Periksa GEMINI_API_KEY "
            "atau ANTHROPIC_API_KEY di file .env."
        )

    if (
        name == "RateLimitError"
        or code == 429
        or "RESOURCE_EXHAUSTED" in up
        or "RATE_LIMIT" in up
        or "QUOTA" in up
    ):
        return (
            "Semua model AI mengalami rate limit atau "
            "kuota tidak tersedia. Periksa kuota API, "
            "model cadangan, dan konfigurasi provider."
        )

    if (
        name == "NotFoundError"
        or code == 404
        or "NOT_FOUND" in up
    ):
        return (
            f"Model AI tidak ditemukan. Periksa konfigurasi "
            f"model di .env. ({text[:120]})"
        )

    if (
        name in (
            "APIConnectionError",
            "APITimeoutError",
            "ConnectError",
            "ReadTimeout",
        )
        or "CONNECT" in up
        or "TIMEOUT" in up
    ):
        return (
            "Tidak dapat terhubung ke API AI. "
            "Periksa koneksi internet dan coba kembali."
        )

    return f"{text[:300] or name}"


# ---------------------------------------------------------------------------
# FILE UTILITIES
# ---------------------------------------------------------------------------

def safe_filename(name: str) -> str:

    name = re.sub(
        r"[^\w.\- ()]+",
        "_",
        name,
        flags=re.UNICODE,
    ).strip()

    return name[:150] or "proposal.pdf"
