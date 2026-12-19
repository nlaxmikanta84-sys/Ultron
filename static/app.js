/* ULTRON front-end: HUD, push-to-talk, wake word, spoken replies, settings. No build step. */
"use strict";
const $ = (id) => document.getElementById(id);
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const VOICES = ["Kore","Puck","Charon","Fenrir","Zephyr","Aoede","Leda","Orus","Callirrhoe","Autonoe","Enceladus",
  "Iapetus","Umbriel","Algieba","Despina","Erinome","Algenib","Rasalgethi","Laomedeia","Achernar","Alnilam",
  "Schedar","Gacrux","Pulcherrima","Achird","Zubenelgenubi","Vindemiatrix","Sadachbia","Sadaltager","Sulafat"];
const EDITABLE = ["GEMINI_API_KEY","VOICE_NAME","STT_LANG","GOOGLE_CLIENT_ID","GOOGLE_CLIENT_SECRET","DEFAULT_CITY",
  "STOCK_WATCHLIST","YT_HANDLE","YOUTUBE_API_KEY","TIMEZONE"];
// "Hey Ultron" + the ways speech engines mis-hear it (Roman + Devanagari)
const WAKE = /(?:\b(?:hey|hay|hi|ok|okay)\b[\s,]*|(?:है|हे|हेय|हाय)\s*)?(?:\b(?:ultron|ultran|altron|altran|oltron|alt\s?ron|ul\s?tron)|अल्ट्रॉन|अल्ट्रोन|अल्ट्रान|उल्ट्रॉन|उल्ट्रोन|ऑल्ट्रॉन)/i;

let pin = localStorage.getItem("ultron_pin") || "";
let local = JSON.parse(localStorage.getItem("ultron_local") || "{}");
if (local.speak === undefined) local.speak = true;
if (local.fast === undefined) local.fast = true;   // browser voice = turant, Gemini voice = slow
if (local.gemstt === undefined) local.gemstt = !!navigator.standalone && /iPhone|iPad/.test(navigator.userAgent);
let cfg = { STT_LANG: "hi-IN" };
let history = [];
let state = "idle", busy = false, wakeOn = false, wakeRec = null, activeRec = null, userStop = false;
let audioCtx = null, analyser = null, currentStop = null, ttsCooldown = 0;

const saveLocal = () => localStorage.setItem("ultron_local", JSON.stringify(local));

/* ---------------------------------------------------------------- UI helpers */
function setState(s) {
  state = s;
  $("orb").dataset.state = s;
  $("stateLabel").textContent = { idle: "STANDBY", listening: "LISTENING", thinking: "PROCESSING", speaking: "SPEAKING" }[s];
  $("micBtn").classList.toggle("live", s === "listening");
  if (s !== "speaking" && s !== "listening") level(0);
}
const level = (v) => document.documentElement.style.setProperty("--lvl", v.toFixed(3));
const caption = (t) => ($("caption").textContent = t || "");
function addMsg(kind, text) {
  const d = document.createElement("div");
  d.className = "msg " + kind;
  d.textContent = text;
  $("transcript").appendChild(d);
  scrollDown();
}
function scrollDown() { const t = $("transcript"); t.scrollTop = t.scrollHeight; }
function addCard(title, text) {
  const d = document.createElement("div");
  d.className = "card";
  d.innerHTML = `<h5 class="mono"></h5><pre></pre>`;
  d.querySelector("h5").textContent = title;
  d.querySelector("pre").textContent = text;
  $("transcript").appendChild(d);
  scrollDown();
}
function addLink(label, url) {
  const a = document.createElement("a");
  a.className = "act"; a.href = url; a.target = "_blank"; a.rel = "noopener"; a.textContent = label;
  $("transcript").appendChild(a);
  scrollDown();
}

/* ------------------------------------------------------------------- network */
async function api(path, opt = {}) {
  const headers = Object.assign({}, opt.headers || {});
  if (pin) headers["X-Ultron-Pin"] = pin;
  const init = { method: opt.method || "GET", headers, body: opt.body };
  if (opt.json !== undefined) { headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opt.json); }
  const r = await fetch(path, init);
  if (r.status === 401) { openSettings(); throw new Error("PIN chahiye ya galat hai. Settings me daalo."); }
  if (!r.ok) {
    let m = "Error " + r.status;
    try { m = (await r.json()).error || m; } catch (_) {}
    throw new Error(m);
  }
  return (r.headers.get("content-type") || "").includes("json") ? r.json() : r.arrayBuffer();
}

