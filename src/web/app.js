// SPDX-License-Identifier: AGPL-3.0-or-later · Copyright (C) 2026 Samed KIZILHAN — Praevidio AI
// Praevidio AI — PWA istemcisi. Backend: src/api/server.py (aynı origin, /sessions…).
"use strict";

const $ = (id) => document.getElementById(id);
// Sık yapılan yazım hatasına tolerans: "?token=abc?nlp=llm" (ikinci "?" yerine "&" olmalı) → doğru ayrıştır
const params = new URLSearchParams("?" + location.search.slice(1).replace(/\?/g, "&"));
const CFG = {
  model: params.get("model") || "v3",          // ?model=v2 ile bahar modeli
  nlp: params.get("nlp") || null,              // ?nlp=llm | keyword (boşsa sunucu varsayılanı)
  token: params.get("token") || "",            // sunucu PRAEVIDIO_API_TOKEN kullanıyorsa
};
const VAD = { maxMs: 30000, noSpeechMs: 8000, silenceMs: 1600, minLevel: 0.012, blindMaxMs: 12000,
              speechLevel: 0.03,     // ilk 300 ms'de bu düzeyin üstü ortam gürültüsü değil, konuşmadır
              prerollMs: 450 };      // mikrofon, sorunun sesi bitmeden bu kadar önce açılır

const S = {                                    // istemci durumu
  sid: null, status: null, hint: "", busy: false,
  mode: loadMode(),                            // "voice" | "text" — kullanıcı başta seçer
  stream: null, recorder: null, recording: false, audioQueue: [], playing: false, result: null,
};

