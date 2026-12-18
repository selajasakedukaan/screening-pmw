"""Asisten AI untuk membantu panitia melakukan screening proposal PMW."""
from __future__ import annotations

import json
import os
import re
from typing import Any, Callable

from . import config, db
from .rubric import CATEGORIES, CRITERIA, VERDICTS


def _clean_amp(text: str) -> str:
    return re.sub(r"\s*&\s*", " dan ", text or "")


def _parse_json(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _gather_context(ctx: dict[str, Any], build_view: Callable[..., dict]) -> dict[str, Any]:
    """Kumpulkan data ringkas dari basis data sesuai halaman yang sedang dibuka."""
    out: dict[str, Any] = {
        "scope": "umum",
        "settings": db.get_settings(),
        "rubric": [{"label": _clean_amp(c["label"]), "max": c["max"]} for c in CRITERIA],
        "batches": db.batch_summary(),
    }

    pid = ctx.get("proposal_id")
    sid = ctx.get("screening_id")

    if pid:
        p = db.one("SELECT * FROM proposals WHERE id = ?", (int(pid),))
        if p:
            view = build_view(p["screening_id"], full=True)
            item = next((i for i in view["items"] if i["id"] == int(pid)), None)
            if item:
                out["scope"] = "proposal"
                out["screening"] = {
                    "id": view["id"],
                    "title": view["title"],
                    "category": _clean_amp(CATEGORIES.get(view["category"], {}).get("label", view["category"])),
                    "quota": view["quota"],
                }
                out["proposal"] = item
                return out

    if sid:
        try:
            view = build_view(int(sid), full=False)
            out["scope"] = "screening"
            out["screening"] = {
                "id": view["id"],
                "title": view["title"],
                "category": _clean_amp(CATEGORIES.get(view["category"], {}).get("label", view["category"])),
                "quota": view["quota"],
                "counts": view["counts"],
                "by_verdict": view["by_verdict"],
                "items": view["items"][:30],
            }
            return out
        except Exception:
            pass

    recent = db.rows(
        "SELECT id, title, category, created_at FROM screenings ORDER BY id DESC LIMIT 5"
    )
    out["recent_screenings"] = [
        {
            "id": r["id"],
            "title": r["title"],
            "category": _clean_amp(CATEGORIES.get(r["category"], {}).get("label", r["category"])),
        }
        for r in recent
    ]
    return out


def _context_prompt(data: dict[str, Any]) -> str:
    """Format data konteks menjadi ringkasan teks padat untuk prompt LLM."""
    lines: list[str] = []
    s = data["settings"]
    lines.append(
        f"Ambang penilaian: Layak >= {s['threshold_layak']}, Dipertimbangkan >= {s['threshold_pertimbangkan']}."
    )
    if s.get("max_budget"):
        lines.append(f"Plafon dana: Rp {int(s['max_budget']):,}.")
    rub = ", ".join(f"{c['label']} ({c['max']})" for c in data["rubric"])
    lines.append(f"Rubrik (total 100): {rub}.")

    scope = data["scope"]
    if scope == "proposal":
        sc = data["screening"]
        it = data["proposal"]
        res = it.get("result") or {}
        ident = res.get("identitas") or {}
        skor = res.get("skor") or {}
        lines.append(
            f"\nPROPOSAL AKTIF (Sesi: {sc['title']}, Bidang: {sc['category']}):"
        )
        lines.append(
            f"- Nama usaha: {ident.get('nama_usaha') or it['filename']}"
        )
        lines.append(
            f"- Ketua: {ident.get('nama_ketua') or '-'} (NPM: {ident.get('npm_ketua') or '-'})"
        )
        lines.append(
            f"- Vonis aktif: {VERDICTS.get(it.get('effective_verdict'), it.get('effective_verdict'))}, "
            f"Skor total: {skor.get('total', '-')}/100, Peringkat: {it.get('rank') or '-'}"
        )
        if skor.get("kriteria"):
            kline = "; ".join(
                f"{_clean_amp(c.get('label', c['key']))}: {c['skor']}/{c['max']}"
                for c in skor["kriteria"]
            )
            lines.append(f"- Skor kriteria: {kline}")
        if res.get("peringatan"):
            lines.append(
                "- Peringatan: "
                + "; ".join(_clean_amp(w["text"]) for w in res["peringatan"])
            )
        hist = res.get("riwayat") or {}
        if hist.get("matches"):
            lines.append(
                "- Riwayat penerima dana: "
                + "; ".join(m["reason"] for m in hist["matches"])
            )
        else:
            lines.append("- Riwayat penerima dana: tidak ada kecocokan.")
        keu = (res.get("keuangan") or {}).get("checks") or []
        if keu:
            lines.append(
                "- Verifikasi keuangan: "
                + "; ".join(f"{c['label']} ({c['status']}): {c['detail']}" for c in keu)
            )
        kel = res.get("kelengkapan") or {}
        if kel:
            kurang = [_clean_amp(x["label"]) for x in kel.get("items", []) if not x.get("ada")]
            lines.append(
                f"- Kelengkapan: {kel.get('persen', 0)}%"
                + (f" (belum ada: {', '.join(kurang)})" if kurang else " (lengkap)")
            )
    elif scope == "screening":
        sc = data["screening"]
        lines.append(
            f"\nSESI AKTIF: {sc['title']} (Bidang: {sc['category']}, Kuota: {sc['quota'] or 'tanpa kuota'})"
        )
        lines.append(
            f"- Total proposal: {sc['counts']['total']}, Selesai: {sc['counts']['done']}, "
            f"Distribusi vonis: {sc['by_verdict']}"
        )
        for it in sc["items"]:
            rs = it.get("ringkas")
            if not rs:
                continue
            v = VERDICTS.get(it.get("effective_verdict"), it.get("effective_verdict"))
            lines.append(
                f"  #{it.get('rank') or '-'} {rs['nama_usaha']} ({rs['nama_ketua']}) — "
                f"Skor {rs['total']}/100, Status: {v}, Peringatan: {rs['n_peringatan']}"
            )
    else:
        total_w = sum(b["jumlah"] for b in data["batches"])
        lines.append(
            f"\nBasis data penerima dana: {total_w} orang dari {len(data['batches'])} batch."
        )
        if data.get("recent_screenings"):
            lines.append(
                "Sesi terakhir: "
                + "; ".join(f"{r['title']} ({r['category']})" for r in data["recent_screenings"])
            )

    return "\n".join(lines)


SYSTEM_PROMPT = (
    "Anda adalah asisten screening proposal Program Mahasiswa Wirausaha (PMW) UPAPKK. "
    "Jawab dalam bahasa Indonesia yang ringkas, jelas, objektif, dan langsung ke inti (maksimal 1-2 paragraf pendek atau poin singkat). "
    "Gunakan kata 'dan' (jangan memakai simbol '&'). "
    "Dasarkan jawaban hanya pada data konteks yang diberikan; jangan mengarang angka atau fakta di luar konteks."
)


def _call_llm(message: str, history: list[dict[str, str]], context_text: str) -> str | None:
    prov = config.provider()
    if not prov:
        return None

    sys_prompt = f"{SYSTEM_PROMPT}\n\nDATA KONTEKS:\n{context_text}"
    trimmed = [
        {"role": m["role"], "content": str(m["content"])[:2000]}
        for m in history[-8:]
        if m.get("role") in ("user", "assistant") and m.get("content")
    ]

    if prov == "gemini":
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=config.GEMINI_API_KEY)
        contents = []
        for m in trimmed:
            role = "model" if m["role"] == "assistant" else "user"
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=m["content"])]))
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))
        cfg = types.GenerateContentConfig(
            system_instruction=sys_prompt,
            temperature=0.2,
            max_output_tokens=700,
        )

        fallbacks = [
            m.strip()
            for m in os.getenv("GEMINI_FALLBACK_MODELS", "").split(",")
            if m.strip()
        ]
        models = list(dict.fromkeys([config.GEMINI_MODEL, *fallbacks]))
        last_exc: Exception | None = None
        for model in models:
            try:
                resp = client.models.generate_content(
                    model=model,
                    contents=contents,
                    config=cfg,
                )
                text = _clean_amp((resp.text or "").strip())
                if text:
                    return text
            except Exception as exc:
                last_exc = exc
                print(f"[PMW CHAT] Model {model} gagal: {exc}")
        if last_exc:
            raise last_exc
        return None

    if prov == "anthropic":
        import anthropic

        client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, timeout=60.0)
        msgs = trimmed + [{"role": "user", "content": message}]
        resp = client.messages.create(
            model=config.CLAUDE_MODEL,
            max_tokens=700,
            temperature=0.2,
            system=sys_prompt,
            messages=msgs,
        )
        parts = [getattr(b, "text", "") for b in resp.content if getattr(b, "type", None) == "text"]
        return _clean_amp("\n".join(parts).strip())

    return None


