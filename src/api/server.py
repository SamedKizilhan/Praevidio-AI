# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Praevidio AI — FastAPI backend
==============================
Mobil/web istemcinin konuşmalı risk değerlendirmesini yürüttüğü HTTP API.
Konuşma mantığı CLI ile aynıdır (conversation/voice_agent.py); bkz. api/sessions.py.

Uç noktalar
  GET  /health                       sürüm, model, STT/TTS ayarları, aktif oturumlar
  POST /sessions                     yeni oturum → ilk mesajlar (karşılama + ilk soru)
  POST /sessions/{id}/turn           metin cevabı → sonraki mesajlar (ya da sonuç)
  POST /sessions/{id}/turn-audio     ses dosyası (m4a/wav/webm…) → STT → /turn ile aynı
  POST /sessions/{id}/end            görüşmeyi yarıda bitir (istemcideki 'Bitir' düğmesi)
  GET  /sessions/{id}                durum, transkript, toplanan kanıt, sonuç
  GET  /sessions/{id}/report         PDF (WeasyPrint yoksa HTML) rapor
  GET  /tts/{key}.mp3                mesajın sesli hâli (önbellekli; tts=true ile istenir)
  GET  /app/                         PWA istemcisi (src/web/) — telefonda tarayıcıdan açılır

Çalıştırma
  make api            (veya)  uvicorn api.server:app --app-dir src --host 0.0.0.0 --port 8000
  Belgeler: http://localhost:8000/docs

Ortam değişkenleri
  PRAEVIDIO_API_TOKEN   ayarlıysa her istekte  Authorization: Bearer <token>  zorunlu
  NLP_MODE              varsayılan slot çıkarımı (keyword | llm)
  PRAEVIDIO_TTS_*, PRAEVIDIO_STT_MODEL  ses ayarları (config.py)
