# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Spoken output (found in the voice trial of 3 December 2026):

  * "Hiç kan tükürdüğünüz oldu mu?" was shown but never spoken: a synthesis cut short in November had left a
    768-byte file in the audio cache, and the cache served it ever since. The cache now checks a file before
    using it and re-synthesises a broken one; new audio is written to a temporary file first.
  * Decimals such as "0,27" were mispronounced. Numbers are now sent to the speech model as words, while the
    screen and the transcript keep the digits.
"""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from api import server  # noqa: E402
from conversation import voice_agent  # noqa: E402
from conversation.speech_text import number_to_words, speakable  # noqa: E402

QUESTION = "Hiç kan tükürdüğünüz oldu mu?"


@pytest.mark.parametrize("n,words", [
    (0, "sıfır"), (1, "bir"), (11, "on bir"), (27, "yirmi yedi"), (100, "yüz"), (101, "yüz bir"),
    (999, "dokuz yüz doksan dokuz"), (1000, "bin"), (1001, "bin bir"), (2000, "iki bin"), (10000, "on bin"),
    (12345, "on iki bin üç yüz kırk beş"), (100000, "yüz bin"), (1000000, "bir milyon"),
])
def test_number_to_words(n, words):
    assert number_to_words(n) == words


@pytest.mark.parametrize("text,spoken", [
    ("tahmini riskiniz yüzde 0,27; bu, tarama eşiğinin altında.",
     "tahmini riskiniz yüzde sıfır virgül yirmi yedi; bu, tarama eşiğinin altında."),
    ("10.000 kişiden yaklaşık 27 kişinin önümüzdeki 6 yılda", "on bin kişiden yaklaşık yirmi yedi kişinin önümüzdeki altı yılda"),
    ("bu sayı yaklaşık 1,1; yani riskiniz yaşıtlarınızın yaklaşık 24 katı.",
     "bu sayı yaklaşık bir virgül bir; yani riskiniz yaşıtlarınızın yaklaşık yirmi dört katı."),
    ("%6,6 ve %0,05", "yüzde altı virgül altı ve yüzde sıfır virgül sıfır beş"),
    ("50–80 yaş arasında 20 paket-yıl", "elli ile seksen yaş arasında yirmi paket-yıl"),
    ("yaklaşık 0,5 paket eder", "yaklaşık sıfır virgül beş paket eder"),
    ("42 yaşındasınız, 15 yıl boyunca günde 1 paket", "kırk iki yaşındasınız, on beş yıl boyunca günde bir paket"),
    ("gerekirse 112'ye başvurun", "gerekirse yüz on iki'ye başvurun"),
    ("yani PM2.5 hava kirliliği", "yani PM2.5 hava kirliliği"),            # part of a name: left alone
    (QUESTION, QUESTION),                                                   # no number: unchanged
])
def test_numbers_are_spoken_as_words(text, spoken):
    assert speakable(text) == spoken


@pytest.fixture
def channel(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_agent, "PROCESSED_DATA_DIR", tmp_path)
    ch = voice_agent.Channel("api")
    ch.sent = []
    return ch


def _synth(sizes):
    """A fake synthesiser that writes files of the given sizes, one per call."""
    sizes = list(sizes)

    def synthesize(self, text, out):
        self.sent.append(text)
        out.write_bytes(b"\x00" * sizes.pop(0))
        return True
    return synthesize


def test_truncated_cache_file_is_replaced(channel, monkeypatch):
    bad = channel._cache_path(QUESTION)
    bad.write_bytes(b"\x00" * 768)                                         # the file found on 3 December
    monkeypatch.setattr(voice_agent.Channel, "_synthesize", _synth([30000]))
    out = channel.audio_for(QUESTION)
    assert out == bad and out.stat().st_size == 30000 and channel.sent == [QUESTION]
    assert channel.audio_for(QUESTION) == out and len(channel.sent) == 1   # a sound file is served from the cache


def test_truncated_synthesis_is_retried_and_never_cached(channel, monkeypatch):
    monkeypatch.setattr(voice_agent.Channel, "_synthesize", _synth([768, 30000]))
    assert channel.audio_for(QUESTION).stat().st_size == 30000 and len(channel.sent) == 2
    monkeypatch.setattr(voice_agent.Channel, "_synthesize", _synth([768, 768]))
    other = "Göğüs ağrınız var mı?"
    assert channel.audio_for(other) is None
    assert not channel._cache_path(other).exists() and not list(channel._cache_path(other).parent.glob("*.part"))


def test_speech_model_gets_words_but_cache_follows_the_sentence(channel, monkeypatch):
    monkeypatch.setattr(voice_agent.Channel, "_synthesize", _synth([90000, 90000]))
    a = channel.audio_for("Tahmini riskiniz yüzde 0,27; bu, tarama eşiğinin altında.")
    b = channel.audio_for("Tahmini riskiniz yüzde 0,28; bu, tarama eşiğinin altında.")
    assert channel.sent[0] == "Tahmini riskiniz yüzde sıfır virgül yirmi yedi; bu, tarama eşiğinin altında."
    assert a != b


def test_tts_endpoint_heals_a_broken_cache_file(tmp_path, monkeypatch):
    monkeypatch.setattr(voice_agent, "PROCESSED_DATA_DIR", tmp_path)
    monkeypatch.setattr(server, "API_TOKEN", "")
    with TestClient(server.app) as client:
        ch = server.STATE["tts_channel"]
        ch.sent = []
        monkeypatch.setattr(type(ch), "_synthesize", _synth([200000]))
        out = client.post("/sessions", json={"nlp_mode": "keyword", "tts": True}).json()
        url, text = out["messages"][0]["audio_url"], out["messages"][0]["text"]
        ch._cache_path(text).write_bytes(b"\x00" * 768)
        r = client.get(url)
        assert r.status_code == 200 and len(r.content) == 200000 and r.headers["content-type"] == "audio/mpeg"