def _local_assistant(message: str, data: dict[str, Any]) -> str:
    """Fallback cerdas berbasis data nyata saat kunci API LLM belum diisi."""
    q = message.lower()
    scope = data["scope"]

    if scope == "proposal":
        it = data["proposal"]
        res = it.get("result") or {}
        ident = res.get("identitas") or {}
        skor = res.get("skor") or {}
        name = ident.get("nama_usaha") or it["filename"]
        verdict = VERDICTS.get(it.get("effective_verdict"), it.get("effective_verdict") or "-")
        kriteria = skor.get("kriteria") or []

        if any(k in q for k in ("kelemahan", "kurang", "risiko", "peringatan", "masalah")):
            lines = [f"Temuan utama pada {name}:"]
            for w in res.get("peringatan", []):
                lines.append(f"- {_clean_amp(w['text'])}")
            weak = sorted(kriteria, key=lambda c: (c["skor"] / (c["max"] or 1)))[:2]
            if weak:
                lines.append(
                    "- Kriteria terendah: "
                    + ", ".join(f"{_clean_amp(c.get('label', c['key']))} ({c['skor']}/{c['max']})" for c in weak)
                )
            kurang = [_clean_amp(x["label"]) for x in (res.get("kelengkapan") or {}).get("items", []) if not x.get("ada")]
            if kurang:
                lines.append(f"- Bagian belum ditemukan: {', '.join(kurang[:4])}" + (" dan lainnya." if len(kurang) > 4 else "."))
            return "\n".join(lines)

        if any(k in q for k in ("keuangan", "rab", "margin", "bep", "laba")):
            checks = (res.get("keuangan") or {}).get("checks") or []
            if not checks:
                return f"Belum ada hasil verifikasi keuangan untuk {name}."
            return "Verifikasi keuangan:\n" + "\n".join(
                f"- {_clean_amp(c['label'])}: {_clean_amp(c['detail'])}" for c in checks
            )

        if any(k in q for k in ("riwayat", "gugur", "pernah", "duplikat")):
            matches = (res.get("riwayat") or {}).get("matches") or []
            if not matches:
                return f"{name} tidak memiliki kecocokan dengan penerima dana sebelumnya."
            return "Kecocokan riwayat penerima dana:\n" + "\n".join(f"- {_clean_amp(m['reason'])}" for m in matches)

        best = sorted(kriteria, key=lambda c: -(c["skor"] / (c["max"] or 1)))[:2]
        worst = sorted(kriteria, key=lambda c: (c["skor"] / (c["max"] or 1)))[:2]
        fmt_c = lambda cs: ", ".join(f"{_clean_amp(c.get('label', c['key']))} ({c['skor']}/{c['max']})" for c in cs)
        return (
            f"{name} memperoleh skor {skor.get('total', '-')}/100 (status: {verdict}, kelengkapan {(res.get('kelengkapan') or {}).get('persen', 0)}%)."
            + (f"\n- Terkuat: {fmt_c(best)}." if best else "")
            + (f"\n- Perlu perhatian: {fmt_c(worst)}." if worst else "")
        )

    if scope == "screening":
        sc = data["screening"]
        done_items = [i for i in sc["items"] if i.get("ringkas")]
        done_items.sort(key=lambda x: (x.get("rank") or 9999, -(x["ringkas"]["total"] or 0)))

        if any(k in q for k in ("banding", "terbaik", "top", "peringkat", "layak", "rekomendasi")):
            top = done_items[:5]
            if not top:
                return f"Sesi {sc['title']} belum memiliki proposal yang selesai dinilai."
            rows = [
                f"{i + 1}. {it['ringkas']['nama_usaha']} — {it['ringkas']['total']}/100 ({VERDICTS.get(it.get('effective_verdict'), it.get('effective_verdict'))})"
                for i, it in enumerate(top)
            ]
            return f"Peringkat teratas pada sesi {sc['title']}:\n" + "\n".join(rows)

        if any(k in q for k in ("peringatan", "risiko", "gugur", "tinjau", "masalah")):
            flagged = [it for it in done_items if it["ringkas"]["n_peringatan"] > 0 or it.get("effective_verdict") in ("diskualifikasi", "verifikasi", "pertimbangkan")]
            if not flagged:
                return f"Tidak ada proposal dengan peringatan pada sesi {sc['title']}."
            return "Proposal yang perlu perhatian:\n" + "\n".join(
                f"- {it['ringkas']['nama_usaha']} ({it['ringkas']['total']}/100, {VERDICTS.get(it.get('effective_verdict'), '')}, {it['ringkas']['n_peringatan']} peringatan)"
                for it in flagged[:6]
            )

        bv = sc["by_verdict"]
        return (
            f"Ringkasan sesi {sc['title']} ({sc['category']}): {sc['counts']['total']} proposal masuk "
            f"({bv.get('layak', 0)} layak, {bv.get('pertimbangkan', 0) + bv.get('verifikasi', 0)} perlu tinjau, "
            f"{bv.get('diskualifikasi', 0)} gugur, {bv.get('tidak_layak', 0)} tidak layak)."
            + (f"\nPeringkat 1 saat ini: {done_items[0]['ringkas']['nama_usaha']} ({done_items[0]['ringkas']['total']}/100)." if done_items else "")
        )

    # Scope umum
    s = data["settings"]
    if any(k in q for k in ("rubrik", "bobot", "kriteria", "nilai")):
        return "Bobot penilaian PMW (total 100):\n" + "\n".join(
            f"- {c['label']}: {c['max']} poin" for c in data["rubric"]
        )
    if any(k in q for k in ("ambang", "kuota", "batas", "syarat", "lolos")):
        return (
            f"Ambang kelolosan saat ini: Layak Didanai >= {s['threshold_layak']}, "
            f"Dipertimbangkan >= {s['threshold_pertimbangkan']}."
            + (f" Plafon dana: Rp {int(s['max_budget']):,}." if s.get("max_budget") else "")
        )
    total_w = sum(b["jumlah"] for b in data["batches"])
    return (
        f"Saya dapat membantu merangkum sesi screening, membandingkan proposal, mengecek kelemahan, "
        f"verifikasi keuangan, dan aturan rubrik PMW. Saat ini tercatat {total_w} penerima dana dari "
        f"{len(data['batches'])} batch. Buka halaman hasil atau detail proposal untuk analisis spesifik."
    )


def reply_chat(
    message: str,
    history: list[dict[str, str]],
    context: dict[str, Any],
    build_view: Callable[..., dict],
) -> dict[str, str]:
    msg = (message or "").strip()
    if not msg:
        return {"reply": "Tulis pertanyaan mengenai sesi atau proposal yang ingin ditinjau.", "mode": "local"}

    data = _gather_context(context or {}, build_view)
    ctx_text = _context_prompt(data)

    try:
        llm_reply = _call_llm(msg, history or [], ctx_text)
        if llm_reply:
            return {"reply": llm_reply, "mode": "ai"}
    except Exception as exc:
        print(f"[PMW CHAT] Fallback ke asisten lokal: {exc}")

    return {"reply": _local_assistant(msg, data), "mode": "local"}