// ───────── yardımcılar ─────────
function loadPref(k, d) { try { const v = localStorage.getItem("pv-" + k); return v === null ? d : v === "1"; } catch { return d; } }
function savePref(k, v) { try { localStorage.setItem("pv-" + k, v ? "1" : "0"); } catch { /* özel mod */ } }
function loadMode() { try { return localStorage.getItem("pv-mode") === "text" ? "text" : "voice"; } catch { return "voice"; } }
function icon(name) {                          // index.html içindeki <symbol id="i-…"> simgelerinden biri
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "icon"); svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", "#i-" + name); svg.appendChild(use);
  return svg;
}
function setMode(m) {
  S.mode = m; try { localStorage.setItem("pv-mode", m); } catch { /* özel mod */ }
  document.body.classList.toggle("mode-voice", m === "voice");
  document.body.classList.toggle("mode-text", m === "text");
  const b = $("btn-mode"), label = document.createElement("span");     // düğme, GEÇİLECEK modu gösterir
  label.textContent = m === "voice" ? "Yazılı" : "Sesli";
  b.replaceChildren(icon(m === "voice" ? "keyboard" : "mic"), label);
  b.setAttribute("aria-label", m === "voice" ? "Yazılı görüşmeye geç" : "Sesli görüşmeye geç");
  voice("idle");
}
// Sesli modda mikrofonun üstündeki durum satırı: kullanıcı sıranın kimde olduğunu her an görür.
const VOICE_TEXT = {
  idle: "Konuşmak için mikrofona dokunun.",
  speaking: "Soruyu okuyorum… Beklemeden cevaplamak için mikrofona ya da bir seçeneğe dokunabilirsiniz.",
  listening: "Dinliyorum… Bitirince susmanız yeterli.",
  thinking: "Cevabınızı değerlendiriyorum…",
};
function voice(state, text) {
  document.body.dataset.voice = state;
  $("mic-status").textContent = S.mode === "voice" ? (text || VOICE_TEXT[state] || "") : "";
}
function setProgress(p) {
  const v = Math.round(Math.max(0, Math.min(1, Number(p) || 0)) * 100);
  $("progress-bar").style.width = v + "%"; $("progress").setAttribute("aria-valuenow", String(v));
}
const micSupported = () => window.isSecureContext && navigator.mediaDevices && window.MediaRecorder;
function pct(n) {                              // %10 altında iki ondalık: bant sınırında "%1,49 Düşük" net okunur
  const d = Number(n) < 10 ? 2 : 1;
  return "%" + Number(n).toLocaleString("tr-TR", { minimumFractionDigits: d, maximumFractionDigits: d });
}
function show(view) {
  for (const v of ["welcome", "chat", "result"]) $("view-" + v).hidden = v !== view;
  for (const id of ["composer", "btn-mode", "btn-end", "progress"]) $(id).hidden = view !== "chat";
}
function toast(msg, ms = 4000) { const t = $("toast"); t.textContent = msg; t.hidden = false; clearTimeout(t._h); t._h = setTimeout(() => (t.hidden = true), ms); }
function hideToast() { const t = $("toast"); clearTimeout(t._h); t.hidden = true; }
function setBusy(b) {
  S.busy = b; $("composer").classList.toggle("busy", b); $("typing").hidden = !b;
  if (b) { voice("thinking"); scrollDown(); }
}
function scrollDown() { requestAnimationFrame(() => window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" })); }

async function api(path, opts = {}) {
  const headers = Object.assign({}, opts.headers || {});
  if (CFG.token) headers["Authorization"] = "Bearer " + CFG.token;
  if (opts.json !== undefined) { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(opts.json); }
  const r = await fetch(path, { method: opts.method || "GET", headers, body: opts.body });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(data.detail || ("HTTP " + r.status)); e.status = r.status; throw e; }
  return data;
}

// ───────── mesajlar ve ses ─────────
function addMessage(role, text, audioUrl) {
  const el = document.createElement("div");
  el.className = "msg " + role;
  el.textContent = text;
  if (audioUrl) {
    const b = document.createElement("button");
    b.className = "replay"; b.type = "button"; b.appendChild(icon("volume")); b.setAttribute("aria-label", "Tekrar dinle");
    b.onclick = () => { stopAudio(); enqueueAudio([audioUrl], true); };
    el.appendChild(b);
  }
  $("messages").appendChild(el);
  scrollDown();
}

function enqueueAudio(urls, force = false) {
  if (S.mode !== "voice" && !force) return Promise.resolve();   // yazılı modda otomatik okuma yok
  S.audioQueue.push(...urls.filter(Boolean));
  return playNext();
}
function playNext() {
  return new Promise((resolve) => {
    const step = () => {
      const url = S.audioQueue.shift();
      if (!url) { S.playing = false; if (document.body.dataset.voice === "speaking") voice("idle"); return resolve(); }
      S.playing = true; voice("speaking");
      const p = $("player");
      p.onended = step; p.onerror = step;
      // Kullanıcı soru biter bitmez konuşmaya başlıyor; kayıt ancak ses dosyası bittikten sonra açılınca ilk
      // heceler kaçıyordu (17 Ara 2026). Son sorunun sesi bitmeden az önce kayıt başlatılır; düzey ölçümü
      // ses gerçekten bitene kadar bekler (startRecording içindeki S.playing denetimi).
      p.ontimeupdate = () => {
        if (!S.armMic || S.audioQueue.length || !isFinite(p.duration)) return;
        if ((p.duration - p.currentTime) * 1000 <= VAD.prerollMs) { S.armMic = false; startRecording(true, true); }
      };
      p.src = url;
      p.play().catch(step);                   // otomatik oynatma engellenirse sıradakine geç
    };
    if (S.playing) { const wait = setInterval(() => { if (!S.playing) { clearInterval(wait); resolve(); } }, 200); return; }
    step();
  });
}
function stopAudio() {
  S.audioQueue = []; S.armMic = false; const p = $("player"); p.pause(); p.onended = null; p.ontimeupdate = null; S.playing = false;
  if (document.body.dataset.voice === "speaking") voice("idle");
}
// Oynatıcıyı boşalt: durdurulan ses oynatıcıda kalırsa bir sonraki play() onu KALDIĞI YERDEN sürdürür
// (3 Ara 2026: "Yeni değerlendirme"den sonra yazılı görüşme başlatılınca önceki sonucun özeti okunmaya devam etti).
function resetPlayer() { stopAudio(); const p = $("player"); p.onerror = null; p.removeAttribute("src"); p.load(); }
// iOS, kullanıcı dokunuşuyla bir kez çalmış oynatıcıya sonradan kendiliğinden çalma izni verir: dokunuş anında
// kısa bir sessizlik çalınır (önceki oturumdan kalan ses değil).
const SILENCE = "data:audio/wav;base64,UklGRkQDAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YSADAACAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgA==";
function unlockPlayer() { const p = $("player"); p.onended = null; p.onerror = null; p.src = SILENCE; p.play().catch(() => {}); }

function renderChips(options) {
  const box = $("chips"); box.innerHTML = "";
  const opts = (options || []).slice();          // sunucu her soru için hazır cevapları gönderir (iki modda da aynı)
  opts.push("Bu ne demek?");                     // ara soru: ajan açıklar, sonra soruyu tekrar sorar
  for (const o of opts) {
    const b = document.createElement("button");
    b.className = "chip" + (o === "Bu ne demek?" ? " ask" : ""); b.type = "button"; b.textContent = o;
    b.onclick = () => { primeAudio(); cancelRecording(); sendText(o); };
    box.appendChild(b);
  }
}

// ───────── tur akışı ─────────
async function handleTurn(data) {
  if (data.session_id && data.session_id !== S.sid) return;      // bitirilmiş/eski oturumun geciken cevabı
  S.status = data.status; S.hint = data.hint || "";
  if (data.progress !== undefined) setProgress(data.progress);
  if (data.heard !== undefined && data.heard !== null) addMessage("user", data.heard || "(anlaşılamadı)");
  const urls = [];
  for (const m of data.messages || []) { addMessage("agent", m.text, m.audio_url); urls.push(m.audio_url); }
  renderChips(data.status === "awaiting_input" ? data.options : []);
  setBusy(false); voice("idle");

  if (data.status === "finished") {
    cancelRecording(); releaseMic();                 // görüşme bitti: mikrofon kapatılır (telefondaki gösterge söner)
    S.result = data.result;
    renderResult(data.result);
    enqueueAudio(urls.slice(-1)).then(() => {});     // sonuç özetini oku (yalnız sesli modda)
    setTimeout(() => { show("result"); window.scrollTo({ top: 0 }); }, 600);
    return;
  }
  if (data.status === "ended") {                    // kullanıcı "görüşmeyi bitir" dedi
    await enqueueAudio(urls);
    toast("Görüşme sonlandırıldı.");
    setTimeout(restart, 1200);
    return;
  }
  if (data.status === "error" || data.status === "expired") {
    toast(data.status === "expired" ? "Oturumun süresi doldu. Yeniden başlayalım." : "Bir hata oluştu: " + (data.error || ""));
    return;
  }
  S.armMic = S.mode === "voice" && S.status === "awaiting_input";    // son ses biterken mikrofonu erken aç
  await enqueueAudio(urls);
  S.armMic = false;
  if (S.mode === "voice" && S.status === "awaiting_input" && !S.busy) startRecording(true);   // erken açıldıysa bir şey yapmaz
}

async function startSession(mode) {
  resetPlayer();                                  // önceki oturumdan ses kalmasın
  if (mode === "voice") { primeAudio(); unlockPlayer(); }   // dokunuş anında (await'ten ÖNCE) ses ölçümünü ve oynatıcıyı aç
  if (mode === "voice") {                         // mikrofon iznini başta, kullanıcı dokunuşuyla iste
    if (!micSupported()) {
      toast("Bu bağlantıda mikrofon kullanılamıyor (https gerekir). Yazılı görüşmeyle devam ediyoruz.", 6000);
      mode = "text";
    } else {
      try { await ensureStream(); }
      catch { toast("Mikrofon izni verilmedi. Yazılı görüşmeyle devam ediyoruz.", 5000); mode = "text"; }
    }
  }
  setMode(mode);
  for (const id of ["btn-start-voice", "btn-start-text"]) $(id).disabled = true;
  try {
    const body = { model: CFG.model, tts: true, client: "pwa-" + mode };
    if (CFG.nlp) body.nlp_mode = CFG.nlp;
    $("messages").innerHTML = ""; hideToast(); setProgress(0);
    show("chat"); setBusy(true);
    S.sid = null;
    const data = await api("/sessions", { method: "POST", json: body });
    S.sid = data.session_id;
    await handleTurn(data);
  } catch (e) {
    setBusy(false); show("welcome");
    toast(e.status === 401
      ? "Erişim anahtarı (token) eksik ya da hatalı. Adres şu biçimde olmalı: …/app/?token=ANAHTAR&nlp=llm"
      : "Sunucuya bağlanılamadı: " + e.message, 9000);
  } finally { for (const id of ["btn-start-voice", "btn-start-text"]) $(id).disabled = false; }
}

async function sendText(text) {
  text = (text || "").trim();
  if (!text || S.busy || S.status !== "awaiting_input") return;
  stopAudio();
  addMessage("user", text);
  setBusy(true);
  try { await handleTurn(await api(`/sessions/${S.sid}/turn`, { method: "POST", json: { text } })); }
  catch (e) { setBusy(false); voice("idle"); toast("Gönderilemedi: " + e.message); }
}

async function sendAudio(blob, ext) {
  setBusy(true);
  const fd = new FormData();
  fd.append("file", blob, "cevap." + ext);
  try { await handleTurn(await api(`/sessions/${S.sid}/turn-audio`, { method: "POST", body: fd })); }
  catch (e) { setBusy(false); voice("idle"); toast("Ses gönderilemedi: " + e.message + " — seçeneklere dokunabilir ya da yazılıya geçebilirsiniz.", 6000); }
}

// ───────── ses kaydı (susunca otomatik durur) ─────────
function pickMime() {
  const c = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];
  for (const m of c) if (window.MediaRecorder && MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(m)) return m;
  return "";
}
function extFor(mime) { return /mp4/.test(mime) ? "m4a" : /ogg/.test(mime) ? "ogg" : "webm"; }

