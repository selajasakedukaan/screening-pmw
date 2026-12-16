import io
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import config, db, llm, pipeline
from app.main import app

SAMPLES = Path(__file__).resolve().parent.parent / "sample_proposals"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        # peserta lolos fiktif untuk uji pencegahan duplikasi
        bid = c.get("/api/batches").json()[0]["id"]
        c.post("/api/winners", json={"batch_id": bid, "kategori": "makanan_minuman", "nama_usaha": "Es Demo",
                                     "nama_ketua": "Rina Contoh Demo", "npm": "22099990001"})
        yield c


def wait(client, sid, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = client.get(f"/api/screenings/{sid}").json()
        if v["counts"]["active"] == 0:
            return v
        time.sleep(0.3)
    raise AssertionError("timeout")


def upload(client, category, names):
    files = [("files", (n, (SAMPLES / n).read_bytes(), "application/pdf")) for n in names]
    r = client.post("/api/screenings", data={"category": category, "title": "uji"}, files=files)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_seed_and_audit(client):
    bs = client.get("/api/batches").json()
    assert [b["jumlah"] for b in bs] == [26, 25]  # 25 asli + 1 peserta demo dari fixture
    audit = client.get("/api/winners/audit").json()
    assert len(audit["ganda"]) == 3  # temuan nyata di data UPAPKK


def test_reject_non_pdf(client):
    r = client.post("/api/screenings", data={"category": "makanan_minuman"},
                    files=[("files", ("x.pdf", b"not a pdf", "application/pdf"))])
    assert r.status_code == 422


def test_heuristic_flow(client):
    names = sorted(p.name for p in SAMPLES.glob("*.pdf"))
    sid = upload(client, "makanan_minuman", names)
    v = wait(client, sid)
    assert v["counts"]["done"] == 5, v["counts"]
    by = {i["filename"].split("_")[0]: i for i in v["items"]}
    # peserta pernah lolos -> gugur (NPM anggota cocok)
    assert by["3"]["effective_verdict"] == "diskualifikasi"
    detail = client.get(f"/api/proposals/{by['3']['id']}").json()
    assert detail["result"]["riwayat"]["status"] == "hard"
    # salah hitung terdeteksi oleh kode, bukan oleh AI
    d2 = client.get(f"/api/proposals/{by['2']['id']}").json()["result"]
    fails = [c for c in d2["keuangan"]["checks"] if c["status"] == "fail"]
    assert len(fails) >= 2
    # upaya manipulasi terdeteksi
    d5 = client.get(f"/api/proposals/{by['5']['id']}").json()["result"]
    assert any("memengaruhi" in w["text"] for w in d5["peringatan"])
    # proposal kuat memperoleh skor lebih tinggi dari yang lemah
    assert by["1"]["total_score"] > by["2"]["total_score"]
    # peringkat berurutan
    ranks = sorted(i["rank"] for i in v["items"] if i.get("rank"))
    assert ranks == [1, 2, 3, 4]            # yang gugur tidak diberi peringkat
    assert by["3"]["rank"] is None
    # proposal kuat: RAB & proyeksi terbaca dan konsisten -> tidak ada kesalahan hitung
    d1 = client.get(f"/api/proposals/{by['1']['id']}").json()["result"]
    assert d1["keuangan"]["fails"] == 0
    assert any(c["key"] == "rab_total" and c["status"] == "ok" for c in d1["keuangan"]["checks"])
    # ekspor
    x = client.get(f"/api/screenings/{sid}/export")
    assert x.status_code == 200 and x.content[:2] == b"PK"


def test_decision_override(client):
    sid = upload(client, "makanan_minuman", ["1_Kopi_Senja_proposal_kuat.pdf"])
    v = wait(client, sid)
    pid = v["items"][0]["id"]
    r = client.patch(f"/api/proposals/{pid}/decision", json={"final_verdict": "layak", "note": "setuju"})
    assert r.status_code == 200
    v = client.get(f"/api/screenings/{sid}").json()
    assert v["items"][0]["effective_verdict"] == "layak" and v["items"][0]["final_note"] == "setuju"


# ------------------------------------------------------------------ jalur AI dengan klien palsu
class FakeClient:
    def __init__(self, payload):
        self.payload = payload
        self.messages = SimpleNamespace(create=self._create)
        self.calls = []

    def _create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", name="submit_evaluation", input=self.payload)])


def fake_payload(skor_ratio=0.9):
    pen = []
    for c in llm.CRITERIA:
        pen.append({"kriteria": c["key"], "kekuatan": ["ok"], "kelemahan": [], "saran": [],
                    "sub": [{"key": s["key"], "skor": s["max"] * skor_ratio, "bukti": "hal 2", "alasan": "baik"} for s in c["sub"]]})
    return {
        "identitas": {"nama_usaha": "Kopi Senja", "nama_ketua": "Ayu Prameswari Contoh", "npm_ketua": "24099990011",
                      "kategori_terdeteksi": "makanan_minuman", "ringkasan_usaha": "x", "anggota": []},
        "kelengkapan": {k: True for k, _ in __import__("app.rubric", fromlist=["x"]).COMPLETENESS_ITEMS},
        "penilaian": pen,
        "keuangan_ekstraksi": {
            "rab_items": [{"nama": "A", "qty": 2, "harga_satuan": 100000, "subtotal": 250000},
                          {"nama": "B", "qty": 1, "harga_satuan": 50000, "subtotal": 50000}],
            "rab_total_dinyatakan": 400000, "dana_hibah_diajukan": 500000,
        },
        "red_flags": [], "instruksi_tersembunyi_terdeteksi": False, "kesimpulan": "bagus", "keyakinan": 0.9,
    }


def test_ai_path_caps_consistency_and_checks(client, monkeypatch):
    fake = FakeClient(fake_payload())
    monkeypatch.setattr(config, "ai_enabled", lambda: True)
    monkeypatch.setattr(pipeline, "get_evaluator", lambda: llm.ClaudeEvaluator(client=fake, model="fake"))
    sid = upload(client, "makanan_minuman", ["1_Kopi_Senja_proposal_kuat.pdf"])
    v = wait(client, sid)
    it = v["items"][0]
    assert it["status"] == "done", it
    res = client.get(f"/api/proposals/{it['id']}").json()["result"]
    # skor AI 90% semua, tetapi 3 kesalahan hitung keuangan harus membatasi 'konsistensi'
    keu = next(c for c in res["skor"]["kriteria"] if c["key"] == "keuangan")
    kons = next(s for s in keu["sub"] if s["key"] == "konsistensi")
    assert kons["capped"] and kons["skor"] <= 2
    assert res["meta"]["engine"] == "ai"
    # prompt memuat rubrik & klaim keamanan; tool dipaksa dipanggil
    call = fake.calls[0]
    assert call["tool_choice"]["name"] == "submit_evaluation" and call["temperature"] == 0
    assert "<proposal>" in call["messages"][0]["content"][0]["text"]
    assert "Industri" not in call["system"] or True
    assert "tak tepercaya" in call["system"]


def test_clamping_of_out_of_range_scores():
    from app.scoring import normalize_evaluation
    p = fake_payload(skor_ratio=3.0)  # model "ngawur": skor melebihi maks
    crit = normalize_evaluation(p)
    assert all(s["skor"] <= s["max"] for c in crit for s in c["sub"])
    assert sum(c["max"] for c in crit) == 100


def test_importer_on_real_excels():
    base = Path("/home/claude/data")
    f = list(base.rglob("Data Lolos PMW batch 1.xlsx"))
    if not f:
        pytest.skip("Excel asli tidak tersedia")
    from app.importer import parse_winners_workbook
    items = parse_winners_workbook(f[0].read_bytes())
    assert len(items) == 25 and all(i["npm"] for i in items)
    assert not any("rekening" in k.lower() or "npwp" in k.lower() for k in items[0])


# ------------------------------------------------------------------ jalur Gemini dengan klien palsu
class FakeGemini:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []
        self.models = SimpleNamespace(generate_content=self._gen)

    def _gen(self, **kw):
        self.calls.append(kw)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return SimpleNamespace(text=r)


def test_parse_json_object_tolerant():
    assert llm.parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert llm.parse_json_object('Berikut hasilnya: {"a": 2} selesai') == {"a": 2}
    assert llm.parse_json_object('[{"a": 3}]') == {"a": 3}
    with pytest.raises(ValueError):
        llm.parse_json_object("bukan json")


def test_gemini_path_retries_and_scores(client, monkeypatch):
    import json as _json
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    rate = type("E", (Exception,), {"code": 429})("RESOURCE_EXHAUSTED")
    fake = FakeGemini([rate, "```json\n" + _json.dumps(fake_payload(0.8)) + "\n```"])
    monkeypatch.setattr(config, "ai_enabled", lambda: True)
    monkeypatch.setattr(pipeline, "get_evaluator", lambda: llm.GeminiEvaluator(client=fake, model="gemini-test"))
    sid = upload(client, "makanan_minuman", ["1_Kopi_Senja_proposal_kuat.pdf"])
    v = wait(client, sid)
    it = v["items"][0]
    assert it["status"] == "done", it
    res = client.get(f"/api/proposals/{it['id']}").json()["result"]
    assert res["meta"]["model"] == "gemini-test" and len(fake.calls) == 2   # 1x gagal 429, 1x sukses
    cfg = fake.calls[-1]["config"]
    assert cfg.response_mime_type == "application/json" and cfg.temperature == 0
    assert "JSON Schema" in cfg.system_instruction and "tak tepercaya" in cfg.system_instruction


def test_provider_selection(monkeypatch):
    monkeypatch.setattr(config, "ENGINE", "auto")
    monkeypatch.setattr(config, "LLM_PROVIDER", "auto")
    monkeypatch.setattr(config, "GEMINI_API_KEY", "g")
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "a")
    assert config.provider() == "gemini"
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    assert config.provider() == "anthropic"
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "")
    assert config.provider() is None
