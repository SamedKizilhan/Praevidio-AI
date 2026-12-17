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
from conversation.voice_agent import GOODBYE, is_skip, is_stop_request, parse_yes_no, plain_reasons  # noqa: E402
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


def _start(client, mode="keyword", opening="şikâyetim yok"):
    """New session with the opening question already answered (pass opening=None to answer it yourself)."""
    out = client.post("/sessions", json={"nlp_mode": mode}).json()
    sid = out["session_id"]

    def turn(text):
        r = client.post(f"/sessions/{sid}/turn", json={"text": text})
        assert r.status_code == 200, r.text
        return r.json()
    if opening is not None:
        turn(opening)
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
    assert "tek tek" in _said(turn("evet"))


def test_unclear_confirmation_is_not_a_yes(client):
    _, turn = _start(client)
    turn("38 yaşındayım, erkek.")
    turn("on beş senedir, günde bir paket.")
    out = turn("hmm")
    assert "'evet'" in _said(out) and "tek tek" not in _said(out)
    assert "tek tek" in _said(turn("evet"))


def test_persistent_cough_in_the_open_answer_is_recorded_not_skipped(client):
    sid, turn = _start(client, opening=None)
    out = turn("geçmeyen bir öksürüğüm var")
    assert out["messages"][0]["text"] == "Şikâyetlerinizi not ettim: öksürük."
    turn("38 yaşındayım, erkek.")
    turn("on beş senedir, günde bir paket.")
    out = turn("evet")
    assert out["messages"][-1]["text"] == "Nefes darlığı yaşıyor musunuz?"     # cough is not asked again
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


# ───────── the opening question (the conversation starts with the user's own complaint) ─────────

from nlp.symptom_extractor import extract_open_answer  # noqa: E402


@pytest.mark.parametrize("text,expected", [
    ("şikâyetim yok", {}),
    ("merhaba", {}),
    ("iki yıldır öksürüyorum, nefes darlığım var", {"COUGHING": 1, "SHORTNESS_OF_BREATH": 1}),       # not 2 years of smoking
    ("öksürüğüm var ama nefes darlığım yok", {"COUGHING": 1, "SHORTNESS_OF_BREATH": 0}),
    ("3 yıldır öksürüyorum ve sigara içiyorum", {"COUGHING": 1, "SMOKING": 1}),
    ("sigara içmiyorum ama 2 aydır öksürüyorum", {"COUGHING": 1, "SMOKING": 0, "_pack_years": 0}),
    ("62 yaşındayım erkek kardeşim kanserden öldü, halsizim", {"FATIGUE": 1, "_age_exact": 62, "AGE": 2}),  # not his sex,
    ("göğsümde ağrı var, kilo verdim", {"CHEST_PAIN": 1, "WEIGHT_LOSS": 1}),                               # not Ağrı
    ("babam akciğer kanserinden öldü, ben de öksürüyorum", {"COUGHING": 1, "FAMILY_HISTORY": 1}),
    ("ailemde akciğer kanseri yok, şikâyetim de yok", {"FAMILY_HISTORY": 0}),
    ("20 yıl tersanede çalıştım, nefes nefese kalıyorum", {"SHORTNESS_OF_BREATH": 1, "ASBESTOS": 1}),
    ("koah hastasıyım, öksürük ve balgam var", {"COUGHING": 1, "COPD": 1}),
    ("38 yaşındayım, erkek. 15 senedir günde bir paket sigara içiyorum, öksürüyorum",
     {"COUGHING": 1, "_age_exact": 38, "AGE": 0, "GENDER": 1, "SMOKING": 1, "_cigs_per_day": 20,
      "_years_smoked": 15, "_pack_years": 15.0}),
    ("izmir'de yaşıyorum, 55 yaşında kadınım, sigarayı 5 yıl önce bıraktım",
     {"_age_exact": 55, "AGE": 1, "GENDER": 0, "SMOKING": 0, "_years_quit": 5, "AIR_POLLUTION": 1, "_province": "İzmir"}),
])
def test_opening_answer_takes_only_what_was_said(text, expected):
    assert extract_open_answer(text, "keyword") == expected