async function ensureStream() {
  if (S.stream && S.stream.active) return S.stream;
  S.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  return S.stream;
}

// Ses düzeyi ölçümü için TEK AudioContext: kullanıcı dokunuşunda oluşturulup "resume" edilir.
// (15 Kas 2026 telefon denemesi: her kayıtta dokunuşsuz oluşturulan context iOS'ta "suspended" kalıyor,
//  ölçüm hep 0 okuyor ve kayıt "Sizi duyamadım" diye atılıyordu.)
function audioCtx() {
  if (!S.actx || S.actx.state === "closed") S.actx = new (window.AudioContext || window.webkitAudioContext)();
  return S.actx;
}
function primeAudio() { try { const c = audioCtx(); if (c.state !== "running") c.resume().catch(() => {}); } catch { /* yok */ } }
function clientLog(text) {                       // teşhis satırı → konuşma kaydına "# istemci: …" olarak düşer
  if (!S.sid) return;
  api(`/sessions/${S.sid}/client-log`, { method: "POST", json: { text: String(text).slice(0, 300) } }).catch(() => {});
}
function deviceTag() {
  const ua = navigator.userAgent || "";
  const os = (ua.match(/iPhone|iPad|Android|Macintosh|Windows|Linux/) || ["?"])[0];
  const br = (ua.match(/CriOS|FxiOS|EdgiOS|Edg|Chrome|Firefox|Safari/) || ["?"])[0];
  return `${os}/${br}`;
}

