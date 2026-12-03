# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Guards added after the voice trial of 3 December 2026 (browser, llm mode), in which the agent kept asking
about smoking. What went wrong, and what these tests pin down:

  * "on beş senedir" contains "nedir", so every such answer was taken for a side question and swallowed;
    in llm mode the language model then answered it and invented questions of its own
  * "böyle" contains "öyle", so "hayır, ben böyle bir şey demedim" counted as unclear, and an unclear
    answer to the confirmation counted as a yes
  * "geçmeyen" contains "geç", so "geçmeyen öksürük" counted as "skip this question"
  * on silent audio the speech-to-text model returned its own prompt, which was parsed as the answer
  * there was no way to end a conversation
"""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from api import server  # noqa: E402
from conversation import clarify  # noqa: E402
from conversation.voice_agent import GOODBYE, is_skip, is_stop_request, parse_yes_no  # noqa: E402
from stt.whisper_stt import _echoes_prompt  # noqa: E402

SMOKE_HINT = ("Akciğer kanseri risk anketi. Terimler: öksürük, balgam, kan tükürme, hemoptizi, nefes darlığı, "
              "hırıltı, göğüs ağrısı, halsizlik, kilo kaybı, sigara, paket, bıraktım, KOAH, amfizem, kronik bronşit, "
              "evet, hayır, bilmiyorum. Kullanıcı sigara kullanımını anlatıyor, örneğin günde yarım paket, günde bir "
              "paket, on beş yıldır, on yıl önce bıraktım, hiç içmedim.")


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    import conversation.transcript as tr
    saved, server.API_TOKEN = server.API_TOKEN, ""
    saved_dir, tr.TRANSCRIPT_DIR = tr.TRANSCRIPT_DIR, tmp_path_factory.mktemp("conversations")
    with TestClient(server.app) as c:
        yield c
    server.API_TOKEN, tr.TRANSCRIPT_DIR = saved, saved_dir


def _start(client, mode="keyword"):
    out = client.post("/sessions", json={"nlp_mode": mode}).json()
    sid = out["session_id"]

    def turn(text):
        r = client.post(f"/sessions/{sid}/turn", json={"text": text})
        assert r.status_code == 200, r.text
        return r.json()
    return sid, turn


def _said(out) -> str:
    return " ".join(m["text"] for m in out["messages"])


# ───────── word boundaries ─────────

@pytest.mark.parametrize("text", [
    "on beş senedir, günde bir paket.", "içiyorum, on beş senedir.", "üç senedir bıraktım",
    "söyledim ya, on beş senedir günde bir paket içiyorum.", "iki sene önce bıraktım",
])
def test_senedir_is_an_answer_not_a_side_question(text):
    assert not clarify.is_side_question(text)


@pytest.mark.parametrize("text", ["paket-yıl nedir", "nedir bu?", "KOAH ne demek", "neden soruyorsunuz"])
def test_real_side_questions_still_detected(text):
    assert clarify.is_side_question(text)


@pytest.mark.parametrize("text,expected", [
    ("hayır, ben böyle bir şey demedim ki.", False), ("hayır, öyle değil", False), ("böyle", None),
    ("evet", True), ("evet doğru", True), ("öyle", True), ("hayır", False), ("yok", False),
    ("var ama çok değil", True), ("evet var", True), ("bilmem", None), ("", None),
])
def test_yes_no(text, expected):
    assert parse_yes_no(text) is expected


@pytest.mark.parametrize("text,expected", [
    ("geçmeyen bir öksürüğüm var", False), ("daha önce akciğer rahatsızlığı geçirmedim", False),
    ("geçen hafta başladı", False), ("geç", True), ("bunu geçelim", True), ("bilmiyorum", True),
    ("emin değilim", True), ("atla", True),
])
def test_skip(text, expected):
    assert is_skip(text) is expected


@pytest.mark.parametrize("text,expected", [
    ("kapat.", True), ("Kapat", True), ("görüşmeyi bitir lütfen", True), ("bitirmek istiyorum", True),
    ("tamam, görüşmeyi sonlandır", True), ("kapıyı kapat dedim", False), ("sigarayı bıraktım", False),
    ("evet", False), ("öksürüğüm bitmiyor", False),
])
def test_stop_request(text, expected):
    assert is_stop_request(text) is expected


# ───────── the language model may explain, never ask ─────────

def test_llm_side_answer_cannot_ask_questions(monkeypatch):
    monkeypatch.setattr(clarify, "_llm_answer", lambda u, q: (
        "Sigara içmek akciğer sağlığınızı olumsuz etkileyebilir. Günlük kaç paket içtiğinizi öğrenebilir miyim?"))
    a = clarify.answer_side_question("sigara zararlı mı ki?", "Sigara kullanıyor musunuz?", nlp_mode="llm")
    assert a == "Sigara içmek akciğer sağlığınızı olumsuz etkileyebilir."
    monkeypatch.setattr(clarify, "_llm_answer", lambda u, q: "Daha önce akciğer hastalığı geçirdiniz mi?")
    a = clarify.answer_side_question("sigara zararlı mı ki?", "Göğüs ağrınız var mı?", nlp_mode="llm")
    assert "?" not in a and a


# ───────── speech-to-text echoing its prompt ─────────

@pytest.mark.parametrize("text,expected", [
    ("akciğer kanseri risk anketi. terimler: öksürük, balgam, kan tükürme, hemoptizi, nefes darlığı", True),
    ("kullanıcı sigara kullanımını anlatıyor, örneğin günde yarım paket, günde bir paket, on beş yıldır", True),
    ("on beş yıldır günde bir paket içiyorum", False), ("on yıl önce bıraktım", False),
    ("günde yarım paket", False), ("hiç içmedim", False), ("öksürük ve balgam var, kan tükürme yok", False),
])
def test_prompt_echo(text, expected):
    assert _echoes_prompt(text, SMOKE_HINT) is expected


def test_audio_turn_shows_what_the_user_said_without_annotations(client, monkeypatch):
    import stt.whisper_stt as stt
    monkeypatch.setattr(stt, "transcribe_audio", lambda path, language="tr", prompt="": {
        "text": "38 yaşındayım, erkek. günde bir paket [sigara kullanımı, ~20 adet/gün] içiyorum"})
    sid = client.post("/sessions", json={"nlp_mode": "keyword"}).json()["session_id"]
    j = client.post(f"/sessions/{sid}/turn-audio", files={"file": ("c.webm", b"\x00" * 2048, "audio/webm")}).json()
    assert j["heard"] == "38 yaşındayım, erkek. günde bir paket içiyorum"


# ───────── the conversation itself ─────────

@pytest.mark.parametrize("mode", ["keyword", "llm"])
def test_smoking_answer_with_senedir_is_understood_at_once(client, mode, request):
    if mode == "llm":
        request.getfixturevalue("llm_that_omits_smoking_status")
    _, turn = _start(client, mode)
    turn("38 yaşındayım, erkek.")
    out = turn("on beş senedir, günde bir paket.")
    said = _said(out)
    assert "tam alamadım" not in said and "Sigara kullanıyor musunuz" not in said
    assert "15 yıldır günde 1 paket sigara içiyorsunuz" in said and said.rstrip().endswith("Doğru mu?")


@pytest.fixture
def llm_that_omits_smoking_status(monkeypatch):
    """A language model that returns the dose but leaves the status empty when the user does not say 'içiyorum'."""
    import json
    from types import SimpleNamespace as NS

    import nlp.symptom_extractor as se
    import openai

    class Fake:
        def __init__(self, *a, **k):
            self.chat = self.completions = self

        def create(self, model=None, messages=None, **k):
            text = messages[-1]["content"].rsplit('Patient statement: "', 1)[-1].rstrip().rstrip('"')
            kw = se.extract_keywords(text)
            out = {"GENDER": kw.get("GENDER"), "AGE_EXACT": kw.get("_age_exact"), "SMOKING": None,
                   "CIGARETTES_PER_DAY": None, "YEARS_SMOKED": None}
            return NS(choices=[NS(message=NS(content=json.dumps(out)))])

    monkeypatch.setattr(openai, "OpenAI", Fake)
    monkeypatch.setattr(se, "OPENAI_API_KEY", "test-key")


def test_no_at_the_confirmation_asks_what_was_wrong(client):
    _, turn = _start(client)
    turn("38 yaşındayım, erkek.")
    turn("on beş senedir, günde bir paket.")
    out = turn("hayır, ben böyle bir şey demedim ki.")
    assert "hangisi yanlıştı" in _said(out)
    out = turn("günde yarım paket içiyorum")
    assert "Düzelttim" in _said(out) and "günde 10 adet" in _said(out)
    assert "şikâyetleriniz" in _said(turn("evet"))


def test_unclear_confirmation_is_not_a_yes(client):
    _, turn = _start(client)
    turn("38 yaşındayım, erkek.")
    turn("on beş senedir, günde bir paket.")
    out = turn("hmm")
    assert "'evet'" in _said(out) and "şikâyetleriniz" not in _said(out)
    assert "şikâyetleriniz" in _said(turn("evet"))


def test_persistent_cough_in_the_open_answer_is_recorded_not_skipped(client):
    sid, turn = _start(client)
    turn("38 yaşındayım, erkek.")
    turn("on beş senedir, günde bir paket.")
    turn("evet")
    out = turn("geçmeyen bir öksürüğüm var")
    assert "öksürük" not in out["messages"][-1]["text"].lower()        # not asked again
    assert client.get(f"/sessions/{sid}").json()["evidence"].get("COUGHING") == 1


def test_saying_kapat_ends_the_conversation(client):
    sid, turn = _start(client)
    turn("38 yaşındayım, erkek.")
    out = turn("kapat.")
    assert out["status"] == "ended" and out["messages"][-1]["text"] == GOODBYE and out["result"] is None
    assert client.post(f"/sessions/{sid}/turn", json={"text": "evet"}).status_code == 409
    assert "kullanıcı tarafından sonlandırıldı" in client.get(f"/sessions/{sid}/transcript.txt").text


def test_end_button_endpoint(client):
    sid, turn = _start(client)
    turn("38 yaşındayım, erkek.")
    r = client.post(f"/sessions/{sid}/end")
    assert r.status_code == 200 and r.json()["status"] == "ended"
    assert client.post(f"/sessions/{sid}/end").json()["status"] == "ended"          # idempotent
    assert client.post(f"/sessions/{sid}/turn", json={"text": "evet"}).status_code == 409
    assert client.post("/sessions/yok/end").status_code == 404