def test_everything_said_at_the_opening_is_not_asked_again(client):
    sid, turn = _start(client, opening=None)
    out = turn("38 yaşındayım, erkek. 15 senedir günde bir paket sigara içiyorum, öksürüyorum. "
               "Babam akciğer kanserinden öldü.")
    texts = [m["text"] for m in out["messages"]]
    assert texts[0] == "Şikâyetlerinizi not ettim: öksürük."
    assert texts[1] == "Ayrıca not ettiklerim: ailenizde akciğer kanseri öyküsü."
    assert texts[-1].startswith("Şunları not ettim: 38 yaşındasınız, erkeksiniz, 15 yıldır günde 1 paket")
    assert out["options"] == ["Evet", "Hayır"]
    asked = [turn("evet")["messages"][-1]["text"]]                 # first missing symptom
    for _ in range(9):
        asked.append(turn("hayır")["messages"][-1]["text"])
    joined = " | ".join(asked)
    assert "öksürük şikâyetiniz" not in joined and "akrabalarınızda" not in joined      # said at the opening
    for must in ("Nefes darlığı", "Göğüs ağrınız", "hırıltı", "halsizlik", "kan tükürdüğünüz", "kilo kaybınız",
                 "meslek gruplarından", "KOAH", "Hangi ilde"):
        assert must in joined, must                                                     # everything else is asked
    assert client.get(f"/sessions/{sid}").json()["evidence"]["FAMILY_HISTORY"] == 1


def test_nothing_useful_at_the_opening_means_everything_is_asked(client):
    sid, turn = _start(client, opening=None)
    out = turn("erkek kardeşim kanserden öldü")                    # no symptom, not his own sex, cancer type unknown
    assert "Yaşınızı ve cinsiyetinizi" in out["messages"][-1]["text"]
    ev = client.get(f"/sessions/{sid}").json()["evidence"]
    assert "GENDER" not in ev and "FAMILY_HISTORY" not in ev


def test_quick_reply_options_follow_the_question(client):
    out = client.post("/sessions", json={"nlp_mode": "keyword"}).json()
    sid = out["session_id"]
    turn = lambda t: client.post(f"/sessions/{sid}/turn", json={"text": t}).json()
    assert out["options"] == ["Şikâyetim yok"]
    assert turn("Şikâyetim yok")["options"] == []                              # age and sex: free answer
    out = turn("45")
    assert "Cinsiyetinizi" in out["messages"][-1]["text"] and out["options"] == ["Kadın", "Erkek"]
    assert turn("Erkek")["options"] == ["İçiyorum", "Bıraktım", "Hiç içmedim"]
    out = turn("Hiç içmedim")
    assert "hiç sigara içmediniz" in out["messages"][-1]["text"] and out["options"] == ["Evet", "Hayır"]
    out = turn("Evet")
    assert out["messages"][-1]["text"].endswith("öksürük şikâyetiniz var mı?")
    assert out["options"] == ["Evet", "Hayır", "Bilmiyorum"]


# ───────── result page and progress bar (interface pass, December 2026) ─────────
def test_progress_grows_with_every_step_and_ends_at_one(client):
    out = client.post("/sessions", json={"nlp_mode": "keyword"}).json()
    sid = out["session_id"]
    turn = lambda t: client.post(f"/sessions/{sid}/turn", json={"text": t}).json()
    seen = [out["progress"]]
    for answer in ["şikâyetim yok", "62 yaşındayım erkeğim", "günde bir paket 30 yıldır içiyorum", "evet",
                   "hayır", "bilmiyorum", "hayır", "hayır", "hayır", "hayır", "hayır",      # seven symptoms
                   "hayır", "hayır", "hayır", "İzmir"]:
        out = turn(answer)
        seen.append(out["progress"])
    assert out["status"] == "finished"
    assert seen[0] == 0 and seen[-1] == 1
    assert seen == sorted(seen) and all(0 <= p <= 1 for p in seen)
    assert seen[5] > seen[4] and seen[6] > seen[5]                 # a skipped ("bilmiyorum") question still counts


def test_progress_starts_ahead_when_the_opening_answer_says_a_lot(client):
    _, short = _start(client, opening=None)
    _, long = _start(client, opening=None)
    assert long("38 yaşındayım, erkek. 15 senedir günde bir paket sigara içiyorum, öksürüyorum. "
                "Babam akciğer kanserinden öldü.")["progress"] > short("şikâyetim yok")["progress"]