async function startRecording(auto = false, preroll = false) {
  if (S.recording || S.busy || S.status !== "awaiting_input") return;
  if (!micSupported()) {
    toast("Ses kaydı için güvenli bağlantı (https veya localhost) gerekir. Yazılı görüşmeye geçtik.", 6000);
    setMode("text"); return;
  }
  if (!preroll) stopAudio();                      // erken açılışta sorunun son hecesi çalmaya devam eder
  S.recording = true;                             // aşağıdaki await sırasında ikinci bir kayıt başlamasın
  let stream;
  try { stream = await ensureStream(); }
  catch { S.recording = false; toast("Mikrofon izni verilmedi. Yazılı görüşmeye geçtik."); setMode("text"); return; }
  if (S.busy || S.status !== "awaiting_input") { S.recording = false; return; }   // bu arada bir düğmeye basıldı

  const mime = pickMime();
  const rec = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
  const chunks = [];
  let spoke = false, stopped = false, blind = false, maxRms = 0, thr = VAD.minLevel;
  rec.ondataavailable = (e) => e.data && e.data.size && chunks.push(e.data);

  // Basit VAD: ortam gürültüsünü ölç, konuşma başladıktan sonra sessizlikte dur
  const ctx = audioCtx();
  if (ctx.state !== "running") { try { await ctx.resume(); } catch { /* aşağıda "kör" moda düşer */ } }
  const src = ctx.createMediaStreamSource(stream);
  const an = ctx.createAnalyser(); an.fftSize = 1024;
  const mute = ctx.createGain(); mute.gain.value = 0;        // Safari: hedefe bağlı olmayan düğüm işlenmeyebilir
  src.connect(an); an.connect(mute); mute.connect(ctx.destination);
  const fbuf = new Float32Array(an.fftSize), bbuf = new Uint8Array(an.fftSize);
  const level = () => {
    let sum = 0;
    if (an.getFloatTimeDomainData) { an.getFloatTimeDomainData(fbuf); for (const v of fbuf) sum += v * v; }
    else { an.getByteTimeDomainData(bbuf); for (const b of bbuf) { const v = (b - 128) / 128; sum += v * v; } }
    return Math.sqrt(sum / an.fftSize);
  };
  let t0 = performance.now(), noise = 0, nSamples = 0, lastVoice = t0, floor = null;

  const finish = (discard, silent = false) => {
    if (stopped) return; stopped = true;
    clearInterval(timer);
    try { src.disconnect(); an.disconnect(); mute.disconnect(); } catch { /* zaten kopuk */ }
    S.recording = false; $("btn-mic").classList.remove("recording");
    $("btn-mic").setAttribute("aria-label", "Konuşarak cevap ver");
    voice("idle");
    const secs = ((performance.now() - t0) / 1000).toFixed(1);
    rec.onstop = () => {
      const blob = new Blob(chunks, { type: rec.mimeType || mime || "audio/webm" });
      const diag = `ctx=${ctx.state} maxRms=${maxRms.toFixed(4)} eşik=${thr.toFixed(4)} süre=${secs}s ` +
                   `mime=${rec.mimeType || mime || "?"} boyut=${blob.size} cihaz=${deviceTag()}`;
      if (silent) return;
      // "Kör" ölçüm (hep ~0): konuşma olup olmadığı bilinemez → kaydı atma, sunucudaki STT karar versin
      const heard = (spoke || blind) && !discard && blob.size > 1500;
      if (!heard) {
        S.voiceFails = (S.voiceFails || 0) + 1;
        clientLog(`ses kaydı atıldı (${blind ? "ölçüm kör" : "konuşma algılanmadı"}): ${diag}`);
        toast(S.voiceFails >= 2
          ? "Sizi yine duyamadım. Bir seçeneğe dokunabilir ya da üstteki düğmeyle yazılıya geçebilirsiniz."
          : "Sizi duyamadım. Mikrofona dokunup tekrar deneyin ya da bir seçeneğe dokunun.", 6000);
        return;
      }
      S.voiceFails = 0;
      clientLog(`ses gönderildi${blind ? " (ölçüm kör, elle durduruldu)" : ""}: ${diag}`);
      sendAudio(blob, extFor(rec.mimeType || mime));
    };
    rec.stop();
  };
  const timer = setInterval(() => {
    const rms = level(), now = performance.now();
    maxRms = Math.max(maxRms, rms);
    if (S.playing) { t0 = now; lastVoice = now; return; }     // soru hâlâ çalıyor: saat ses bitince başlar
    if (now - t0 < 300) {
      // Ortam gürültüsü ölçülür. Kullanıcı bu sırada konuşmaya başladıysa sesi gürültü sayılmaz: eskiden eşik
      // konuşmanın üstüne çıkıyor, konuşma "duyulmadı" sayılıp kayıt atılıyordu.
      if (rms > Math.max(VAD.speechLevel, (S.noiseFloor || 0) * 4)) { spoke = true; lastVoice = now; }
      else { noise += rms; nSamples++; }
      return;
    }
    if (floor === null) {                                     // ölçüm penceresi bitti: bu oturumun gürültü tabanı
      floor = nSamples ? noise / nSamples : (S.noiseFloor || 0);
      if (nSamples) S.noiseFloor = floor;
    }
    if (!blind && now - t0 > 1500 && maxRms < 0.0008) {       // ölçüm çalışmıyor → elle durdurma moduna geç
      blind = true;
      voice("listening", "Dinliyorum… Bitirince mikrofona dokunun.");
    }
    // Gürültü bastırmalı mikrofonda sessizlik de ~0 okunur: kullanıcı ilk 1,5 sn sustuysa "kör" sanılıyordu ve
    // otomatik durma kapanıyordu (3 Ara 2026, Mac/Chrome). Sonradan gerçek bir düzey görülürse ölçüm çalışıyordur.
    if (blind && rms > VAD.minLevel) {
      blind = false; spoke = true; lastVoice = now;
      voice("listening");
    }
    if (blind) { if (now - t0 > VAD.blindMaxMs) finish(false); return; }
    thr = Math.max(VAD.minLevel, floor * 2.5);
    if (rms > thr) { spoke = true; lastVoice = now; }
    if (spoke && now - lastVoice > VAD.silenceMs) finish(false);
    else if (!spoke && now - t0 > VAD.noSpeechMs) finish(true);
    else if (now - t0 > VAD.maxMs) finish(false);
  }, 100);

  S.recording = true;
  S.stopRecording = () => finish(false);
  S.cancelRecording = () => finish(true, true);
  $("btn-mic").classList.add("recording");
  $("btn-mic").setAttribute("aria-label", "Kaydı bitir");
  voice("listening");
  rec.start();                                   // dilimsiz: Safari'de tek, bütün bir mp4 üretir
}

