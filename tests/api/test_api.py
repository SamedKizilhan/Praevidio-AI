# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Praevidio AI — API uçtan uca testleri (OpenAI çağrısı yapmaz: keyword modu, STT taklit edilir)

Çalıştırma:  python -m pytest tests/api -q      (veya: make api-test)
"""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from api import server  # noqa: E402

# Ajanın sorduğu sırayla kullanıcı cevapları (62 yaş aktif içici senaryosu). Görüşme açık şikâyet sorusuyla başlar.
ANSWERS = [
    "sürekli öksürüyorum ve nefes darlığım var",   # açılış: açık uçlu şikâyet
    "62 yaşındayım erkeğim",                       # yaş + cinsiyet
    "günde bir paket 30 yıldır içiyorum",          # sigara
    "evet",                                        # demografi onayı
    "hayır",                                       # göğüs ağrısı
    "bilmiyorum",                                  # hırıltı → atlanır
    "evet",                                        # halsizlik
    "hayır",                                       # kan tükürme
    "hayır",                                       # kilo kaybı
    "hayır",                                       # aile öyküsü
    "hayır",                                       # meslek
    "hayır",                                       # KOAH
    "İzmir",                                       # il
]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    import conversation.transcript as tr
    saved, server.API_TOKEN = server.API_TOKEN, ""   # .env'deki PRAEVIDIO_API_TOKEN testleri etkilemesin
    saved_dir, tr.TRANSCRIPT_DIR = tr.TRANSCRIPT_DIR, tmp_path_factory.mktemp("conversations")
    with TestClient(server.app) as c:
        yield c
    server.API_TOKEN, tr.TRANSCRIPT_DIR = saved, saved_dir


def _run_conversation(client, answers, model="v3"):
    r = client.post("/sessions", json={"model": model, "nlp_mode": "keyword"})
    assert r.status_code == 200, r.text
    out = r.json()
    sid = out["session_id"]
    assert out["status"] == "awaiting_input"
    assert "şikâyetleriniz" in out["messages"][0]["text"] and out["options"] == ["Şikâyetim yok"]
    turns = 0
    for a in answers:
        if out["status"] != "awaiting_input":
            break
        r = client.post(f"/sessions/{sid}/turn", json={"text": a})
        assert r.status_code == 200, r.text
        out = r.json()
        turns += 1
    return sid, out, turns


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    j = r.json()
    assert j["status"] == "ok" and "v3" in j["models"]


def test_full_conversation_v3(client):
    sid, out, turns = _run_conversation(client, ANSWERS)
    assert out["status"] == "finished", out
    assert turns == len(ANSWERS)
    res = out["result"]
    assert res["model_version"] == "v3"
    assert res["alarm"]["level"] == "urgent"            # ≥40 yaş + öksürük + nefes darlığı
    assert res["risk_6y_factors"] > 1.5                  # 62y, 30 py aktif içici → tarama adayı
    assert res["risk_level_factors"] in ("moderate", "high")
    assert res["screening"]["eligible"] is True          # USPSTF: 50–80 yaş, ≥20 py
    assert "Değerlendirmeniz tamamlandı" in out["messages"][-1]["text"]
    # durum ve kanıt
    s = client.get(f"/sessions/{sid}").json()
    ev = s["evidence"]
    assert ev["AGE"] == 2 and ev["SMOKING"] == 1 and ev["_pack_years"] == 30
    assert ev["COUGHING"] == 1 and ev["SHORTNESS_OF_BREATH"] == 1 and "WHEEZING" not in ev  # "bilmiyorum"
    assert ev["COPD"] == 0 and ev["_province"] == "İzmir"
    assert len([t for t in s["transcript"] if t["role"] == "user"]) == len(ANSWERS)
    # rapor
    if res["report_url"]:
        rr = client.get(res["report_url"])
        assert rr.status_code == 200 and len(rr.content) > 1000


def test_v2_model_has_no_copd_question(client):
    answers = [a for i, a in enumerate(ANSWERS) if i != 11]   # KOAH cevabını çıkar
    sid, out, _ = _run_conversation(client, answers, model="v2")
    assert out["status"] == "finished", out
    assert out["result"]["model_version"] == "v2"
    assert out["result"]["risk_6y_factors"] is None


def test_turn_after_finish_is_rejected(client):
    sid, out, _ = _run_conversation(client, ANSWERS)
    r = client.post(f"/sessions/{sid}/turn", json={"text": "merhaba"})
    assert r.status_code == 409


def test_unknown_session_404(client):
    assert client.post("/sessions/yok/turn", json={"text": "x"}).status_code == 404
    assert client.get("/tts/0000000000000000.mp3").status_code == 404


def test_audio_turn_uses_hint(client, monkeypatch):
    import stt.whisper_stt as stt
    seen = {}

    def fake_transcribe(path, language="tr", prompt=""):
        seen["prompt"] = prompt
        seen["exists"] = Path(path).exists()
        return {"text": "62 yaşındayım erkeğim"}       # açılış cevabında yaş ve cinsiyet de söylenebilir

    monkeypatch.setattr(stt, "transcribe_audio", fake_transcribe)
    r = client.post("/sessions", json={"nlp_mode": "keyword", "tts": True})
    out = r.json()
    assert out["messages"][0]["audio_url"].startswith("/tts/")
    r = client.post(f"/sessions/{out['session_id']}/turn-audio",
                    files={"file": ("cevap.m4a", b"\x00" * 2048, "audio/mp4")})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["heard"] == "62 yaşındayım erkeğim"
    assert seen["exists"] and "şikâyetlerini" in seen["prompt"]  # ajanın STT ipucu iletildi
    assert "Sigara" in j["messages"][0]["text"]                 # yaş ve cinsiyet alındı → sıradaki eksik soru


def test_pwa_is_served(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (301, 302, 307) and r.headers["location"].endswith("/app/")
    r = client.get("/app/")
    assert r.status_code == 200 and "Praevidio" in r.text and "app.js" in r.text
    for f in ("app.js", "styles.css", "sw.js", "icons/icon-192.png"):
        assert client.get(f"/app/{f}").status_code == 200, f
    m = client.get("/app/manifest.webmanifest")
    assert m.status_code == 200 and m.json()["start_url"] == "/app/"


def test_token_required_when_configured(client, monkeypatch):
    monkeypatch.setattr(server, "API_TOKEN", "gizli")
    assert client.post("/sessions", json={}).status_code == 401
    r = client.post("/sessions", json={"nlp_mode": "keyword"}, headers={"Authorization": "Bearer gizli"})
    assert r.status_code == 200


def test_side_question_is_answered_then_question_repeated(client):
    """Kullanıcının bildirdiği durum: onay sorusunda '5 paket-yıl ne demek?' → açıkla, sonra tekrar sor."""
    r = client.post("/sessions", json={"nlp_mode": "keyword"})
    sid = r.json()["session_id"]
    opening = r.json()["messages"][-1]["text"]
    assert "şikâyet" in opening and not opening.endswith("?")
    out = client.post(f"/sessions/{sid}/turn", json={"text": "KOAH ne demek?"}).json()
    assert "solunum fonksiyon" in out["messages"][0]["text"]
    assert out["messages"][-1]["text"] == opening            # soru işaretsiz istem de doğru tekrarlanır
    client.post(f"/sessions/{sid}/turn", json={"text": "şikâyetim yok"})
    client.post(f"/sessions/{sid}/turn", json={"text": "45 yaşındayım erkeğim"})
    out = client.post(f"/sessions/{sid}/turn", json={"text": "günde 10 tane, yaklaşık 10 yıldır içiyorum"}).json()
    confirm = out["messages"][-1]["text"]
    # onay cümlesi kullanıcının söylediği biçimde; "paket-yıl" terimi yok (15 Kas 2026 geri bildirimi)
    assert "10 yıldır günde 10 adet sigara içiyorsunuz" in confirm and "paket-yıl" not in confirm
    assert confirm.endswith("Doğru mu?")
    out = client.post(f"/sessions/{sid}/turn", json={"text": "5 paket-yıl ne demek ki?"}).json()
    texts = [m["text"] for m in out["messages"]]
    assert out["status"] == "awaiting_input"
    assert "20 sigara" in texts[0] and "0,5 paket" in texts[0] and "yaklaşık 5 paket-yıl hesapladım" in texts[0]   # kişiselleştirilmiş
    assert texts[-1] == confirm                                                         # aynı soru tekrar
    out = client.post(f"/sessions/{sid}/turn", json={"text": "neden soruyorsunuz?"}).json()
    assert "teyit" in out["messages"][0]["text"] and out["messages"][-1]["text"] == confirm
    out = client.post(f"/sessions/{sid}/turn", json={"text": "evet"}).json()           # akış devam eder
    assert "tek tek" in out["messages"][0]["text"]
    out = client.post(f"/sessions/{sid}/turn", json={"text": "o ne demek?"}).json()      # "geçmeyen öksürük"
    assert "üç hafta" in out["messages"][0]["text"]
    s = client.get(f"/sessions/{sid}").json()
    assert s["evidence"]["_pack_years"] == 5


def test_transcript_saved_downloadable_and_replayable(client, monkeypatch):
    """Görüşme agent:/user: satırlarıyla diske yazılır, indirilebilir, yeniden oynatılınca aynı akışı verir."""
    import stt.whisper_stt as stt
    from conversation.transcript import parse
    from conversation.replay import replay
    monkeypatch.setattr(stt, "transcribe_audio", lambda path, language="tr", prompt="": {"text": ANSWERS[0]})
    r = client.post("/sessions", json={"nlp_mode": "keyword", "client": "pwa-voice"}).json()
    sid = r["session_id"]
    client.post(f"/sessions/{sid}/turn-audio", files={"file": ("c.m4a", b"\x00" * 2048, "audio/mp4")})
    for a in ANSWERS[1:]:
        out = client.post(f"/sessions/{sid}/turn", json={"text": a}).json()
    assert out["status"] == "finished"
    t = client.get(f"/sessions/{sid}/transcript.txt")
    assert t.status_code == 200 and "attachment" in t.headers["content-disposition"]
    txt = t.text
    assert txt.startswith("# Praevidio konuşma kaydı") and "kanal: pwa-voice" in txt
    assert "# ses → STT\nuser: " + ANSWERS[0] in txt                  # sesli cevap işaretli
    assert "# --- sonuç ---" in txt and '"_pack_years": 30' in txt
    rec = parse(txt)
    assert [x["text"] for x in rec["turns"] if x["role"] == "user"] == ANSWERS
    assert sum(1 for x in rec["turns"] if x["role"] == "agent") >= len(ANSWERS)
    # diskteki dosya = indirilen metin
    import conversation.transcript as tr
    assert (tr.TRANSCRIPT_DIR / f"{sid}.txt").read_text(encoding="utf-8") == txt
    # yeniden oynatma: aynı cevaplar → birebir aynı konuşma
    rp = replay(txt + "# beklenen: _pack_years=30\n# beklenen: alarm=urgent\n# beklenen: bitti=true\n")
    assert rp["finished"] and not rp["diff"] and not rp["fails"], (rp["diff"], rp["fails"])


@pytest.mark.parametrize("answer", ["45 yaş erkek", "45 erkek", "kırk beş yaşında erkeğim", "yaşım 45, erkeğim"])
def test_age_understood_in_short_forms(client, answer):
    """15 Kas 2026 telefon denemesi: '45 yaş erkek' anlaşılmıyor, yaş üç kez soruluyordu."""
    sid = client.post("/sessions", json={"nlp_mode": "keyword"}).json()["session_id"]
    out = client.post(f"/sessions/{sid}/turn", json={"text": "şikâyetim yok"}).json()
    assert "Yaşınızı ve cinsiyetinizi" in out["messages"][-1]["text"] and out["options"] == []
    out = client.post(f"/sessions/{sid}/turn", json={"text": answer}).json()
    assert "Sigara kullanıyor musunuz" in out["messages"][-1]["text"], out["messages"]
    assert out["options"] == ["İçiyorum", "Bıraktım", "Hiç içmedim"]
    ev = client.get(f"/sessions/{sid}").json()["evidence"]
    assert ev["_age_exact"] == 45 and ev["AGE"] == 0 and ev["GENDER"] == 1


def test_bare_number_is_age_only_for_the_age_question(client):
    sid = client.post("/sessions", json={"nlp_mode": "keyword"}).json()["session_id"]
    client.post(f"/sessions/{sid}/turn", json={"text": "şikâyetim yok"})
    out = client.post(f"/sessions/{sid}/turn", json={"text": "erkeğim"}).json()
    assert "Yaşınızı tam alamadım" in out["messages"][-1]["text"] and "'45'" in out["messages"][-1]["text"]
    out = client.post(f"/sessions/{sid}/turn", json={"text": "45"}).json()
    assert "Sigara kullanıyor musunuz" in out["messages"][-1]["text"]
    out = client.post(f"/sessions/{sid}/turn", json={"text": "18 yaşında başladım, günde bir paket, 27 yıldır"}).json()
    ev = client.get(f"/sessions/{sid}").json()["evidence"]
    assert ev["_age_exact"] == 45, "sigaraya başlama yaşı kişinin yaşını ezmemeli"
    assert "27 yıldır günde 1 paket sigara içiyorsunuz" in out["messages"][-1]["text"]


@pytest.mark.parametrize("smoke,expected", [
    ("günde 1 paket 10 yıl", "10 yıldır günde 1 paket sigara içiyorsunuz"),
    ("günde 15 tane 20 yıldır içiyorum", "20 yıldır günde 15 adet sigara içiyorsunuz"),
    ("hiç içmedim", "hiç sigara içmediniz"),
    ("günde bir paket 20 yıl içtim, 5 yıl önce bıraktım", "20 yıl boyunca günde 1 paket sigara içtiniz ve 5 yıl önce bıraktınız"),
])
def test_confirmation_repeats_what_user_said(client, smoke, expected):
    sid = client.post("/sessions", json={"nlp_mode": "keyword"}).json()["session_id"]
    client.post(f"/sessions/{sid}/turn", json={"text": "şikâyetim yok"})
    client.post(f"/sessions/{sid}/turn", json={"text": "45 yaşında erkeğim"})
    out = client.post(f"/sessions/{sid}/turn", json={"text": smoke}).json()
    confirm = out["messages"][-1]["text"]
    assert confirm.startswith("Şunları not ettim: 45 yaşındasınız, erkeksiniz, ") and expected in confirm, confirm
    assert "paket-yıl" not in confirm


def test_client_log_lands_in_transcript(client):
    sid = client.post("/sessions", json={"nlp_mode": "keyword", "client": "pwa-voice"}).json()["session_id"]
    r = client.post(f"/sessions/{sid}/client-log", json={"text": "ses kaydı atıldı (ölçüm kör): ctx=suspended maxRms=0.0000"})
    assert r.status_code == 200
    assert "# istemci: ses kaydı atıldı (ölçüm kör): ctx=suspended" in client.get(f"/sessions/{sid}/transcript.txt").text
    assert client.post("/sessions/yok/client-log", json={"text": "x"}).status_code == 404


# ───────── llm modu (OpenAI taklit edilir) ─────────

class _FakeLLM:
    """15 Kas 2026 telefon denemesindeki LLM davranışını taklit eder: anılmayan belirtilere 0 döndürür ve
    yaş grubunu yanlış verir (41 yaş → AGE=1)."""

    def __init__(self, *a, **k):
        self.chat = self
        self.completions = self

    def create(self, model=None, messages=None, **k):
        import json as _json
        from types import SimpleNamespace as NS
        from nlp.symptom_extractor import extract_keywords, SYMPTOM_VARIABLES, symptom_negated
        text = messages[-1]["content"].rsplit('Patient statement: "', 1)[-1].rstrip().rstrip('"')
        kw = extract_keywords(text)
        # anılmayan → 0 (hatalı ama gerçekçi); açıkça inkâr edilen → 0 (doğru)
        out = {v: (0 if symptom_negated(v, text) else kw.get(v, 0)) for v in SYMPTOM_VARIABLES}
        for k_ in ("GENDER", "SMOKING", "FAMILY_HISTORY", "ASBESTOS"):
            out[k_] = kw.get(k_)
        out["AGE"] = 1 if kw.get("_age_exact") else None                # bilerek yanlış grup
        out["AGE_EXACT"] = kw.get("_age_exact")
        out["CIGARETTES_PER_DAY"] = kw.get("_cigs_per_day")
        out["YEARS_SMOKED"] = kw.get("_years_smoked")
        out["YEARS_SINCE_QUIT"] = kw.get("_years_quit")
        out["PROVINCE"] = kw.get("_province")
        return NS(choices=[NS(message=NS(content=_json.dumps(out)))])


@pytest.fixture
def fake_llm(monkeypatch):
    import openai
    import nlp.symptom_extractor as se
    monkeypatch.setattr(openai, "OpenAI", _FakeLLM)
    monkeypatch.setattr(se, "OPENAI_API_KEY", "test-key")


def test_llm_mode_asks_unmentioned_symptoms_and_fixes_age_group(client, fake_llm):
    """Telefon denemesi (llm modu): anılmayan 4 belirti sorulmadan 'yok' kaydedildi (kan tükürme dahil),
    41 yaş '55–59' grubuna yazıldı, 'yirmi paket' sorgulanmadı."""
    sid = client.post("/sessions", json={"nlp_mode": "llm"}).json()["session_id"]
    turn = lambda t: client.post(f"/sessions/{sid}/turn", json={"text": t}).json()
    out = turn("öksürüyorum, biraz nefes darlığı var. normalin üstünde bir halsizlik de yaşıyorum.")
    assert "öksürük, nefes darlığı, halsizlik" in out["messages"][0]["text"]
    turn("kırk bir yaşındayım, erkeğim.")
    out = turn("günde yirmi paket, beş yıl.")
    assert "Günde 20 paket olarak anladım; bu çok yüksek görünüyor" in out["messages"][-1]["text"]
    out = turn("yarım paket")
    assert "5 yıldır günde 10 adet sigara içiyorsunuz" in out["messages"][-1]["text"]
    out = turn("evet")
    asked = [out["messages"][-1]["text"]]
    assert "Göğüs ağrınız var mı?" in asked[0], out["messages"]         # sorulmayan belirtiler tek tek sorulur
    for _ in range(3):
        asked.append(turn("hayır")["messages"][-1]["text"])
    assert any("kan tükürdüğünüz" in q for q in asked) and any("kilo kaybınız" in q for q in asked), asked
    ev = client.get(f"/sessions/{sid}").json()["evidence"]
    assert ev["AGE"] == 0 and ev["_age_exact"] == 41                    # grup kesin yaştan türetilir
    assert ev["_cigs_per_day"] == 10 and ev["COUGHING"] == 1 and ev["HEMOPTYSIS"] == 0


def test_llm_mode_accepts_explicit_denial_of_a_mentioned_symptom(client, fake_llm):
    sid = client.post("/sessions", json={"nlp_mode": "llm"}).json()["session_id"]
    turn = lambda t: client.post(f"/sessions/{sid}/turn", json={"text": t}).json()
    turn("nefes darlığım var ama öksürüğüm yok")
    turn("50 yaşında kadınım"); turn("hiç içmedim")
    out = turn("evet")
    ev = client.get(f"/sessions/{sid}").json()["evidence"]
    assert ev["SHORTNESS_OF_BREATH"] == 1 and ev["COUGHING"] == 0
    assert "Göğüs ağrınız var mı?" in out["messages"][-1]["text"]       # öksürük tekrar sorulmadı, sıradaki soruldu


@pytest.mark.parametrize("no_answer,follow_up,expected", [
    ("hayır, iki paket değil, yarım paket", None, "Düzelttim: 45 yaşındasınız, erkeksiniz, 5 yıldır günde 10 adet sigara içiyorsunuz. Doğru mu?"),
    ("hayır", "kırk altı yaşındayım", "Düzelttim: 46 yaşındasınız, erkeksiniz, 5 yıldır günde 2 paket sigara içiyorsunuz. Doğru mu?"),
])
def test_correction_in_same_sentence_and_reconfirmation(client, no_answer, follow_up, expected):
    sid = client.post("/sessions", json={"nlp_mode": "keyword"}).json()["session_id"]
    turn = lambda t: client.post(f"/sessions/{sid}/turn", json={"text": t}).json()
    turn("şikâyetim yok"); turn("45 yaşında erkeğim"); turn("günde 2 paket 5 yıl")
    out = turn(no_answer)
    if follow_up:
        assert out["messages"][-1]["text"] == "Peki, hangisi yanlıştı? Doğrusunu söyler misiniz?"
        out = turn(follow_up)
    assert out["messages"][-1]["text"] == expected
    out = turn("evet")
    assert "tek tek" in out["messages"][0]["text"] and "öksürük" in out["messages"][-1]["text"]


def test_stt_text_keeps_turkish_i(monkeypatch):
    from stt.whisper_stt import post_process_medical_terms
    assert post_process_medical_terms("İstanbul. IĞDIR") == "istanbul. ığdır"


@pytest.mark.parametrize("text,var,mentioned,negated", [
    ("öksürüğüm var", "COUGHING", True, False),
    ("öksürüğüm yok", "COUGHING", True, True),
    ("öksürmüyorum", "COUGHING", True, True),
    ("öksürük ve nefes darlığı yok", "COUGHING", True, True),
    ("öksürük ve nefes darlığı yok", "SHORTNESS_OF_BREATH", True, True),
    ("öksürüğüm var ama nefes darlığım yok", "COUGHING", True, False),
    ("öksürüğüm var ama nefes darlığım yok", "SHORTNESS_OF_BREATH", True, True),
    ("kilo vermedim", "WEIGHT_LOSS", True, True),
    ("kan tükürmedim", "HEMOPTYSIS", True, True),
    ("göğsüm ağrıyor, çabuk yoruluyorum", "CHEST_PAIN", True, False),
    ("göğsüm ağrıyor, çabuk yoruluyorum", "HEMOPTYSIS", False, False),
])
def test_symptom_mention_and_negation(text, var, mentioned, negated):
    from nlp.symptom_extractor import symptom_mentioned, symptom_negated
    assert symptom_mentioned(var, text) is mentioned and symptom_negated(var, text) is negated


def test_keyword_mode_open_question_understands_denial(client):
    sid = client.post("/sessions", json={"nlp_mode": "keyword"}).json()["session_id"]
    turn = lambda t: client.post(f"/sessions/{sid}/turn", json={"text": t}).json()
    turn("öksürüğüm var ama nefes darlığım yok")
    turn("50 yaşında kadınım"); turn("hiç içmedim")
    out = turn("evet")
    ev = client.get(f"/sessions/{sid}").json()["evidence"]
    assert ev["COUGHING"] == 1 and ev["SHORTNESS_OF_BREATH"] == 0
    assert "Göğüs ağrınız var mı?" in out["messages"][-1]["text"]