@pytest.mark.parametrize("reason,plain", [
    ("≥40 yaş ve 2 açıklanamayan semptom (NICE NG12)", "40 yaşın üzerindesiniz ve açıklanamayan 2 belirtiniz var"),
    ("≥40 yaş, sigara öyküsü ve en az bir açıklanamayan semptom (NICE NG12)",
     "40 yaşın üzerindesiniz, sigara öykünüz ve en az bir açıklanamayan belirtiniz var"),
    ("Hemoptizi (kan tükürme) — acil değerlendirme gerektiren alarm belirtisi",
     "Kan tükürme, kısa sürede hekim değerlendirmesi gerektiren bir belirtidir"),
    ("Belirti tablonuz, hekimlerin kısa sürede değerlendirme önerdiği düzeyin üzerinde (model tahmini)",
     "Belirti tablonuz, hekimlerin kısa sürede değerlendirme önerdiği düzeyin üzerinde"),
])
def test_urgent_reasons_in_plain_words(reason, plain):
    assert plain_reasons([reason]) == [plain]


def test_result_gives_plain_reasons_and_the_summary_speaks_them(client):
    _, turn = _start(client, opening="sürekli öksürüyorum ve nefes darlığım var")
    out = None
    for answer in ["62 yaşındayım erkeğim", "günde bir paket 30 yıldır içiyorum", "evet",
                   "hayır", "hayır", "hayır", "hayır", "hayır", "hayır", "hayır", "hayır", "İzmir"]:
        out = turn(answer)
    assert out["status"] == "finished"
    res = out["result"]
    assert res["urgent_assessment"] is True and res["urgent_reasons_plain_tr"]
    assert len(res["urgent_reasons_plain_tr"]) == len(res["urgent_reasons_tr"])
    for plain in res["urgent_reasons_plain_tr"]:
        assert "≥" not in plain and "NICE" not in plain and "semptom" not in plain
        assert plain in _said(out)                                  # the spoken summary uses the same sentences
    msg = res["screening"]["message_tr"]                            # 62, 30 pack-years, current smoker: eligible
    assert res["screening"]["eligible"] is True and "LDCT" not in msg and "ADAY" not in msg
    assert "tarama ölçütlerini karşılıyor" in msg and "30 paket-yıl" in msg
    # smoking projection as numbers for the screen: both belong to the same age, shown in the card's heading
    assert res["projection_age"] == 67 and res["projection_continue_6y"] > res["projection_quit_6y"] > 0
    tr = lambda x: (f"{x:.2f}" if x < 10 else f"{x:.1f}").replace(".", ",")
    assert f"%{tr(res['projection_continue_6y'])}" in res["projection_message_tr"]
    assert f"%{tr(res['projection_quit_6y'])}" in res["projection_message_tr"]


def test_never_smoker_has_no_smoking_projection(client):
    _, turn = _start(client)
    out = None
    for answer in ["45 yaşında kadınım", "hiç içmedim", "evet"] + ["hayır"] * 10 + ["Ankara"]:
        out = turn(answer)
    assert out["status"] == "finished"
    res = out["result"]
    assert res["projection_age"] is None and res["projection_continue_6y"] is None and res["projection_message_tr"] is None


def test_interface_ids_used_by_the_script_exist_in_the_page():
    import re
    web = ROOT / "src" / "web"
    page, script = (web / "index.html").read_text(encoding="utf-8"), (web / "app.js").read_text(encoding="utf-8")
    ids = set(re.findall(r'\$\("([a-z0-9-]+)"\)', script))
    missing = sorted(i for i in ids if f'id="{i}"' not in page)
    assert not missing, missing
    icons = set(re.findall(r'icon\("([a-z]+)"\)', script)) | {"keyboard", "mic"}
    assert all(f'id="i-{i}"' in page for i in icons)
    assert not re.search(r"[\U0001F300-\U0001FAFF☀-➿]", page + script)    # one icon set, no emoji


# ───────── phone trial of 3 December 2026, 23:19 (voice, llm mode) ─────────
PHONE_OPENING = "biraz nefes alırken hırıltı oluyor, bir de fazla öksürüyorum. son zamanlarda halsizliğim var."