function cancelRecording() { if (S.recording && S.cancelRecording) S.cancelRecording(); }
function releaseMic() { if (S.stream) { S.stream.getTracks().forEach((t) => t.stop()); S.stream = null; } }

// ───────── sonuç ─────────
function bandOf(r) {
  if (r.risk_6y_factors === null || r.risk_6y_factors === undefined) return { cls: r.risk_level, label: r.risk_level_tr };
  const lvl = r.risk_level_factors || "moderate";
  return { cls: lvl === "low" ? "below" : lvl, label: r.risk_level_factors_display_tr || r.risk_level_factors_tr || "" };
}
function setText(id, txt, box) {               // boş metin → öğeyi (ya da verilen kartı) gizle
  $(id).textContent = txt || ""; $(box || id).hidden = !txt;
}
function renderResult(r) {
  if (!r) return;
  // 1) Ne yapmalı: kısa sürede hekim gerekiyorsa kırmızı kart ve gerekçeler; değilse öneri.
  const urgent = r.urgent_assessment ?? (r.alarm && r.alarm.level === "urgent");
  const reasons = (r.urgent_reasons_plain_tr && r.urgent_reasons_plain_tr.length) ? r.urgent_reasons_plain_tr
    : (r.urgent_reasons_tr && r.urgent_reasons_tr.length) ? r.urgent_reasons_tr : ((r.alarm && r.alarm.reasons_tr) || []);
  // Belirti bildirilmiş ama kısa sürede hekim gerekmiyor: öneri yine en üstte ve belirgin (amber), sessiz bir not değil
  const advise = !urgent && r.symptom_level === "low" && !!r.symptom_message_tr;
  $("action").classList.toggle("urgent", !!urgent); $("action").classList.toggle("advise", advise);
  $("action-title").textContent = urgent ? "Kısa sürede bir hekime başvurun"
    : advise ? "Belirtileriniz sürüyorsa aile hekiminize görünün" : "Önerimiz";
  const list = $("alarm-reasons"); list.replaceChildren();
  if (urgent) for (const x of reasons) { const li = document.createElement("li"); li.textContent = x; list.appendChild(li); }
  // "tanı koymaz" uyarısı sayfanın altında zaten duruyor → öneri metninde tekrar etme
  $("recommendation").textContent = (r.recommendation_tr || "").replace(" Bu bir tarama aracıdır, tanı koymaz.", "");
  setText("symptom-note", advise ? r.symptom_message_tr : "");

  // 2) 6 yıllık risk: sayı + bant; küçük yüzde önemsiz görünmesin diye aynı paydada "siz / yaşıtınız" çubukları
  $("risk6y").textContent = pct(r.risk_6y_factors ?? r.risk_score);
  const b = bandOf(r); const band = $("band");
  band.textContent = b.label; band.className = "band " + b.cls;
  const nf = (v) => Number(v).toLocaleString("tr-TR", { maximumFractionDigits: v < 10 ? 1 : 0 });
  const hasFreq = r.frequency_per && r.frequency_you !== null && r.frequency_you !== undefined && r.relative_risk_peers >= 1.5;
  $("freq").hidden = !hasFreq;
  if (hasFreq) {
    $("freq-title").textContent = `Önümüzdeki 6 yılda, ${nf(r.frequency_per)} kişiden kaçının tanı alması beklenir?`;
    $("freq-you").textContent = nf(r.frequency_you); $("freq-peer").textContent = nf(r.frequency_peer);
    $("freq-bar-you").style.width = "100%";
    $("freq-bar-peer").style.width = Math.max(1, Math.min(100, (r.frequency_peer / r.frequency_you) * 100)) + "%";
  }
  // Çubuklar sayıları zaten veriyor → altına yalnız tek cümlelik karşılaştırma ("… yaklaşık 24 kat")
  setText("relative", r.relative_message_tr ? "Riskiniz: " + r.relative_message_tr.charAt(0).toLowerCase() + r.relative_message_tr.slice(1) : "");

  // 3) Ayrıntılar: yalnız söyleyecek bir şey varsa
  // Sigara projeksiyonu: tek cümle yerine başlıkta yaş, altında iki sayı. Cümle bugünkü riskin hemen altında
  // durunca "bırakırsam %0,19, şimdi %0,16, artıyor mu?" diye okunuyordu (13 Ara 2026); iki sayı da o yaşa ait.
  const proj = r.projection_age != null && r.projection_continue_6y != null && r.projection_quit_6y != null;
  $("projection-card").hidden = !proj;
  if (proj) {
    $("projection-title").textContent = `${Number(r.projection_age).toLocaleString("tr-TR")} yaşına geldiğinizde 6 yıllık riskiniz`;
    $("projection-continue").textContent = pct(r.projection_continue_6y);
    $("projection-quit").textContent = pct(r.projection_quit_6y);
  }
  // Risk yüzdesi eşiğin altında ama yaş + sigara ölçütü taramaya uygun olabilir: iki cümle çelişkili okunmasın
  let scr = (r.screening && r.screening.eligible === true)
    ? (r.screening.message_tr || "Yaşınız ve sigara öykünüz düşük doz akciğer tomografisiyle tarama ölçütlerini karşılıyor.") : "";
  if (scr && b.cls === "below") scr = "Risk yüzdeniz eşiğin altında olsa da " + scr.charAt(0).toLowerCase() + scr.slice(1);
  setText("screening", scr, "screening-card");
  $("btn-report").disabled = !r.report_url;
}