/* --------------------------------------------------------------------- audio */
function getCtx() {
  if (!audioCtx) {
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    analyser = audioCtx.createAnalyser();
    analyser.fftSize = 512;
    analyser.connect(audioCtx.destination);
  }
  if (audioCtx.state === "suspended") audioCtx.resume();
  return audioCtx;
}
function stopSpeaking() {
  if (currentStop) { try { currentStop(); } catch (_) {} currentStop = null; }
  if ("speechSynthesis" in window) speechSynthesis.cancel();
}
async function playWav(buf) {
  const ac = getCtx();
  const audio = await ac.decodeAudioData(buf.slice(0));
  const src = ac.createBufferSource();
  src.buffer = audio;
  src.connect(analyser);
  const data = new Uint8Array(analyser.fftSize);
  let raf = 0;
  const tick = () => {
    analyser.getByteTimeDomainData(data);
    let sum = 0;
    for (const v of data) { const x = (v - 128) / 128; sum += x * x; }
    level(Math.min(1, Math.sqrt(sum / data.length) * 3.2));
    raf = requestAnimationFrame(tick);
  };
  setState("speaking");
  tick();
  await new Promise((res) => { src.onended = res; currentStop = () => { src.onended = null; src.stop(); res(); }; src.start(); });
  cancelAnimationFrame(raf);
  level(0);
}
function browserSpeak(text) {
  return new Promise((res) => {
    if (!("speechSynthesis" in window)) return res();
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = "hi-IN"; u.rate = 1.02;
    const v = speechSynthesis.getVoices().find((x) => /hi[-_]IN/i.test(x.lang)) ||
              speechSynthesis.getVoices().find((x) => /en[-_]IN/i.test(x.lang));
    if (v) u.voice = v;
    setState("speaking");
    const iv = setInterval(() => level(0.25 + Math.random() * 0.45), 90);
    const done = () => { clearInterval(iv); level(0); res(); };
    u.onend = done; u.onerror = done;
    currentStop = () => { u.onend = null; speechSynthesis.cancel(); done(); };
    speechSynthesis.speak(u);
  });
}
async function speak(text, opts = {}) {
  if (!local.speak && !opts.force) return;
  stopSpeaking();
  if (opts.browser || (local.fast && !opts.gemini) || Date.now() < ttsCooldown) return browserSpeak(text);
  try {
    const buf = opts.cacheKey ? await cachedTts(text, opts.cacheKey) : await api("/api/tts", { method: "POST", json: { text, voice: opts.voice } });
    await playWav(buf);
  } catch (e) {
    ttsCooldown = Date.now() + (/limit|quota|429/i.test(e.message) ? 60000 : 20000);
    caption("Gemini voice abhi nahi mili, browser voice use ho rahi hai");
    await browserSpeak(text);
  }
}
async function cachedTts(text, key) {
  const k = "ultron_tts_" + key + "_" + (cfg.VOICE_NAME || "");
  try {
    const hit = localStorage.getItem(k);
    if (hit) { const bin = atob(hit); const u = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i); return u.buffer; }
  } catch (_) {}
  const buf = await api("/api/tts", { method: "POST", json: { text } });
  try {
    let s = ""; const u = new Uint8Array(buf);
    for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));
    localStorage.setItem(k, btoa(s));
  } catch (_) {}
  return buf;
}