@pytest.fixture
def llm_that_reads_too_much(monkeypatch):
    """A language model that turns "nefes alırken hırıltı" into shortness of breath as well, and answers 0 for
    every symptom it does not find (so a symptom that was only touched on comes back as "absent")."""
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
            out = {v: (0 if se.symptom_negated(v, text) else kw.get(v, 0)) for v in se.SYMPTOM_VARIABLES}
            if "nefes al" in text and "hırıltı" in text:
                out["SHORTNESS_OF_BREATH"] = 1
            out.update(GENDER=kw.get("GENDER"), AGE_EXACT=kw.get("_age_exact"), SMOKING=kw.get("SMOKING"),
                       CIGARETTES_PER_DAY=kw.get("_cigs_per_day"), YEARS_SMOKED=kw.get("_years_smoked"))
            return NS(choices=[NS(message=NS(content=json.dumps(out)))])

    monkeypatch.setattr(openai, "OpenAI", Fake)
    monkeypatch.setattr(se, "OPENAI_API_KEY", "test-key")


def test_llm_alone_cannot_add_a_symptom_at_the_opening(client, llm_that_reads_too_much):
    assert extract_open_answer(PHONE_OPENING, "llm") == {"COUGHING": 1, "WHEEZING": 1, "FATIGUE": 1}
    sid, turn = _start(client, mode="llm", opening=None)
    out = turn(PHONE_OPENING)
    assert out["messages"][0]["text"] == "Şikâyetlerinizi not ettim: öksürük, hırıltı, halsizlik."
    turn("otuz beş yaşındayım, erkek."); turn("on beş yıldır içiyorum, günde bir paket.")
    out = turn("evet")
    assert out["messages"][-1]["text"] == "Nefes darlığı yaşıyor musunuz?"       # asked, not assumed
    assert "SHORTNESS_OF_BREATH" not in client.get(f"/sessions/{sid}").json()["evidence"]


def test_llm_zero_needs_an_explicit_denial_at_the_opening(llm_that_reads_too_much):
    # "nefes" is in the sentence, but the user did not say that he has no shortness of breath
    assert "SHORTNESS_OF_BREATH" not in extract_open_answer("nefes alırken öksürüyorum", "llm")
    assert extract_open_answer("öksürüyorum ama nefes darlığım yok", "llm") == {"COUGHING": 1, "SHORTNESS_OF_BREATH": 0}


def test_client_releases_the_microphone_and_clears_old_audio():
    """The result summary kept playing into the next session, and the microphone stayed on after the result."""
    import re
    script = (ROOT / "src" / "web" / "app.js").read_text(encoding="utf-8")
    finished = script.split('if (data.status === "finished") {', 1)[1].split("return;", 1)[0]
    assert "releaseMic()" in finished and "cancelRecording()" in finished
    restart = script.split("function restart() {", 1)[1].split("\n}", 1)[0]
    assert "resetPlayer()" in restart and "releaseMic()" in restart
    start = script.split("async function startSession(mode) {", 1)[1].split("\n}", 1)[0]
    assert "resetPlayer()" in start
    assert not re.search(r'\$\("player"\)\.play\(\)', script)        # never "play whatever is still loaded"


@pytest.mark.parametrize("text", ["bir aydır öksürüğüm ve göğüs ağrım var", "göğsümde ağrı var", "göğüs ağrılarım oluyor",
                                  "göğsüm ağrıyor"])
def test_everyday_ways_of_saying_chest_pain(text):
    """Found while preparing the usability cards (17 December 2026): "göğüs ağrım var" was not recognised."""
    assert extract_open_answer(text, "keyword").get("CHEST_PAIN") == 1
    assert extract_open_answer("öksürüyorum ama göğüs ağrım yok", "keyword") == {"COUGHING": 1, "CHEST_PAIN": 0}


def test_microphone_opens_before_the_question_ends_and_early_speech_is_not_noise():
    """17 December 2026, first outside user: people answer the moment the question stops. The recording used to
    start only after the audio file had ended, and speech during the first 300 ms was measured as room noise,
    which raised the threshold above the speech and discarded the answer."""
    script = (ROOT / "src" / "web" / "app.js").read_text(encoding="utf-8")
    assert "prerollMs" in script and "startRecording(true, true)" in script        # armed while the question plays
    assert "if (!preroll) stopAudio();" in script                                   # the question is not cut off
    assert "if (S.playing) { t0 = now; lastVoice = now; return; }" in script        # the clock starts when it ends
    assert "rms > Math.max(VAD.speechLevel" in script and "S.noiseFloor" in script  # speech is not taken for noise