"""
import hashlib
import mimetypes
import os
import re
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Literal, Optional

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import NLP_MODE, STT_MODEL, TTS_MODEL, TTS_PROVIDER, TTS_VOICE, EDGE_TTS_VOICE  # noqa: E402
from api.sessions import SessionManager, Session  # noqa: E402

API_VERSION = "0.2.0"
WEB_DIR = Path(__file__).resolve().parents[1] / "web"
mimetypes.add_type("application/manifest+json", ".webmanifest")
API_TOKEN = os.getenv("PRAEVIDIO_API_TOKEN", "")
STATE: dict = {}


# ──────────────────────────────────────────────
# Uygulama yaşam döngüsü: modeller bir kez yüklenir
# ──────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    from model.hybrid_bayesian_network_v3 import load_engine
    from conversation.voice_agent import Channel
    STATE["manager"] = SessionManager({"v3": load_engine("v3"), "v2": load_engine("v2")})
    STATE["tts_channel"] = Channel(mode="voice")       # yalnız sentez + önbellek için
    STATE["tts_texts"] = {}                           # key → metin
    yield
    STATE.clear()


app = FastAPI(title="Praevidio AI API", version=API_VERSION, lifespan=lifespan,
              description="Sesli/yazılı akciğer kanseri risk farkındalığı görüşmesi. Tanı aracı değildir.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
if WEB_DIR.exists():
    app.mount("/app", StaticFiles(directory=str(WEB_DIR), html=True), name="web")


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/app/")


def require_token(authorization: Optional[str] = Header(default=None)):
    if API_TOKEN and authorization != f"Bearer {API_TOKEN}":
        raise HTTPException(status_code=401, detail="Erişim anahtarı (token) eksik ya da hatalı. Adres …/app/?token=ANAHTAR biçiminde olmalı.")


# ──────────────────────────────────────────────
# Şemalar
# ──────────────────────────────────────────────
class CreateSession(BaseModel):
    model: Literal["v3", "v2"] = "v3"
    nlp_mode: Optional[Literal["keyword", "llm"]] = None
    tts: bool = Field(False, description="Mesajlar için audio_url üretilsin mi?")
    client: Optional[str] = Field(None, max_length=40, description="İstemci etiketi (kayıt için), ör. pwa-voice")


class TurnIn(BaseModel):
    text: str = Field(..., max_length=2000)


class ClientLog(BaseModel):
    text: str = Field(..., max_length=300)


class Message(BaseModel):
    text: str
    audio_url: Optional[str] = None


class Alarm(BaseModel):
    level: str
    reasons_tr: List[str] = []
    message_tr: str = ""


class Screening(BaseModel):
    eligible: Optional[bool] = None
    label_tr: str = ""
    message_tr: str = ""


class Result(BaseModel):
    model_version: str
    risk_score: float = Field(..., description="Tam skor (belirtiler dahil), %")
    risk_level: str
    risk_level_tr: str
    risk_6y_factors: Optional[float] = Field(None, description="Yalnız risk faktörlerinden 6 yıllık risk, % (v3)")
    risk_level_factors: Optional[str] = Field(None, description="low | moderate | high (6y katmanı, v3)")
    risk_level_factors_tr: Optional[str] = None
    risk_level_factors_display_tr: Optional[str] = Field(None, description="Görüntüleme etiketi (Düşük → 'Tarama eşiğinin altında')")
    relative_risk_peers: Optional[float] = Field(None, description="Aynı yaş/cinsiyette hiç içmemiş, risk etkensiz kişiye göre kat")
    relative_message_tr: Optional[str] = None
    frequency_per: Optional[int] = Field(None, description="Doğal sıklık paydası (ör. 10000)")
    frequency_you: Optional[float] = Field(None, description="Bu paydada kullanıcı gibi kaç kişi (6 yıl)")
    frequency_peer: Optional[float] = Field(None, description="Aynı paydada risk etkensiz yaşıtlarda kaç kişi")
    frequency_message_tr: Optional[str] = None
    projection_message_tr: Optional[str] = Field(None, description="Aktif içici: devam / bugün bırakma projeksiyonu")
    projection_age: Optional[float] = Field(None, description="Projeksiyonun yapıldığı yaş (50, ya da bugünkü yaş + 5)")
    projection_continue_6y: Optional[float] = Field(None, description="O yaşta, içmeye devam ederse 6 yıllık risk, %")
    projection_quit_6y: Optional[float] = Field(None, description="O yaşta, bugün bırakırsa 6 yıllık risk, %")
    symptom_level: Optional[str] = Field(None, description="none | low | elevated (bugünkü belirtiler, eşik PPV %3)")
    symptom_now: Optional[float] = Field(None, description="Bugünkü belirtilerin akciğer kanserine bağlı olma olasılığı, %")
    symptom_message_tr: Optional[str] = None
    urgent_assessment: Optional[bool] = Field(None, description="Kısa sürede hekim (NICE kuralı / belirti katmanı / hemoptizi)")
    urgent_reasons_tr: List[str] = []
    urgent_reasons_plain_tr: List[str] = Field(default_factory=list, description="Aynı gerekçeler, kullanıcı diliyle (ekran ve sesli özet)")
    plcom2012_6y: Optional[float] = None
    alarm: Optional[Alarm] = None
    screening: Optional[Screening] = None
    recommendation_tr: str
    report_url: Optional[str] = None


class TurnOut(BaseModel):
    session_id: str
    status: Literal["awaiting_input", "processing", "finished", "error", "expired", "ended"]
    messages: List[Message]
    hint: str = Field("", description="Beklenen cevap için ipucu (STT bağlamı)")
    options: List[str] = Field(default_factory=list, description="Bu soruya hazır cevaplar (istemcide düğme)")
    progress: float = Field(0.0, description="Görüşmenin tamamlanan kısmı, 0–1 (istemcide ilerleme çubuğu)")
    heard: Optional[str] = Field(None, description="Ses turunda STT'nin anladığı metin")
    result: Optional[Result] = None
    error: Optional[str] = None


# ──────────────────────────────────────────────
# Yardımcılar
# ──────────────────────────────────────────────
def _tts_key(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _messages(sess: Session, msgs: list) -> List[Message]:
    out = []
    for m in msgs:
        url = None
        if getattr(sess, "tts", False):
            k = _tts_key(m)
            STATE["tts_texts"][k] = m
            url = f"/tts/{k}.mp3"
        out.append(Message(text=m, audio_url=url))
    return out


def _result(sess: Session) -> Optional[Result]:
    r = sess.agent.result
    if not r:
        return None
    alarm = r.get("alarm")
    scr = r.get("screening") or {}
    bm = r.get("benchmark_plcom2012") or {}
    return Result(
        model_version=r.get("model_version", "v2"),
        risk_score=float(r["risk_score"]), risk_level=r["risk_level"], risk_level_tr=r["risk_level_tr"],
        risk_6y_factors=(float(r["risk_6y_factors"]) if "risk_6y_factors" in r else None),
        risk_level_factors=r.get("risk_level_factors"),
        risk_level_factors_tr=r.get("risk_level_factors_tr"),
        risk_level_factors_display_tr=r.get("risk_level_factors_display_tr"),
        relative_risk_peers=r.get("relative_risk_peers"),
        relative_message_tr=r.get("relative_message_tr"),
        frequency_per=(r.get("frequency") or {}).get("per"),
        frequency_you=(r.get("frequency") or {}).get("you"),
        frequency_peer=(r.get("frequency") or {}).get("peer"),
        frequency_message_tr=(r.get("frequency") or {}).get("message_tr"),
        projection_message_tr=(r.get("projection") or {}).get("message_tr"),
        projection_age=(r.get("projection") or {}).get("age"),
        projection_continue_6y=(r.get("projection") or {}).get("continue_6y"),
        projection_quit_6y=(r.get("projection") or {}).get("quit_6y"),
        symptom_level=(r.get("symptom_assessment") or {}).get("level"),
        symptom_now=(r.get("symptom_assessment") or {}).get("percent"),
        symptom_message_tr=(r.get("symptom_assessment") or {}).get("message_tr"),
        urgent_assessment=r.get("urgent_assessment"),
        urgent_reasons_tr=r.get("urgent_reasons_tr") or [],
        urgent_reasons_plain_tr=r.get("urgent_reasons_plain_tr") or [],
        plcom2012_6y=(float(bm["risk_6y"]) if bm.get("applicable") else None),
        alarm=(Alarm(level=alarm["level"], reasons_tr=alarm.get("reasons_tr", []),
                     message_tr=alarm.get("message_tr", "")) if alarm else None),
        screening=Screening(eligible=scr.get("eligible"), label_tr=scr.get("label_tr", ""),
                            message_tr=scr.get("message_tr", "")),
        recommendation_tr=r.get("recommendation_tr", ""),
        report_url=(f"/sessions/{sess.id}/report" if sess.agent.report_path else None),
    )


def _turn_out(sess: Session, msgs: list, heard: Optional[str] = None) -> TurnOut:
    return TurnOut(session_id=sess.id, status=sess.status, messages=_messages(sess, msgs),
                   hint=sess.channel.hint if sess.status == "awaiting_input" else "",
                   options=list(sess.channel.options) if sess.status == "awaiting_input" else [],
                   progress=sess.agent.progress(), heard=heard, result=_result(sess) if sess.status == "finished" else None,
                   error=sess.error or None)


def _session(sid: str) -> Session:
    sess = STATE["manager"].get(sid)
    if sess is None:
        raise HTTPException(status_code=404, detail="Oturum bulunamadı ya da süresi doldu.")
    return sess


def _ensure_open(sess: Session):
    if sess.status != "awaiting_input":
        raise HTTPException(status_code=409, detail=f"Oturum cevap beklemiyor (durum: {sess.status}).")


# ──────────────────────────────────────────────
# Uç noktalar
# ──────────────────────────────────────────────
@app.get("/health")
def health():
    return {"status": "ok", "api_version": API_VERSION, "models": ["v3", "v2"],
            "default_nlp_mode": NLP_MODE, "stt_model": STT_MODEL,
            "tts": {"provider": TTS_PROVIDER, "model": TTS_MODEL,
                    "voice": EDGE_TTS_VOICE if TTS_PROVIDER == "edge" else TTS_VOICE},
            "auth_required": bool(API_TOKEN), "sessions": STATE["manager"].stats()}


@app.post("/sessions", response_model=TurnOut, dependencies=[Depends(require_token)])
def create_session(body: CreateSession = CreateSession()):
    try:
        sess, msgs = STATE["manager"].create(model_version=body.model, nlp_mode=body.nlp_mode or NLP_MODE,
                                             client=body.client)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))
    sess.tts = body.tts
    return _turn_out(sess, msgs)


@app.post("/sessions/{sid}/turn", response_model=TurnOut, dependencies=[Depends(require_token)])
def turn(sid: str, body: TurnIn):
    sess = _session(sid)
    _ensure_open(sess)
    msgs = STATE["manager"].turn(sess, body.text.strip())
    return _turn_out(sess, msgs)


@app.post("/sessions/{sid}/turn-audio", response_model=TurnOut, dependencies=[Depends(require_token)])
def turn_audio(sid: str, file: UploadFile = File(...)):
    from stt.whisper_stt import transcribe_audio
    sess = _session(sid)
    _ensure_open(sess)
    suffix = Path(file.filename or "audio.m4a").suffix.lower() or ".m4a"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(file.file.read())
        path = tmp.name
    try:
        heard = transcribe_audio(path, prompt=sess.channel.hint)["text"]
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Ses yazıya çevrilemedi: {e}")
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    msgs = STATE["manager"].turn(sess, heard or "", kind="audio")
    # Ekranda kullanıcının söylediği gösterilir; "[sigara kullanımı, ~20 adet/gün]" gibi tıbbi terim notları
    # yalnız çözümleme içindir.
    shown = re.sub(r"\s*\[[^\]]*\]", "", heard or "").strip()
    return _turn_out(sess, msgs, heard=shown)


@app.post("/sessions/{sid}/end", response_model=TurnOut, dependencies=[Depends(require_token)])
def end_session(sid: str):
    """Görüşmeyi yarıda bitirir (istemcideki 'Bitir' düğmesi). Bitmiş bir oturumda etkisizdir."""
    sess = _session(sid)
    msgs = STATE["manager"].end(sess)
    return _turn_out(sess, msgs)


@app.get("/sessions/{sid}", dependencies=[Depends(require_token)])
def get_session(sid: str):
    sess = _session(sid)
    ev = {k: v for k, v in sess.agent.evidence.items()}
    res = _result(sess) if sess.status == "finished" else None
    return {"session_id": sess.id, "status": sess.status, "model": sess.model_version,
            "nlp_mode": sess.nlp_mode, "transcript": sess.transcript, "evidence": ev,
            "result": res.model_dump() if res else None, "error": sess.error or None}


@app.post("/sessions/{sid}/client-log", dependencies=[Depends(require_token)])
def client_log(sid: str, body: ClientLog):
    """İstemci teşhis satırı (ör. ses kaydı neden atıldı) → konuşma kaydına '# istemci: …' olarak yazılır."""
    sess = _session(sid)
    n = getattr(sess, "_client_logs", 0)
    if n < 100:                                      # oturum başına sınır
        sess._client_logs = n + 1
        sess.agent.transcript.note("istemci: " + body.text.replace("\n", " "))
    return {"ok": True}


@app.get("/sessions/{sid}/transcript.txt", dependencies=[Depends(require_token)])
def get_transcript(sid: str):
    """Konuşma kaydı (agent:/user: satırları). Hata notu ekleyip tools/replay_conversation.py ile oynatın."""
    from fastapi.responses import PlainTextResponse
    sess = _session(sid)
    return PlainTextResponse(sess.agent.transcript.text(), headers={
        "Content-Disposition": f'attachment; filename="praevidio_{sess.id}.txt"'})


@app.get("/sessions/{sid}/report", dependencies=[Depends(require_token)])
def get_report(sid: str):
    sess = _session(sid)
    path = sess.agent.report_path
    if not path or not Path(path).exists():
        raise HTTPException(status_code=404, detail="Rapor henüz hazır değil.")
    media = "application/pdf" if str(path).endswith(".pdf") else "text/html"
    return FileResponse(path, media_type=media, filename=Path(path).name)


@app.get("/tts/{key}.mp3")
def tts(key: str):
    text = STATE["tts_texts"].get(key)
    if text is None:
        raise HTTPException(status_code=404, detail="Bilinmeyen ses anahtarı.")
    ch = STATE["tts_channel"]
    out = ch.audio_for(text)        # bozuk/yarım önbellek dosyası yeniden üretilir; sayılar yazıyla seslendirilir
    if out is None:
        raise HTTPException(status_code=502, detail="Ses sentezlenemedi (TTS sağlayıcısı/anahtar).")
    return FileResponse(out, media_type="audio/mpeg")