/* ------------------------------------------------------------ speech to text */
function encodeWav(samples, rate) {
  const b = new ArrayBuffer(44 + samples.length * 2), v = new DataView(b);
  const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  w(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); w(8, "WAVEfmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  w(36, "data"); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) { const s = Math.max(-1, Math.min(1, samples[i])); v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true); }
  return b;
}
async function blobToWav(blob) {
  const dec = await getCtx().decodeAudioData(await blob.arrayBuffer());
  const rate = 16000;
  const off = new OfflineAudioContext(1, Math.max(1, Math.ceil(dec.duration * rate)), rate);
  const s = off.createBufferSource(); s.buffer = dec; s.connect(off.destination); s.start();
  return encodeWav((await off.startRendering()).getChannelData(0), rate);
}
async function listenGemini() {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  const ac = getCtx();
  const an = ac.createAnalyser(); an.fftSize = 1024;
  ac.createMediaStreamSource(stream).connect(an);
  const mr = new MediaRecorder(stream), chunks = [];
  mr.ondataavailable = (e) => e.data.size && chunks.push(e.data);
  const stopped = new Promise((r) => (mr.onstop = r));
  const buf = new Uint8Array(an.fftSize);
  let heard = false, last = performance.now(); const t0 = last;
  mr.start();
  const timer = setInterval(() => {
    an.getByteTimeDomainData(buf);
    let s = 0; for (const v of buf) { const x = (v - 128) / 128; s += x * x; }
    const rms = Math.sqrt(s / buf.length), now = performance.now();
    level(Math.min(1, rms * 4));
    if (rms > 0.04) { heard = true; last = now; }
    if (userStop || (heard && now - last > 1300) || (!heard && now - t0 > 7000) || now - t0 > 15000) { clearInterval(timer); mr.stop(); }
  }, 80);
  await stopped;
  stream.getTracks().forEach((t) => t.stop());
  level(0);
  if (!heard) return "";
  caption("samajh raha hoon...");
  const wav = await blobToWav(new Blob(chunks, { type: mr.mimeType }));
  return (await api("/api/stt", { method: "POST", body: wav, headers: { "Content-Type": "audio/wav" } })).text || "";
}
function listenNative() {
  return new Promise((resolve) => {
    const r = new SR(); activeRec = r;
    r.lang = cfg.STT_LANG || "hi-IN"; r.interimResults = true; r.continuous = false;
    let fin = "", err = null;
    r.onresult = (e) => {
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const t = e.results[i][0].transcript;
        if (e.results[i].isFinal) fin += t + " "; else interim += t;
      }
      caption(fin + interim);
    };
    r.onerror = (e) => (err = e.error);
    r.onend = () => { activeRec = null; resolve({ text: fin.trim(), error: err }); };
    try { r.start(); } catch (_) { resolve({ text: "", error: "start" }); }
  });
}
async function listenOnce() {
  userStop = false;
  setState("listening");
  caption("boliye boss...");
  try {
    if (SR && !local.gemstt) {
      const res = await listenNative();
      if (res.error === "not-allowed" || res.error === "service-not-allowed") throw new Error("Mic ki permission band hai. Browser settings me allow karo.");
      if (res.error === "network" || res.error === "language-not-supported") return await listenGemini();
      return res.text;
    }
    return await listenGemini();
  } finally {
    caption("");
  }
}

/* --------------------------------------------------------------- conversation */
function handleActions(actions) {
  for (const a of actions || []) {
    if (a.type === "card") addCard(a.title, a.text);
    else if (a.type === "open_url") addLink(a.label, a.url);
    else if (a.type === "need_google") addMsg("err", "Google connect nahi hai: Settings > CONNECT GOOGLE.");
  }
}
async function ask(text) {
  text = text.trim();
  if (!text) return;
  addMsg("user", text);
  setState("thinking");
  try {
    const r = await api("/api/chat", { method: "POST", json: { text, history } });
    history.push({ role: "user", text }, { role: "model", text: r.reply });
    history = history.slice(-16);
    addMsg("bot", r.reply);
    handleActions(r.actions);
    await speak(r.reply);
  } catch (e) {
    addMsg("err", e.message);
  } finally {
    setState("idle");
  }
}
async function talk() {
  if (busy) {
    if (state === "listening") { userStop = true; if (activeRec) activeRec.stop(); }
    else if (state === "speaking") stopSpeaking();
    return;
  }
  getCtx();
  busy = true; stopWake();
  try {
    const t = await listenOnce();
    if (t) await ask(t); else { caption("kuch suna nahi, dobara dabao"); setState("idle"); }
  } catch (e) { addMsg("err", e.message); setState("idle"); }
  finally { busy = false; startWake(); }
}