async function openReport() {
  const url = S.result && S.result.report_url;
  if (!url) return;
  if (!CFG.token) { window.open(url, "_blank"); return; }
  const w = window.open("", "_blank");                       // açılır pencere engeline karşı önce aç
  try {
    const r = await fetch(url, { headers: { Authorization: "Bearer " + CFG.token } });
    const blobUrl = URL.createObjectURL(await r.blob());
    if (w) w.location = blobUrl; else window.location = blobUrl;
  } catch (e) { if (w) w.close(); toast("Rapor açılamadı: " + e.message); }
}

async function downloadTranscript() {         // agent:/user: satırları — hata notu ekleyip geri gönderilebilir
  if (!S.sid) return;
  try {
    const headers = CFG.token ? { Authorization: "Bearer " + CFG.token } : {};
    const r = await fetch(`/sessions/${S.sid}/transcript.txt`, { headers });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob()); a.download = `praevidio_${S.sid}.txt`;
    document.body.appendChild(a); a.click(); a.remove();
  } catch (e) { toast("Kayıt indirilemedi: " + e.message); }
}

async function endSession() {                    // üstteki "Bitir" düğmesi
  const sid = S.sid;
  cancelRecording(); stopAudio(); setBusy(false);
  restart();
  toast("Görüşme sonlandırıldı.");
  if (sid) { try { await api(`/sessions/${sid}/end`, { method: "POST" }); } catch { /* oturum zaten kapanmış olabilir */ } }
}

