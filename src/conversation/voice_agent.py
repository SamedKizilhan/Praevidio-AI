# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Praevidio AI - Cascade Konuşmalı Risk Değerlendirme Ajanı
==========================================================
Etkileşimli (karşılıklı konuşmalı) bir oturum yürütür:

  Karşılama → Demografi (yaş/cinsiyet/sigara) → Semptomlar (sırayla)
  → Yeni risk faktörleri (aile öyküsü / meslek / il) → Risk skoru
  → Sesli özet → PDF rapor

Mimari: CASCADE (STT → LLM/keyword slot çıkarımı → TTS).
OpenAI Realtime yerine cascade tercih edildi; yapılandırılmış anket için
daha kontrollü, loglanabilir, ucuz ve demo'da tekrarlanabilir
(gerekçe: docs/architecture.md).

İki kanal:
  --channel text   : klavyeden yaz / ekrana yazdır (her ortamda çalışır, test için)
  --channel voice  : mikrofondan kaydet (Whisper STT) + OpenAI TTS ile seslendir

Kullanım:
  python src/conversation/voice_agent.py --channel text
  python src/conversation/voice_agent.py --channel voice --nlp-mode llm
  python src/conversation/voice_agent.py --channel text --model v2   # eski model

v3 akışı (Güz 2026): açık uçlu şikâyet sorusu → yalnız eksik belirtiler tek tek,
"bilmiyorum" ile atlama, demografi onayı/düzeltme, KOAH sorusu, iki katmanlı
sesli özet (6 yıllık tarama riski + belirti alarmı). Model: hybrid_bayesian_network_v3.
"""

import sys
import argparse
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from config import (
    OPENAI_API_KEY, NLP_MODE, PROCESSED_DATA_DIR,
    TTS_MODEL, TTS_VOICE, TTS_SPEED, TTS_PROVIDER, EDGE_TTS_VOICE,
    REC_AUTOSTOP, REC_SILENCE_THRESHOLD, REC_SILENCE_SECONDS, REC_WARMUP_SEC,
)
from nlp.symptom_extractor import (
    extract_symptoms, resolve_air_pollution, extract_province, extract_open_answer
)
from stt.whisper_stt import post_process_medical_terms
from conversation.clarify import is_side_question, answer_side_question, MAX_SIDE_QUESTIONS
from conversation.transcript import TranscriptWriter, LoggingChannel, new_session_id
from conversation.speech_text import speakable


# ──────────────────────────────────────────────
# Ücretsiz Türkçe nöral TTS (Microsoft Edge sesleri) — opsiyonel sağlayıcı
# ──────────────────────────────────────────────

def synthesize_edge(text: str, out: Path, voice: str = "tr-TR-EmelNeural") -> bool:
    """edge-tts ile sentez (pip install edge-tts). Anahtar gerektirmez, ana dili Türkçe sesler.
    Not: resmî olmayan bir istemcidir; demo/dinleme testi için uygundur, üretimde Azure Speech."""
    try:
        import asyncio
        import edge_tts
    except ImportError:
        print("   ⚠️  edge-tts kurulu değil: pip install edge-tts  (ya da PRAEVIDIO_TTS_PROVIDER=openai)")
        return False
    try:
        asyncio.run(edge_tts.Communicate(text, voice).save(str(out)))
        return out.exists() and out.stat().st_size > 0
    except Exception as e:
        print(f"   ⚠️  Edge TTS sentez atlandı: {e}", flush=True)
        return False


# ──────────────────────────────────────────────
# Sesli/Yazılı kanal soyutlaması
# ──────────────────────────────────────────────

class Channel:
    """Konuşma kanalı: say() = sistemin konuşması, listen() = kullanıcıdan girdi."""

    def __init__(self, mode: str = "text"):
        self.mode = mode  # "text" | "voice"
        self._oai = None  # tek seferlik OpenAI istemcisi (bağlantı havuzu sızmasın)
        self.options = []  # beklenen cevap için hazır seçenekler (istemcide düğme olarak gösterilir)

    def set_options(self, options):
        self.options = list(options or [])

    def _client(self):
        if self._oai is None:
            from openai import OpenAI
            self._oai = OpenAI(api_key=OPENAI_API_KEY, timeout=20)
        return self._oai

    def say(self, text: str):
        print(f"\n🤖 {text}", flush=True)
        if self.mode == "voice":
            self._tts(text)

    def listen(self, stt_hint: str = "") -> str:
        if self.mode == "voice":
            return self._record_and_transcribe(stt_hint)
        # text kanal
        try:
            return input("   🗣️  > ").strip()
        except EOFError:
            return ""

    # --- Voice yardımcıları ---
    def _cache_path(self, text: str) -> Path:
        """Önbellek anahtarı SESLENDİRİLEN metne göredir (sayılar yazıyla; bkz. speech_text.speakable)."""
        import hashlib
        voice_id = EDGE_TTS_VOICE if TTS_PROVIDER == "edge" else f"{TTS_MODEL}|{TTS_VOICE}|{TTS_SPEED}"
        key = hashlib.sha1(
            f"{TTS_PROVIDER}|{voice_id}|{speakable(text)}".encode("utf-8")
        ).hexdigest()[:16]
        d = PROCESSED_DATA_DIR / "tts_cache"
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{key}.mp3"

    def _synthesize(self, text: str, out: Path) -> bool:
        """Metni seçili TTS sağlayıcısıyla sentezleyip `out` dosyasına yazar. Başarı: True.
        Sağlayıcı config.TTS_PROVIDER: "openai" | "edge" (ücretsiz Türkçe nöral ses)."""
        if TTS_PROVIDER == "edge":
            return synthesize_edge(text, out, EDGE_TTS_VOICE)
        try:
            kwargs = dict(model=TTS_MODEL, voice=TTS_VOICE, input=text,
                          response_format="mp3")
            if TTS_MODEL.startswith("tts-1") and abs(TTS_SPEED - 1.0) > 1e-6:
                kwargs["speed"] = TTS_SPEED   # speed yalnızca tts-1/tts-1-hd'de var
            with self._client().audio.speech.with_streaming_response.create(**kwargs) as resp:
                resp.stream_to_file(str(out))
            return out.exists() and out.stat().st_size > 0
        except Exception as e:
            print(f"   ⚠️  TTS sentez atlandı: {e}", flush=True)
            return False

    # Sağlam bir ses dosyası karakter başına en az bu kadar bayttır (gerçek dosyalar ~900 B/karakter).
    # Yarıda kesilmiş bir sentez (3 Ara 2026: "Hiç kan tükürdüğünüz oldu mu?" için 768 baytlık dosya haftalarca
    # önbellekten sunuldu, soru hiç seslendirilmedi) bu eşiğin altında kalır.
    MIN_AUDIO_BYTES, MIN_AUDIO_BYTES_PER_CHAR = 1500, 100

    def _audio_ok(self, path: Path, text: str) -> bool:
        try:
            return path.stat().st_size >= max(self.MIN_AUDIO_BYTES, self.MIN_AUDIO_BYTES_PER_CHAR * len(speakable(text)))
        except OSError:
            return False

    def audio_for(self, text: str):
        """Metnin ses dosyası: önbellekte sağlam bir kopya varsa o; yoksa (ya da bozuksa) yeniden sentezlenir.
        Sentez geçici dosyaya yapılır ve ancak sağlamsa önbelleğe taşınır. Başarısızsa None."""
        import os
        out = self._cache_path(text)
        if self._audio_ok(out, text):
            return out
        tmp = out.with_suffix(".part")
        for _ in range(2):                                  # bozuk çıktıda bir kez daha dene
            if self._synthesize(speakable(text), tmp) and self._audio_ok(tmp, text):
                os.replace(tmp, out)
                return out
        try:
            tmp.unlink()
        except OSError:
            pass
        print(f"   ⚠️  TTS: sağlam ses üretilemedi: {text[:50]!r}", flush=True)
        return None

    def prewarm(self, texts):
        """Sabit istemleri önceden sentezleyip diske önbellekler (demo'da anında oynar).
        Zoom/yavaş internet gecikmesini ve takılmaları büyük ölçüde ortadan kaldırır."""
        if self.mode != "voice":
            return
        if TTS_PROVIDER == "openai" and (not OPENAI_API_KEY or OPENAI_API_KEY.startswith("sk-your")):
            return
        missing = [t for t in dict.fromkeys(texts) if t and not self._audio_ok(self._cache_path(t), t)]
        if not missing:
            return
        print(f"   🔥 TTS önbelleği ısıtılıyor ({len(missing)} istem)…", flush=True)
        for t in missing:
            self.audio_for(t)
        print("   ✅ TTS önbelleği hazır.", flush=True)

    def _tts(self, text: str):
        """Doğal sesle seslendir. Sabit istemler diskten ANINDA oynar; yenileri
        bir kez sentezlenip önbelleğe alınır. macOS'ta afplay ile çalınır."""
        if TTS_PROVIDER == "openai" and (not OPENAI_API_KEY or OPENAI_API_KEY.startswith("sk-your")):
            return
        try:
            cached = self.audio_for(text)
            if cached is None:
                return
            subprocess.run(["afplay", str(cached)], check=False, timeout=120)
        except Exception as e:
            print(f"   ⚠️  TTS atlandı (akış sürüyor): {e}", flush=True)

    def _record_and_transcribe(self, stt_hint: str = "") -> str:
        from stt.whisper_stt import transcribe_audio
        audio = self._record()
        if not audio:
            return input("   🗣️  (ses alınamadı, yazınız) > ").strip()
        try:
            return transcribe_audio(audio, prompt=stt_hint)["text"]
        except Exception as e:
            print(f"   ⚠️  STT hatası: {e}")
            return ""

    def _record(self, max_seconds: int = 60) -> str:
        """
        Mikrofondan kaydeder. İKİ mod:
          • Varsayılan (güvenilir): baştan SONUNA kadar TAM kaydeder, ses HİÇ kırpılmaz;
            kullanıcı ENTER'a basınca durur. Mikrofon açılış gecikmesi için kısa ısınma
            payı bırakılır, böylece "Konuşabilirsiniz" yazısı çıkınca kayıt gerçekten açıktır.
          • Otomatik durma (PRAEVIDIO_REC_AUTOSTOP=1): konuşma bitince sessizlikte kendi durur.
            (Baş kırpmasını önlemek için hassas eşik kullanılır; gürültülü ortamda Whisper'ı
            zorlayabilir, o yüzden varsayılan KAPALI.)
        """
        import os
        import time
        import shutil
        import signal
        import sys
        import select
        import subprocess
        from datetime import datetime
        from config import PROCESSED_DATA_DIR

        if shutil.which("rec") is None:
            print("   ⚠️  Ses kaydı için 'sox' gerekli (brew install sox). Şimdilik yazınız.")
            return ""

        rec_dir = PROCESSED_DATA_DIR / "recordings"
        rec_dir.mkdir(parents=True, exist_ok=True)
        out = str(rec_dir / f"rec_{datetime.now():%Y%m%d_%H%M%S}.wav")

        cmd = ["rec", "-q", out, "rate", "16000", "channels", "1", "trim", "0", str(max_seconds)]
        if REC_AUTOSTOP:
            # baştan TAM kaydet; yalnızca SONDA uzun sessizlikte dur (baş KIRPILMAZ)
            cmd = ["rec", "-q", out, "rate", "16000", "channels", "1",
                   "silence", "1", "0.1", "0%",
                   "1", str(REC_SILENCE_SECONDS), REC_SILENCE_THRESHOLD,
                   "trim", "0", str(max_seconds)]

        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        # Mikrofon gerçekten açılana kadar kısa bekle (sync sorununu önler)
        time.sleep(REC_WARMUP_SEC)
        if REC_AUTOSTOP:
            print("   🔴 Konuşabilirsiniz… bitince kendi duracak (ya da ENTER).", flush=True)
        else:
            print("   🔴 Konuşabilirsiniz… bitince ENTER'a basın.", flush=True)

        stdin_ok = sys.stdin is not None and sys.stdin.isatty()
        while proc.poll() is None:
            if stdin_ok and select.select([sys.stdin], [], [], 0.2)[0]:
                sys.stdin.readline()                 # ENTER → durdur/erken bitir
                proc.send_signal(signal.SIGINT)
                break
            elif not stdin_ok:
                try:
                    proc.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

        if os.path.exists(out) and os.path.getsize(out) > 1000:
            print("   ⏹️  Kayıt alındı.", flush=True)
            return out
        print("   ⚠️  Kayıt çok kısa/boş.")
        return ""


# ──────────────────────────────────────────────
# Yes/No (evet/hayır) Türkçe ayrıştırma
# ──────────────────────────────────────────────

_YES = ["evet", "var", "oluyor", "olur", "doğru", "öyle", "hı hı", "tabii",
        "kesinlikle", "aynen", "mevcut", "çalıştım", "çalışıyorum"]
_NO = ["hayır", "yok", "olmuyor", "değil", "yoktur", "asla", "hiç",
       "bulunmuyor", "çalışmadım"]


_WORD_START = r"(?<![a-zçğıöşü0-9])"


def _tr_lower(text: str) -> str:
    return (text or "").replace("İ", "i").replace("I", "ı").lower().replace("̇", "")


def _has_word(words, t: str) -> bool:
    """Kelime BAŞINDA eşleşme: "böyle" içindeki "öyle" evet değildir, "geçmeyen" içindeki "geç" atlama değildir."""
    import re
    return any(re.search(_WORD_START + re.escape(w), t) for w in words)


def parse_yes_no(text: str):
    """'evet' → True, 'hayır' → False, belirsiz → None. Cümle 'evet'/'hayır' ile başlıyorsa o belirler
    ("hayır, ben böyle bir şey demedim" → hayır)."""
    import re
    t = _tr_lower(text)
    yes, no = _has_word(_YES, t), _has_word(_NO, t)
    if yes and no:
        lead = re.match(r"[\s\W]*(evet|hayır|yok|var)(?![a-zçğıöşü])", t)
        return None if not lead else lead.group(1) in ("evet", "var")
    if yes:
        return True
    if no:
        return False
    return None


# "Bilmiyorum / emin değilim / geç" → alan GÖZLENMEMİŞ bırakılır, tekrar sorulmaz
_SKIP = ["bilmiyorum", "bilemiyorum", "emin değilim", "hatırlamıyorum",
         "cevap vermek istemiyorum", "söylemek istemiyorum", "fikrim yok"]
# Tek başına söylendiğinde atlama; "geçmeyen öksürük", "geçen hafta", "geçirmedim" atlama DEĞİLDİR
_SKIP_WHOLE = ["geç", "geçelim", "geçin", "geçiniz", "atla", "atlayalım", "pas", "sonraki soru", "sonrakine geç"]


def is_skip(text: str) -> bool:
    import re
    t = _tr_lower(text)
    if _has_word(_SKIP, t):
        return True
    return any(re.search(_WORD_START + re.escape(w) + r"(?![a-zçğıöşü])", t) for w in _SKIP_WHOLE)


# Görüşmeyi bitirme isteği: yalnız cümlenin TAMAMI bu ifadelerden biriyse (cevabın içinde geçen "kapat" sayılmaz)
_STOP = {"kapat", "kapatın", "kapatalım", "bitir", "bitirin", "bitirelim", "durdur", "durdurun", "sonlandır",
         "sonlandırın", "çıkış", "çık", "iptal", "iptal et", "vazgeçtim", "yeter", "görüşmeyi bitir",
         "görüşmeyi kapat", "görüşmeyi sonlandır", "görüşmeyi durdur", "görüşmeyi bitirelim",
         "bitirmek istiyorum", "kapatmak istiyorum", "durmak istiyorum", "çıkmak istiyorum",
         "devam etmek istemiyorum", "görüşmeyi bitirmek istiyorum", "görüşmeyi sonlandırmak istiyorum"}
GOODBYE = "Görüşmeyi sonlandırıyorum. Dilediğiniz zaman yeniden başlayabilirsiniz."


class ConversationEnded(Exception):
    """Kullanıcı görüşmeyi yarıda bitirdi (sesli/yazılı 'kapat' ya da istemcideki 'Bitir' düğmesi)."""


def is_stop_request(text: str) -> bool:
    import re
    t = re.sub(r"[^a-zçğıöşü ]", " ", _tr_lower(text))
    t = re.sub(r"\b(lütfen|artık|tamam|şimdi)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip() in _STOP


# ──────────────────────────────────────────────
# Sıralı semptom soruları
# ──────────────────────────────────────────────

SYMPTOM_QUESTIONS = [
    ("COUGHING", "Son zamanlarda geçmeyen bir öksürük şikâyetiniz var mı?"),
    ("SHORTNESS_OF_BREATH", "Nefes darlığı yaşıyor musunuz?"),
    ("CHEST_PAIN", "Göğüs ağrınız var mı?"),
    ("WHEEZING", "Solunumunuzda hırıltı oluyor mu?"),
    ("FATIGUE", "Sık sık yorgunluk veya halsizlik hissediyor musunuz?"),
    ("HEMOPTYSIS", "Hiç kan tükürdüğünüz oldu mu?"),
    ("WEIGHT_LOSS", "Son dönemde istemsiz kilo kaybınız oldu mu?"),
]
_SYMPTOM_LABELS = {
    "COUGHING": "öksürük", "SHORTNESS_OF_BREATH": "nefes darlığı", "CHEST_PAIN": "göğüs ağrısı",
    "WHEEZING": "hırıltı", "FATIGUE": "halsizlik", "HEMOPTYSIS": "kan tükürme",
    "WEIGHT_LOSS": "kilo kaybı",
}

# Görüşme açık bir soruyla başlar: kullanıcı önce kendi şikâyetini anlatır; söylenenler not edilir ve
# değinilmeyen her belirti ve risk etkeni sonradan tek tek sorulur.
OPENING = ("Merhaba, ben Praevidio. Akciğer sağlığınızla ilgili birkaç soru soracağım. Önce sizi dinleyeyim: "
           "son haftalarda sizi rahatsız eden şikâyetleriniz neler? Örneğin öksürük, nefes darlığı, göğüs ağrısı "
           "ya da halsizlik. Yoksa 'şikâyetim yok' diyebilirsiniz.")
OPENING_HINT = ("Kullanıcı şikâyetlerini anlatıyor: öksürük, balgam, kan tükürme, nefes darlığı, "
                "hırıltı, göğüs ağrısı, halsizlik, kilo kaybı; ya da şikâyeti yok diyor.")
YES_NO = ["Evet", "Hayır", "Bilmiyorum"]

# Demo'da değişmeyen istemler — başlangıçta önceden seslendirilip önbelleğe alınır
# (string'ler say() çağrılarıyla birebir aynı olmalı ki önbelleğe düşsünler).
STATIC_TTS_PROMPTS = [q for _, q in SYMPTOM_QUESTIONS] + [
    OPENING,
    "Şimdi sizi biraz tanıyayım. Yaşınızı ve cinsiyetinizi belirtir misiniz?",
    "Sigara kullanıyor musunuz? Kullanıyorsanız ya da bıraktıysanız, "
    "günde kaç adet ve kaç yıl içtiğinizi de söyler misiniz?",
    "Yaklaşık kaç yıl boyunca sigara içtiniz?",
    "Teşekkürler. Şimdi size bazı belirtileri sırayla soracağım. "
    "Lütfen 'evet' ya da 'hayır' şeklinde yanıtlayın.",
    "Sizi tam anlayamadım; lütfen 'evet' ya da 'hayır' deyin.",
    "Birinci derece akrabalarınızda (anne, baba, kardeş) "
    "akciğer kanseri öyküsü var mı?",
    "Şu meslek gruplarından birinde uzun süre çalıştınız mı: "
    "inşaat, yıkım, tersane, maden, yalıtım, oto tamir, "
    "çimento veya eternit fabrikası?",
    "Hangi ilde yaşıyorsunuz?",
    "İlinizi tam alamadım; yaşadığınız ili tekrar söyler misiniz?",
    "Sigarayı kaç yıl önce bıraktınız?",
    "Sigara kullanım durumunuzu tam alamadım. İçiyor musunuz, "
    "bıraktınız mı, yoksa hiç içmediniz mi?",
    "Kaç yıl önce bıraktığınızı tam alamadım; tekrar söyler misiniz?",
    # v3 akışı
    "Şimdi birkaç belirtiyi tek tek soracağım. Lütfen 'evet', 'hayır' ya da "
    "'bilmiyorum' şeklinde yanıtlayın.",
    "Doktorunuz size KOAH, amfizem veya kronik bronşit tanısı koydu mu?",
    "Peki, hangisi yanlıştı? Doğrusunu söyler misiniz?",
    "Anladım, düzelttim.",
    "Peki daha önce hiç sigara içtiniz mi?",
    "Sizi tam anlayamadım; daha önce içtiniz mi, hiç içmediniz mi?",
    "Günde ortalama kaç adet sigara içiyorsunuz ya da içiyordunuz?",
]


# ──────────────────────────────────────────────
# Ajan
# ──────────────────────────────────────────────

def plain_reasons(reasons) -> list:
    """Kısa sürede hekim gerekçeleri — hekim raporundaki kısa biçimden ("≥40 yaş ve 2 açıklanamayan semptom
    (NICE NG12)") kullanıcının anlayacağı cümleye. Sesli özet ve sonuç ekranı aynı metni kullanır."""
    import re
    out = []
    for r in reasons or []:
        r = re.sub(r"≥40 yaş ve (\d+) açıklanamayan semptom", r"40 yaşın üzerindesiniz ve açıklanamayan \1 belirtiniz var", r)
        r = r.replace("≥40 yaş, sigara öyküsü ve en az bir açıklanamayan semptom",
                      "40 yaşın üzerindesiniz, sigara öykünüz ve en az bir açıklanamayan belirtiniz var")
        r = r.replace("Hemoptizi (kan tükürme) — acil değerlendirme gerektiren alarm belirtisi",
                      "Kan tükürme, kısa sürede hekim değerlendirmesi gerektiren bir belirtidir")
        out.append(r.replace(" (NICE NG12)", "").replace(" (model tahmini)", ""))
    return out


def _tr_pct(x: float) -> str:
    """Türkçe yüzde: %10 altında iki ondalık (bant sınırında '%1,5 Düşük' karışıklığı olmasın)."""
    return (f"{x:.2f}" if x < 10 else f"{x:.1f}").replace(".", ",")


class ConversationAgent:
    def __init__(self, channel: Channel, nlp_mode: str = "keyword", model_version: str = "v3",
                 engine=None, session_id: str = None, transcript_meta: dict = None,
                 save_transcript: bool = None):
        """engine: önceden yüklenmiş risk motoru (API sunucusu modeli bir kez yükleyip
        tüm oturumlarla paylaşır). Verilmezse model burada yüklenir (CLI davranışı).
        Konuşma data/conversations/<session_id>.txt'ye agent:/user: satırlarıyla kaydedilir."""
        self.session_id = session_id or new_session_id()
        meta = {"tarih": __import__("datetime").datetime.now().strftime("%d.%m.%Y %H:%M"),
                "model": model_version, "nlp": nlp_mode, **(transcript_meta or {})}
        self.transcript = TranscriptWriter(self.session_id, meta, enabled=save_transcript)
        self.ch = LoggingChannel(channel, self.transcript)
        self.nlp_mode = nlp_mode
        self.model_version = model_version
        self.evidence = {}
        self.result = None        # run() sonunda: predict_risk çıktısı (+ screening)
        self._pending_side = []   # mevcut soru üzerindeki art arda ara sorular
        self._last_said = ""      # dinlemeden önce söylenen son cümle
        self._last_q = ""         # en son sorulan soru (ara sorudan sonra tekrar sorulur)
        self.side_questions = []  # (soru, kullanıcının ara sorusu, ajanın yanıtı) — kayıt/analiz
        self.report_path = None   # run() sonunda: üretilen PDF/HTML rapor yolu
        self._done = set()        # sorulmuş ya da cevabı bilinen adımlar (ilerleme çubuğu)
        if engine is not None:
            self.engine = engine
        else:
            self._load_engine()

    def _load_engine(self):
        from model.hybrid_bayesian_network_v3 import load_engine
        print(f"📦 Model yükleniyor ({self.model_version})...")
        self.engine = load_engine(self.model_version)
        print("   ✅ Hazır\n")
        # Sabit istemleri önceden seslendirip önbelleğe al → demo'da anında oynar,
        # Zoom/yavaş internet gecikmesi ve takılmalar ortadan kalkar.
        self.ch.prewarm(STATIC_TTS_PROMPTS)

    def _checklist(self) -> list:
        items = ["_opening", "AGE", "GENDER", "SMOKING", "_confirmed"] + [v for v, _ in SYMPTOM_QUESTIONS]
        items += ["FAMILY_HISTORY", "ASBESTOS"] + ([] if self.model_version == "v2" else ["COPD"]) + ["AIR_POLLUTION"]
        return items

    def progress(self) -> float:
        """Görüşmenin ne kadarı bitti (0–1): cevabı alınmış ya da sorulup geçilmiş adımların oranı. Açılış
        cevabında çok şey söyleyen kullanıcıda çubuk o kadar ileriden başlar."""
        if self.result is not None:
            return 1.0
        items = self._checklist()
        return round(sum(1 for k in items if k in self._done or k in self.evidence) / len(items), 2)

    # Çıkarımdan taşınacak tüm anahtarlar (model + meta)
    _CARRY = ("AGE", "GENDER", "SMOKING", "FAMILY_HISTORY", "ASBESTOS", "AIR_POLLUTION",
              "_province", "_age_exact", "_pack_years", "_cigs_per_day",
              "_years_smoked", "_years_quit")

    def _absorb(self, text):
        ext = extract_symptoms(text, mode=self.nlp_mode)
        for k in self._CARRY:
            if k in ext:
                self.evidence[k] = ext[k]
        return ext

    @staticmethod
    def _yn(text):
        """parse_yes_no'yu 1/0/None'a çevirir (belirsiz → None → tekrar sor)."""
        yn = parse_yes_no(text)
        return None if yn is None else (1 if yn else 0)

    @staticmethod
    def _is_never_smoker(text):
        """
        Hiç içmemiş mi? 'hayır kullanmıyorum / hiç içmedim' gibi olumsuzluk VAR ama
        bırakma ifadesi ('bıraktım', 'artık') ve miktar ('paket/adet') YOKSA → hiç içmemiş.
        """
        import re
        from model.screening import normalize_tr_numbers
        t = normalize_tr_numbers(text.lower().replace("̇", ""))
        if not t.strip():
            return False
        quit_signal = any(w in t for w in
                          ["bıraktım", "bırakalı", "bıraktı", "önce bırak", "bırakmış",
                           "eski içici", "artık", "önceden", "eskiden", "içerdim"])
        has_qty = bool(re.search(r"\d+\s*(?:paket|adet|tane|dal)", t)) or "paket" in t
        never = any(w in t for w in
                    ["içmedim", "içmemiş", "kullanmadım", "kullanmıyorum", "içmiyorum",
                     "içmem", "kullanmam", "hiç içme", "hiç kullan", "hiç sigara"])
        return never and not quit_signal and not has_qty

    @staticmethod
    def _bare_age(text):
        """Yaş sorusuna verilen cevaptaki yalın sayı ('45', 'kırk beş', '45 erkek'). Birden çok sayı ya da
        sigara/süre ifadesi varsa None (yanlış yaş almaktansa tekrar sor)."""
        import re
        from model.screening import normalize_tr_numbers
        t = normalize_tr_numbers((text or "").lower().replace("̇", ""))
        if re.search(r"paket|adet|tane|dal\b|yıl|sene|günde", t):
            return None
        nums = [int(n) for n in re.findall(r"\b(\d{1,3})\b", t)]
        return nums[0] if len(nums) == 1 and 18 <= nums[0] <= 110 else None

    @staticmethod
    def _parse_years(text):
        """Metinden yıl sayısı çıkarır ('on yıl önce' -> 10). Bulamazsa None."""
        import re
        from model.screening import normalize_tr_numbers
        m = re.search(r"(\d+)\s*(?:yıl|sene|yil)", normalize_tr_numbers(text.lower().replace("̇", "")))
        return int(m.group(1)) if m else None

    def _ask(self, question, parse, reask, stt_hint="", attempts=3, options=None):
        """
        Soruyu sorar; parse(metin) -> değer veya None. None ise (istenen türde
        cevap yok / sessizlik / halüsinasyon) en fazla `attempts` kez tekrar sorar.
        Hâlâ alınamazsa None döner (ilgili alan gözlenmemiş bırakılır).
        """
        self._say(question)
        for i in range(attempts):
            heard = self._heard(stt_hint, options)
            if is_skip(heard):          # "bilmiyorum" → gözlenmemiş bırak, bezdirme
                return None
            val = parse(heard)
            if val is not None:
                return val
            if i < attempts - 1:
                self._say(reask)
        return None

    # --- Stage 1: Karşılama + demografi (İKİ soru) ---
    def collect_demographics(self):
        demo_hint = "Kullanıcı yaşını ve cinsiyetini söylüyor, örneğin altmış yaşında erkek."
        smoke_hint = ("Kullanıcı sigara kullanımını anlatıyor, örneğin günde yarım paket, günde bir paket, "
                      "on beş yıldır, on yıl önce bıraktım, hiç içmedim.")

        # Soru 1: yaş + cinsiyet — açılış cevabında söylenmediyse (yalnız eksik olan sorulur)
        missing = [k for k in ("AGE", "GENDER") if k not in self.evidence]
        ask_demo = {("AGE", "GENDER"): "Şimdi sizi biraz tanıyayım. Yaşınızı ve cinsiyetinizi belirtir misiniz?",
                    ("AGE",): "Yaşınızı öğrenebilir miyim?",
                    ("GENDER",): "Cinsiyetinizi belirtir misiniz?"}
        if missing:
            self._say(ask_demo[tuple(missing)])
        for attempt in range(3 if missing else 0):
            ans = self._heard(demo_hint, ["Kadın", "Erkek"] if missing == ["GENDER"] else [])
            self._absorb(ans)
            if "AGE" not in self.evidence:               # soru yaş olduğu için yalın sayı da yaştır: "45"
                age = self._bare_age(ans)
                if age is not None:
                    from nlp.symptom_extractor import _age_to_group
                    self.evidence["AGE"], self.evidence["_age_exact"] = _age_to_group(age), age
            missing = [k for k in ("AGE", "GENDER") if k not in self.evidence]
            if not missing:
                break
            if attempt < 2:
                self._say({("AGE",): "Yaşınızı tam alamadım. Örneğin '45 yaşındayım' ya da yalnızca '45' diyebilirsiniz.",
                           ("GENDER",): "Cinsiyetinizi tam alamadım. 'Kadınım' ya da 'erkeğim' diyebilirsiniz.",
                           }.get(tuple(missing), "Yaşınızı ve cinsiyetinizi tam alamadım. Örneğin '45 yaşındayım, "
                                                 "erkeğim' diyebilirsiniz."))

        # Soru 2: sigara durumu + sıklık/süre (paket-yıl) — açılış cevabında söylenmediyse
        smoke_opts = ["İçiyorum", "Bıraktım", "Hiç içmedim"]
        ask_smoke = "SMOKING" not in self.evidence
        if ask_smoke:
            self._say("Sigara kullanıyor musunuz? Kullanıyorsanız ya da bıraktıysanız, "
                        "günde kaç adet ve kaç yıl içtiğinizi de söyler misiniz?")
        smoke_ans = ""
        for attempt in range(3 if ask_smoke else 0):
            smoke_ans = self._heard(smoke_hint, smoke_opts)
            self._absorb(smoke_ans)
            if "SMOKING" not in self.evidence and self.nlp_mode == "llm" and smoke_ans:
                # LLM "on beş senedir, günde bir paket" cevabında durumu boş bırakabiliyor (kullanıcı "içiyorum"
                # demedi); soru sigara olduğu için kural tabanlı çözümleyici bunu aktif içici sayar.
                from nlp.symptom_extractor import extract_keywords
                kw = extract_keywords(smoke_ans)
                for k in ("SMOKING", "_cigs_per_day", "_years_smoked", "_years_quit", "_pack_years"):
                    if k in kw and self.evidence.get(k) is None:
                        self.evidence[k] = kw[k]
            if "SMOKING" in self.evidence:
                break
            yn = parse_yes_no(smoke_ans)         # yalın "evet" → aktif içici
            if yn is True:
                self.evidence["SMOKING"] = 1
                break
            if yn is False:                      # yalın "hayır" → eski mi, hiç mi?
                before = self._ask("Peki daha önce hiç sigara içtiniz mi?", self._yn,
                                   "Sizi tam anlayamadım; daha önce içtiniz mi, hiç içmediniz mi?",
                                   "Kullanıcı evet veya hayır diyor.", options=["Evet", "Hayır"])
                self.evidence["SMOKING"] = 0
                if before == 0:
                    self.evidence["_pack_years"] = 0
                break
            if attempt < 2:
                self._say("Sigara kullanım durumunuzu tam alamadım. İçiyor musunuz, "
                            "bıraktınız mı, yoksa hiç içmediniz mi?")

        # Hiç içmemiş → paket-yıl 0; "kaç yıl içtiniz / kaç yıl önce bıraktınız" SORULMAZ
        if self._is_never_smoker(smoke_ans):
            self.evidence["SMOKING"] = 0
            self.evidence["_pack_years"] = 0

        # Makul olmayan günlük miktar (ör. STT "yarım paket"i "yirmi paket" duydu → 400 adet): sor, düzelt
        if (self.evidence.get("_cigs_per_day") or 0) > 60:
            from model.screening import parse_pack_years
            c = self.evidence["_cigs_per_day"]
            got = parse_pack_years(self._heard_after(
                f"Günde {c / 20:g} paket olarak anladım; bu çok yüksek görünüyor. "
                "Günde kaç adet ya da kaç paket sigara içiyorsunuz?",
                "Kullanıcı günde kaç sigara içtiğini söylüyor, örneğin yarım paket, bir paket, on tane."))
            if got.get("_cigs_per_day") is not None:
                self.evidence["_cigs_per_day"] = got["_cigs_per_day"]
                self.evidence.pop("_pack_years", None)       # aşağıda yeniden hesaplanır

        # Günlük adet eksikse sor (paket-yıl = adet/20 × yıl; tarama uygunluğu için gerekli)
        if (self.evidence.get("SMOKING") is not None
                and self.evidence.get("_pack_years") is None
                and self.evidence.get("_cigs_per_day") is None):
            from model.screening import parse_pack_years
            got = parse_pack_years(self._heard_after(
                "Günde ortalama kaç adet sigara içiyorsunuz ya da içiyordunuz?",
                "Kullanıcı günde kaç sigara içtiğini söylüyor, örneğin günde bir paket, on tane."))
            if got.get("_cigs_per_day") is not None:
                self.evidence["_cigs_per_day"] = got["_cigs_per_day"]

        # Paket-yıl için "kaç yıl içtiniz" eksikse bir kez daha sor (içici/eski içici ise)
        if (self.evidence.get("SMOKING") is not None
                and self.evidence.get("_pack_years") is None
                and self.evidence.get("_years_smoked") is None):
            self._say("Yaklaşık kaç yıl boyunca sigara içtiniz?")
            self._absorb(self._heard("Kullanıcı kaç yıl sigara içtiğini söylüyor, örneğin yirmi yıl."))
        # Günlük adet + içilen yıl varsa paket-yılı hesapla
        if (self.evidence.get("_pack_years") is None
                and "_cigs_per_day" in self.evidence and "_years_smoked" in self.evidence):
            self.evidence["_pack_years"] = round(
                self.evidence["_cigs_per_day"] / 20.0 * self.evidence["_years_smoked"], 1)

        # Eski içiciyse, kaç yıl önce bıraktığını sor (tarama uygunluğu + doz düzeltmesi için)
        smoked_before = (self.evidence.get("_pack_years") or 0) > 0 or "_cigs_per_day" in self.evidence
        if (self.evidence.get("SMOKING") == 0 and smoked_before
                and self.evidence.get("_years_quit") is None):
            ans = self._ask("Sigarayı kaç yıl önce bıraktınız?",
                            self._parse_years, "Kaç yıl önce bıraktığınızı tam alamadım; tekrar söyler misiniz?",
                            "Kullanıcı sigarayı kaç yıl önce bıraktığını söylüyor, örneğin on yıl önce.")
            if ans is not None:
                self.evidence["_years_quit"] = ans

        # Onay: yanlış anlaşılan yaş/cinsiyet/sigara bilgisi tüm skoru bozar → kısa teyit
        self.confirm_demographics()
        self._done.update(("AGE", "GENDER", "SMOKING", "_confirmed"))

    # --- Stage 1b: Demografi onayı (düzeltme imkânı) ---
    _AGE_LBL = {0: "55 yaş altı", 1: "55-59 yaş", 2: "60-64 yaş", 3: "65-69 yaş", 4: "70 yaş ve üzeri"}

    @staticmethod
    def _cigs_phrase(cigs) -> str:
        """Günlük miktar: tam paketler 'günde 1 paket', diğerleri 'günde 10 adet' (kullanıcı '10 tane' dediyse
        'yarım paket' diye çevirmeyiz)."""
        if cigs and cigs % 20 == 0:
            return f"günde {int(cigs // 20)} paket"
        return f"günde {cigs:g} adet"

    def _demographics_sentence(self) -> str:
        """Onay cümlesi kullanıcının söylediği biçimde kurulur ('10 yıldır günde 1 paket sigara içiyorsunuz');
        'paket-yıl' terimi kullanılmaz (15 Kas 2026 geri bildirimi) — yalnız kullanıcı öyle söylediyse."""
        e = self.evidence
        parts = []
        if "_age_exact" in e:
            parts.append(f"{e['_age_exact']} yaşındasınız")
        elif "AGE" in e:
            parts.append(f"yaşınız {self._AGE_LBL[e['AGE']]}")
        if "GENDER" in e:
            parts.append("erkeksiniz" if e["GENDER"] == 1 else "kadınsınız")
        cigs, yrs, py, yq = (e.get("_cigs_per_day"), e.get("_years_smoked"), e.get("_pack_years"),
                             e.get("_years_quit"))
        dose = self._cigs_phrase(cigs) if cigs else None
        if e.get("SMOKING") == 1:
            if dose and yrs:
                parts.append(f"{yrs:g} yıldır {dose} sigara içiyorsunuz")
            elif dose:
                parts.append(f"{dose} sigara içiyorsunuz")
            elif yrs:
                parts.append(f"{yrs:g} yıldır sigara içiyorsunuz")
            elif py:
                parts.append(f"sigara içiyorsunuz, yaklaşık {py:g} paket-yıl")
            else:
                parts.append("sigara içiyorsunuz")
        elif e.get("SMOKING") == 0:
            if py == 0:
                parts.append("hiç sigara içmediniz")
            else:
                if dose and yrs:
                    past = f"{yrs:g} yıl boyunca {dose} sigara içtiniz"
                elif dose:
                    past = f"{dose} sigara içiyordunuz"
                elif yrs:
                    past = f"{yrs:g} yıl sigara içtiniz"
                elif py:
                    past = f"yaklaşık {py:g} paket-yıl sigara içtiniz"
                else:
                    past = None
                quit_ = f"{yq:g} yıl önce bıraktınız" if yq is not None else "sigarayı bıraktınız"
                parts.append(f"{past} ve {quit_}" if past else quit_)
        return ", ".join(parts)

    def _apply_correction(self, fix: str) -> bool:
        """Düzeltme cümlesinde ne geçiyorsa yalnız onu günceller (diğer alanlar korunur). Değişiklik oldu mu?"""
        import re
        from model.screening import normalize_tr_numbers, parse_pack_years
        before = {k: self.evidence.get(k) for k in self._CARRY}
        # "yirmi paket değil, yarım paket" → reddedilen kısım atılır, doğrusu kalır
        t = normalize_tr_numbers((fix or "").replace("İ", "i").replace("I", "ı").lower().replace("̇", ""))
        t = re.sub(r"[^,.;]*\bdeğil\b[,.;]?", " ", t)
        t = re.sub(r"^\s*(hayır|yok|yanlış)\b[,.;]?", " ", t).strip()
        if not t:
            return False
        ext = extract_symptoms(t, mode=self.nlp_mode)
        for k in self._CARRY:
            if k in ext:
                self.evidence[k] = ext[k]
        dose = parse_pack_years(t)                               # "günde on tane" / "yarım paket" / "5 yıl"
        for k in ("_cigs_per_day", "_years_smoked", "_years_quit"):
            if dose.get(k) is not None:
                self.evidence[k] = dose[k]
        if "AGE" not in ext and "_age_exact" not in ext:
            age = self._bare_age(t)
            if age is not None:
                from nlp.symptom_extractor import _age_to_group
                self.evidence["AGE"], self.evidence["_age_exact"] = _age_to_group(age), age
        if self._is_never_smoker(t):
            self.evidence["SMOKING"] = 0
            self.evidence["_pack_years"] = 0
        c, y = self.evidence.get("_cigs_per_day"), self.evidence.get("_years_smoked")
        if c is not None and y is not None and self.evidence.get("_pack_years") != 0:
            self.evidence["_pack_years"] = round(c / 20.0 * y, 1)
        return {k: self.evidence.get(k) for k in self._CARRY} != before

    def confirm_demographics(self):
        """Onay: 'hayır' denirse düzeltme alınır ve düzeltilmiş özet yeniden okunup tekrar onaylatılır (en fazla
        2 düzeltme). Kullanıcı düzeltmeyi 'hayır' ile aynı cümlede verdiyse ('hayır, yirmi değil yarım paket')
        ayrıca sorulmaz."""
        sent = self._demographics_sentence()
        if not sent:
            return
        hint_yn = "Kullanıcı evet ya da hayır diyor; hayır ise doğrusunu söylüyor, örneğin hayır, yarım paket."
        yes_no = ["Evet", "Hayır"]
        ans = self._heard_after(f"Şunları not ettim: {sent}. Doğru mu?", hint_yn, yes_no)
        for _ in range(2):
            yn = parse_yes_no(ans)
            if yn is True:
                return
            if yn is None:
                # Belirsiz cevap onay DEĞİLDİR (3 Ara 2026: "hayır, ben böyle bir şey demedim ki" onay sayılmıştı).
                # Kullanıcı doğrudan düzeltmeyi söylemiş olabilir ("yarım paket"); değilse bir kez daha sor.
                if not self._apply_correction(ans):
                    ans = self._heard_after("Doğru anladıysam 'evet', yanlışsa 'hayır' der misiniz?", hint_yn, yes_no)
                    yn = parse_yes_no(ans)
                    if yn is not False:
                        if yn is None and self._apply_correction(ans):
                            ans = self._heard_after(f"Düzelttim: {self._demographics_sentence()}. Doğru mu?", hint_yn, yes_no)
                            continue
                        return
                else:
                    ans = self._heard_after(f"Düzelttim: {self._demographics_sentence()}. Doğru mu?", hint_yn, yes_no)
                    continue
            changed = self._apply_correction(ans)                # düzeltme aynı cümlede mi?
            if not changed:
                self._say("Peki, hangisi yanlıştı? Doğrusunu söyler misiniz?")
                changed = self._apply_correction(
                    self._heard("Kullanıcı yaşını, cinsiyetini veya sigara kullanımını düzeltiyor, "
                                "örneğin yarım paket, on tane, kırk beş yaşındayım."))
            if not changed:
                self._say("Düzeltmeyi anlayamadım; not ettiklerimle devam ediyorum.")
                return
            ans = self._heard_after(f"Düzelttim: {self._demographics_sentence()}. Doğru mu?", hint_yn, yes_no)

    def _heard_after(self, question: str, hint: str = "", options=None) -> str:
        self._say(question)
        return self._heard(hint, options)

    # --- Stage 2: Semptomlar — önce AÇIK soru, sonra yalnız eksikler tek tek ---
    # --- Stage 0: Açılış — kullanıcı önce kendi şikâyetini anlatır ---
    _NOTED = [("FAMILY_HISTORY", 1, "ailenizde akciğer kanseri öyküsü"), ("ASBESTOS", 1, "riskli bir iş kolunda çalışma"),
              ("COPD", 1, "KOAH tanısı")]

    def open_complaint(self):
        """Açık soru; cevaptan belirtiler ve (söylendiyse) yaş, cinsiyet, sigara, aile öyküsü, meslek, KOAH, il
        güvenli biçimde çıkarılır (nlp.symptom_extractor.extract_open_answer). Çıkarılamayan her alan sonraki
        aşamalarda sorulur; hiçbir soru "söylenmiş olabilir" diye atlanmaz."""
        ans = self._heard_after(OPENING, OPENING_HINT, ["Şikâyetim yok"])
        self._done.add("_opening")
        if not ans or is_skip(ans):
            return
        ext = extract_open_answer(ans, mode=self.nlp_mode)
        self.evidence.update(ext)
        symptoms = [q for v, q in _SYMPTOM_LABELS.items() if ext.get(v) == 1]
        other = [label for key, val, label in self._NOTED if ext.get(key) == val]
        if ext.get("_province"):
            other.append(f"{ext['_province']} ilinde yaşadığınız")
        if symptoms:
            self._say("Şikâyetlerinizi not ettim: " + ", ".join(symptoms) + ".")
        if other:
            self._say("Ayrıca not ettiklerim: " + ", ".join(other) + ".")

    # --- Stage 2: Belirtiler — açılışta değinilmeyenler tek tek ---
    def collect_symptoms(self):
        # 2b) Söylenmeyenleri tek tek sor ("bilmiyorum" → atlanır, gözlenmemiş kalır)
        remaining = [(v, q) for v, q in SYMPTOM_QUESTIONS if v not in self.evidence]
        if remaining:
            self._say("Şimdi birkaç belirtiyi tek tek soracağım. Lütfen 'evet', 'hayır' ya da "
                        "'bilmiyorum' şeklinde yanıtlayın.")
        hint = "Kullanıcı evet, hayır veya bilmiyorum diyor."
        reask = "Sizi tam anlayamadım; lütfen 'evet' ya da 'hayır' deyin."
        for var, question in remaining:
            def parse(text, _var=var):
                v = self._yn(text)
                if v is not None:
                    return v
                ext = extract_symptoms(post_process_medical_terms(text), mode=self.nlp_mode)
                return 1 if ext.get(_var) == 1 else None
            val = self._ask(question, parse, reask, hint)
            self._done.add(var)
            if val is not None:
                self.evidence[var] = val
            # belirsiz kalırsa: gözlenmemiş bırakılır (nötr — 0 varsaymıyoruz)

    # --- Stage 3: Yeni risk faktörleri ---
    def collect_risk_factors(self):
        yn_hint = "Kullanıcı evet veya hayır diyor."
        yn_reask = "Sizi tam anlayamadım; lütfen 'evet' ya da 'hayır' deyin."

        # Açılış cevabında söylenmiş olanlar yeniden sorulmaz; söylenmeyen her etken sorulur.
        if "FAMILY_HISTORY" not in self.evidence:
            fam = self._ask("Birinci derece akrabalarınızda (anne, baba, kardeş) "
                            "akciğer kanseri öyküsü var mı?", self._yn, yn_reask, yn_hint)
            if fam is not None:
                self.evidence["FAMILY_HISTORY"] = fam

        self._done.add("FAMILY_HISTORY")
        if "ASBESTOS" not in self.evidence:
            asb = self._ask("Şu meslek gruplarından birinde uzun süre çalıştınız mı: "
                            "inşaat, yıkım, tersane, maden, yalıtım, oto tamir, "
                            "çimento veya eternit fabrikası?", self._yn, yn_reask, yn_hint)
            if asb is not None:
                self.evidence["ASBESTOS"] = asb

        self._done.add("ASBESTOS")
        # KOAH / kronik bronşit tanısı (yalnız v3 modelinde düğüm var)
        if self.model_version == "v2":
            self.evidence.pop("COPD", None)
        elif "COPD" not in self.evidence:
            copd = self._ask("Doktorunuz size KOAH, amfizem veya kronik bronşit tanısı koydu mu?",
                             self._yn, yn_reask, yn_hint)
            if copd is not None:
                self.evidence["COPD"] = copd

        self._done.add("COPD")
        # Hava kirliliği — il bazlı (tanınan bir il gelene kadar tekrar sor)
        if "AIR_POLLUTION" not in self.evidence:
            prov = self._ask(
                "Hangi ilde yaşıyorsunuz?",
                lambda t: extract_province(t) or None,
                "İlinizi tam alamadım; yaşadığınız ili tekrar söyler misiniz?",
                "Kullanıcı bir Türkiye ilinin adını söylüyor, örneğin Manisa, Ankara, İzmir.")
            if prov:
                air = resolve_air_pollution(prov)
                if "AIR_POLLUTION" in air:
                    self.evidence["AIR_POLLUTION"] = air["AIR_POLLUTION"]
                    self.evidence["_province"] = air["province"]

    # --- Stage 4-5: Değerlendirme + sesli özet ---
    def assess_and_summarize(self):
        clean = {k: v for k, v in self.evidence.items() if not k.startswith("_")}
        # Tam kanıtı geçir (paket-yıl sigara düzeltmesi için); predict_risk içeride filtreler
        result = self.engine.predict_risk(self.evidence)
        score = result["risk_score"]
        level = result["risk_level_tr"]
        result["urgent_reasons_plain_tr"] = plain_reasons(result.get("urgent_reasons_tr"))

        # Açıklanabilir özet (yumuşak dil — korkutmadan taramaya yönlendir)
        if result.get("model_version") == "v3":
            p6 = result["risk_6y_factors"]
            band = ("tarama eşiğinin altında" if result.get("risk_level_factors") == "low"
                    else f"{result['risk_level_factors_tr'].lower()} grubuna giriyor")
            summary = (f"Değerlendirmeniz tamamlandı. Risk faktörlerinize göre önümüzdeki altı yıl "
                       f"için tahmini riskiniz yüzde {_tr_pct(p6)}; bu, {band}. ")
            if result.get("frequency") and (result.get("relative_risk_peers") or 0) >= 1.5:
                summary += "Bu sayı küçük görünebilir, ama şöyle düşünün: " + result["frequency"]["message_tr"] + " "
            if result.get("projection"):
                summary += result["projection"]["message_tr"].replace("%", "yüzde ") + " "
            sa = result.get("symptom_assessment") or {}
            if result.get("urgent_assessment"):
                summary += "Belirtileriniz için önemli bir not: " + "; ".join(result["urgent_reasons_plain_tr"]) + ". "
            elif sa.get("level") == "low" and sa.get("message_tr"):
                summary += sa["message_tr"] + " "
            # (alarm varsa recommendation_tr zaten acil sevk dilinde — tekrar edilmez)
        else:
            summary = (f"Değerlendirmeniz tamamlandı. Risk düzeyiniz: {level}, "
                       f"tahmini risk skoru yüzde {score:.0f}. ")
        if result.get("smoking_adjustment"):
            summary += " " + result["smoking_adjustment"]
        # Öneri metnindeki "tanı koymaz" cümlesi kapanışta zaten söyleniyor → sesli özette bir kez
        summary = summary.rstrip() + " " + result["recommendation_tr"].replace(" Bu bir tarama aracıdır, tanı koymaz.", "")

        # Tarama uygunluğu (semptom skorundan BAĞIMSIZ) — düşük skor olsa bile önemli
        from model.screening import assess_screening_eligibility
        elig = assess_screening_eligibility(self.evidence)
        result["screening"] = elig
        if elig["eligible"] in (True, None):
            summary += " Ayrıca önemli bir not: " + elig["message_tr"]

        summary += (" Unutmayın, bu bir tarama ve farkındalık aracıdır, kesin tanı koymaz. "
                    "Ne kadar erken tarama, o kadar erken teşhis. "
                    "Detaylı raporunuzu indirmek için rapor butonuna basabilirsiniz.")
        self._say(summary)
        return result, clean

    def _generate_report(self, result, evidence):
        try:
            from report.report_generator import generate_report
            path = generate_report(result, evidence, format="pdf", engine=self.engine)
            print(f"\n   📄 Rapor hazır: {path}")
            return path
        except Exception as e:
            print(f"   ⚠️  Rapor oluşturulamadı: {e}")
            return None

    def _say(self, text: str):
        """Kanala konuşur; soru cümlesiyse ara sorudan sonra tekrar sorulmak üzere saklar."""
        self.ch.say(text)
        self._last_said = text
        if text.rstrip().endswith("?"):
            self._last_q = text

    def _current_prompt(self) -> str:
        """Kullanıcının şu an cevapladığı istem: dinlemeden önce söylenen son cümle;
        o bir 'anlayamadım, evet/hayır deyin' tekrarıysa asıl soru."""
        last = self._last_said
        if last and (last.rstrip().endswith("?") or "anlayamadım" not in last):
            return last
        return self._last_q

    def _heard(self, stt_hint: str = "", options=None) -> str:
        """
        Kullanıcı cevabını alır. Cevap yerine ara soru sorulursa ("paket-yıl ne demek?",
        "neden soruyorsunuz?", "tekrar eder misiniz?") önce yanıtlar, sonra son soruyu
        aynen tekrar sorar ve yeniden dinler (en fazla MAX_SIDE_QUESTIONS kez).
        Tüm cevap bekleme noktaları buradan geçtiği için akışın her adımında çalışır.
        """
        ans = ""
        prompt = self._current_prompt()
        # Hazır cevap düğmeleri: açıkça verilmediyse evet/hayır sorularında üçlü seçenek
        if options is None:
            options = YES_NO if "evet" in (stt_hint or "").lower() else []
        if hasattr(self.ch, "set_options"):
            self.ch.set_options(options)
        for _ in range(MAX_SIDE_QUESTIONS + 1):
            ans = self.ch.listen(stt_hint) or ""
            if ans:
                print(f"   📝 Algılanan: \"{ans}\"")
            if ans and is_stop_request(ans):
                self.ch.say(GOODBYE)
                raise ConversationEnded()
            if not (ans and is_side_question(ans)) or len(self._pending_side) >= MAX_SIDE_QUESTIONS:
                break
            reply = answer_side_question(ans, prompt, self.evidence, self.nlp_mode)
            self.side_questions.append({"question": prompt, "user": ans, "answer": reply})
            self._pending_side.append(ans)
            if reply:
                self.ch.say(reply)
            if prompt:
                self.ch.say(prompt)            # aynı metin → TTS önbelleğinden anında
        self._pending_side = []
        return ans

    # --- Tüm akış ---
    def run(self):
        print("╔══════════════════════════════════════════════════════╗")
        print("║   🩺 PRAEVIDIO AI — Konuşmalı Risk Değerlendirme    ║")
        print("╚══════════════════════════════════════════════════════╝")
        self.open_complaint()
        self.collect_demographics()
        self.collect_symptoms()
        self.collect_risk_factors()
        result, clean = self.assess_and_summarize()
        self.result = result
        # Rapora il adını da geçir (etiket için); model girişi 'clean' kalır
        self.report_path = self._generate_report(result, self.evidence)
        self.transcript.finish(result, self.evidence, self.report_path)
        if self.transcript.path:
            print(f"   💬 Konuşma kaydı: {self.transcript.path}")
        print(f"\n   📋 Toplanan kanıtlar: {clean}")
        return result


def main():
    p = argparse.ArgumentParser(description="Praevidio AI Konuşmalı Ajan")
    p.add_argument("--channel", choices=["text", "voice"], default="text")
    p.add_argument("--nlp-mode", choices=["keyword", "llm"], default=NLP_MODE)
    p.add_argument("--model", choices=["v2", "v3", "v3.0", "v3.1"], default="v3",
                   help="risk modeli: v3 (latent semptomatik + KOAH) | v2 (geçen dönem)")
    args = p.parse_args()

    agent = ConversationAgent(Channel(args.channel), nlp_mode=args.nlp_mode,
                              model_version=args.model, transcript_meta={"kanal": f"cli-{args.channel}"})
    try:
        agent.run()
    except ConversationEnded:
        agent.transcript.note("görüşme kullanıcı tarafından sonlandırıldı")


if __name__ == "__main__":
    main()