/* ------------------------------------------------------------------ wake word */
function setWake(on) {
  wakeOn = on;
  $("wakeBtn").setAttribute("aria-pressed", on);
  $("wakeBtn").textContent = "WAKE: " + (on ? "ON" : "OFF");
  localStorage.setItem("ultron_wake", on ? "1" : "0");
  if (on) startWake(); else stopWake();
}
function stopWake() {
  const r = wakeRec; wakeRec = null;
  if (r) { r.onend = null; try { r.abort(); } catch (_) {} }
}
function startWake() {
  if (!wakeOn || busy || wakeRec || !SR) return;
  const r = new SR(); wakeRec = r;
  r.lang = cfg.STT_LANG || "hi-IN"; r.continuous = true; r.interimResults = true;
  r.onresult = (e) => {
    for (let i = e.resultIndex; i < e.results.length; i++) {
      if (!e.results[i].isFinal) continue;
      const t = e.results[i][0].transcript, m = WAKE.exec(t);
      if (!m) continue;
      const rest = t.slice(m.index + m[0].length).replace(/^[\s,.!?:-]+/, "");
      stopWake();
      onWake(rest);
      return;
    }
  };
  r.onerror = (e) => {
    if (e.error === "not-allowed" || e.error === "service-not-allowed") { setWake(false); addMsg("err", "Mic permission nahi mili, wake word band kar diya."); }
  };
  r.onend = () => { wakeRec = null; if (wakeOn && !busy) setTimeout(startWake, 350); };
  try { r.start(); } catch (_) { wakeRec = null; }
}
async function onWake(rest) {
  busy = true;
  try {
    let t = rest.length >= 3 ? rest : "";
    if (!t) {
      setState("thinking");
      await speak("Haan boss, boliye?", { browser: true });
      t = await listenOnce();
    }
    // conversation mode: jab tak aap bolte raho, "Hey Ultron" dobara bolne ki zarurat nahi
    for (let n = 0; t && n < 10; n++) { await ask(t); t = await listenOnce(); }
    setState("idle");
  } catch (e) { addMsg("err", e.message); setState("idle"); }
  finally { busy = false; startWake(); }
}

/* ------------------------------------------------- always-on: screen awake, auto-restart */
let wakeLock = null;
async function keepAwake() {
  try {
    if ("wakeLock" in navigator && !wakeLock && document.visibilityState === "visible") {
      wakeLock = await navigator.wakeLock.request("screen");
      wakeLock.addEventListener("release", () => { wakeLock = null; });
    }
  } catch (_) { wakeLock = null; }
}
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") { keepAwake(); startWake(); } });
setInterval(() => { if (wakeOn && !busy && !wakeRec) startWake(); }, 3000);            // mic band ho gaya to wapas chalu
setInterval(() => { if (document.visibilityState === "visible") fetch("/health").catch(() => {}); }, 240000);  // server sone na de

/* ------------------------------------------------------------------- settings */
function openSettings() { $("sheet").hidden = false; loadSettings(); }
async function loadSettings() {
  $("s_pin").value = pin;
  $("s_speak").checked = local.speak;
  $("s_gemstt").checked = local.gemstt; $("s_fast").checked = local.fast;
  try {
    const s = (await api("/api/settings")).settings;
    for (const k of EDITABLE) if ($("s_" + k)) $("s_" + k).value = s[k] || "";
    const g = await api("/api/google/status");
    $("gStatus").textContent = (g.connected ? "GOOGLE: CONNECTED. " : "GOOGLE: not connected. ") +
      "Google Console me ye Redirect URI daalo: " + location.origin + "/auth/callback";
    $("tasksText").value = (await api("/api/tasks")).text;
    $("aboutText").value = (await api("/api/about")).text;
    renderMemory((await api("/api/memory")).facts);
  } catch (_) {}
}
function renderMemory(facts) {
  const box = $("memList"); box.textContent = "";
  if (!facts.length) { box.textContent = "(abhi kuch yaad nahi)"; return; }
  facts.forEach((f, i) => {
    const d = document.createElement("div"); d.className = "mem";
    const s = document.createElement("span"); s.textContent = f.text;
    const b = document.createElement("button"); b.textContent = "✕"; b.setAttribute("aria-label", "forget");
    b.onclick = async () => { await api("/api/memory/" + i, { method: "DELETE" }); renderMemory((await api("/api/memory")).facts); };
    d.append(s, b); box.appendChild(d);
  });
}
async function saveSettings() {
  pin = $("s_pin").value.trim();
  localStorage.setItem("ultron_pin", pin);
  local.speak = $("s_speak").checked; local.gemstt = $("s_gemstt").checked; local.fast = $("s_fast").checked; saveLocal();
  const body = {};
  for (const k of EDITABLE) if ($("s_" + k)) body[k] = $("s_" + k).value;
  try {
    const r = await api("/api/settings", { method: "POST", json: body });
    cfg = Object.assign(cfg, r.settings);
    $("saveNote").textContent = "Saved ✔";
    refreshStatus();
  } catch (e) { $("saveNote").textContent = "Error: " + e.message; }
}
async function refreshStatus() {
  try {
    const s = await api("/api/startup");
    cfg.STT_LANG = s.stt_lang || cfg.STT_LANG;
    cfg.VOICE_NAME = s.voice || cfg.VOICE_NAME;
    $("dot").classList.toggle("on", s.ready);
    $("statusTitle").textContent = s.ready ? "ULTRON // ONLINE" : "ULTRON // NEEDS API KEY";
    return s;
  } catch (e) { $("dot").classList.remove("on"); $("statusTitle").textContent = "ULTRON // OFFLINE"; throw e; }
}