function restart() {
  cancelRecording(); resetPlayer(); releaseMic();
  Object.assign(S, { sid: null, status: null, hint: "", result: null, recording: false });
  $("messages").innerHTML = ""; $("chips").innerHTML = ""; setProgress(0);
  show("welcome");
}

// ───────── olaylar ─────────
$("btn-start-voice").onclick = () => startSession("voice");
$("btn-start-text").onclick = () => startSession("text");
$("btn-mode").onclick = async () => {
  if (S.mode === "voice") { cancelRecording(); stopAudio(); setMode("text"); $("input-text").focus(); return; }
  primeAudio(); stopAudio(); unlockPlayer();
  if (!micSupported()) { toast("Bu bağlantıda mikrofon kullanılamıyor (https gerekir).", 5000); return; }
  try { await ensureStream(); } catch { toast("Mikrofon izni verilmedi."); return; }
  setMode("voice");
  if (S.status === "awaiting_input" && !S.busy) startRecording(true);
};
$("btn-end").onclick = endSession;
$("btn-restart").onclick = restart;
$("btn-report").onclick = openReport;
$("btn-transcript").onclick = downloadTranscript;
$("btn-mic").onclick = () => { primeAudio(); return S.recording ? S.stopRecording() : startRecording(false); };
$("form-text").onsubmit = (e) => { e.preventDefault(); const i = $("input-text"); sendText(i.value); i.value = ""; };
setMode(S.mode);

api("/health").then((h) => {
  if (params.has("debug")) $("server-status").textContent = `Sunucu hazır · model ${CFG.model} · ${CFG.nlp || h.default_nlp_mode} modu`;
}).catch(() => {
  $("server-status").textContent = "Sunucuya şu an ulaşılamıyor. Lütfen biraz sonra tekrar deneyin.";
  for (const id of ["btn-start-voice", "btn-start-text"]) $(id).disabled = true;
});

if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("sw.js").catch(() => {});