/* ----------------------------------------------------------------------- boot */
async function boot() {
  $("boot").classList.add("gone");
  getCtx();
  if ("speechSynthesis" in window) speechSynthesis.getVoices();
  let s;
  try { s = await refreshStatus(); }
  catch (e) { addMsg("err", e.message); return; }
  let g = s.greeting;
  if (!s.ready) g += " Par Gemini API key nahi mili. Settings me paste karo.";
  addMsg("bot", g);
  if (s.tasks.length) addCard("TASKS.MD // PENDING", s.tasks.map((t) => "• " + t).join("\n"));
  if (!s.ready) openSettings();
  else await speak(g, { browser: true });
  if (localStorage.getItem("ultron_wake") !== "0" && SR) setWake(true);   // default: hamesha ON
  keepAwake();
}

document.addEventListener("DOMContentLoaded", () => {
  const vsel = $("s_VOICE_NAME");
  VOICES.forEach((v) => { const o = document.createElement("option"); o.value = o.textContent = v; vsel.appendChild(o); });
  $("bootBtn").onclick = boot;
  $("micBtn").onclick = talk;
  $("briefBtn").onclick = () => { if (!busy) { busy = true; stopWake(); getCtx(); ask("Morning briefing do").finally(() => { busy = false; startWake(); }); } };
  $("wakeBtn").onclick = () => {
    if (!SR) { addMsg("err", "Is browser me wake word support nahi hai. Android Chrome use karo."); return; }
    getCtx(); setWake(!wakeOn);
  };
  $("typeForm").onsubmit = (e) => {
    e.preventDefault();
    const t = $("typeInput").value; $("typeInput").value = "";
    if (t.trim() && !busy) { busy = true; stopWake(); getCtx(); ask(t).finally(() => { busy = false; startWake(); }); }
  };
  $("settingsBtn").onclick = openSettings;
  $("closeSheet").onclick = () => { $("sheet").hidden = true; };
  $("saveSettings").onclick = saveSettings;
  $("voiceTest").onclick = async () => {
    await saveSettings();
    ttsCooldown = 0; await speak("Haan boss, main Ultron hoon. Awaaz kaisi lagi?", { force: true });
  };
  $("saveTasks").onclick = async () => { await api("/api/tasks", { method: "PUT", json: { text: $("tasksText").value } }); $("saveNote").textContent = "Tasks saved ✔"; };
  $("saveAbout").onclick = async () => { await api("/api/about", { method: "PUT", json: { text: $("aboutText").value } }); $("saveNote").textContent = "About me saved ✔"; };
  $("gConnect").onclick = async () => { await saveSettings(); location.href = "/auth/google" + (pin ? "?pin=" + encodeURIComponent(pin) : ""); };
  $("gDisconnect").onclick = async () => { await api("/api/google/disconnect", { method: "POST" }); loadSettings(); };
  $("shortUp").onclick = async () => {
    const f = $("shortFile").files[0];
    if (!f) { $("shortNote").textContent = "Pehle video chuno."; return; }
    $("shortNote").textContent = "Uploading " + f.name + " ...";
    try { const r = await api("/api/shorts/upload?name=" + encodeURIComponent(f.name), { method: "POST", body: f }); $("shortNote").textContent = "Saved as " + r.saved + " ✔"; }
    catch (e) { $("shortNote").textContent = "Error: " + e.message; }
  };
  if (!SR) $("wakeBtn").style.opacity = ".45";
  $("bootNote").textContent = SR ? "" : "Is browser me live mic limited hai; Android Chrome best chalta hai.";
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
});
