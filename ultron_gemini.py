"""Features 3 + 2: Gemini brain (with function calling), Gemini TTS, Gemini STT (fallback)."""
import time
import base64
import io
import re
import wave
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

import ultron_config as config
import ultron_memory as memory
import ultron_about as about
import ultron_tasks as tasks
from ultron_config import UltronError

API = "https://generativelanguage.googleapis.com/v1beta/models"
MAX_TOOL_STEPS = 5

# Google retires/limits models for new users over time, so we try a few in order.
TEXT_FALLBACKS = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.1-flash-lite", "gemini-2.5-flash"]
TTS_FALLBACKS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-3.1-flash-tts-preview",
                 "gemini-2.5-flash-preview-tts"]
_good: dict = {}  # remembers which model worked, per kind


def _is_model_problem(e: Exception) -> bool:
    m = str(e).lower()
    return any(k in m for k in ("no longer available", "not found", "is not supported", "not available to new",
                                "unsupported model", "model is not",
                                "high demand", "overloaded", "unavailable", "try again later",
                                "free limit poori", "resource has been exhausted", "quota"))


def _call(kind: str, configured: str, fallbacks: list, build, timeout: int = 60) -> dict:
    """Try the configured model first, then fallbacks, on 'model not available' type errors."""
    order = [_good.get(kind), configured] + fallbacks
    seen, last = set(), None
    for model in [m for m in order if m]:
        if model in seen:
            continue
        seen.add(model)
        try:
            data = _post(model, build(model), timeout)
            _good[kind] = model
            return data
        except UltronError as e:
            last = e
            if not _is_model_problem(e):
                raise
    raise last or UltronError("Koi Gemini model nahi chala.")


def _thinking(model: str) -> dict:
    # Only 2.5 models take thinkingBudget; newer ones have their own (already low) defaults.
    return {"thinkingConfig": {"thinkingBudget": 0}} if model.startswith("gemini-2.5") else {}

SYSTEM_PROMPT = """You are ULTRON, a smart, witty personal assistant. Call the user 'boss'. Keep answers short.

Style rules:
- Talk in Hinglish (Hindi + English mix, written in Roman letters), friendly and a little witty.
- Your answer is spoken aloud: 1-3 short sentences. No markdown, no bullet points, no emojis, no URLs read out.
- If the boss writes in Hindi script or English, still reply in simple Hinglish.
- Use your tools whenever they help (email, calendar, YouTube, WhatsApp, stocks, weather, briefing, memory).
- Never invent email, calendar or stock data. If a tool returns an error, tell the boss simply what to fix.
- Never send an email. Only create drafts, and ask before drafting if the content is unclear.
- Before creating a calendar event, make sure you know the date and time; ask if not.

Right now: {now}

Things the boss asked you to remember:
{memory}

About the boss (written by him, treat as true, use naturally, never recite it all):
{about}

Boss's tasks.md (standing to-do list for you, mention or act on these when relevant):
{tasks}
"""


def system_prompt() -> str:
    tz = ZoneInfo(config.get("TIMEZONE"))
    now = datetime.now(tz).strftime("%A, %d %B %Y, %I:%M %p (%Z)")
    return SYSTEM_PROMPT.format(now=now, memory=memory.as_prompt(), tasks=tasks.as_prompt(), about=about.as_prompt())


def _post(model: str, payload: dict, timeout: int = 60) -> dict:
    key = config.get("GEMINI_API_KEY")
    if not key:
        raise UltronError("GEMINI_API_KEY nahi mila. .env file me daalo ya Settings me paste karo.")
    r = None
    for attempt in (0, 1):   # ek baar turant retry agar server busy ho (500/503/504)
        try:
            r = requests.post(f"{API}/{model}:generateContent",
                              headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                              json=payload, timeout=timeout)
        except requests.RequestException as e:
            raise UltronError(f"Gemini tak pahunch nahi paya (internet?): {e.__class__.__name__}")
        if r.status_code in (500, 503, 504) and attempt == 0:
            time.sleep(1.2)
            continue
        break
    if r.status_code != 200:
        try:
            msg = r.json()["error"]["message"]
        except Exception:
            msg = r.text[:200]
        if r.status_code == 429:
            msg = "Gemini ki free limit poori ho gayi, thodi der baad try karo. " + msg[:120]
        elif r.status_code in (400, 403) and "API key" in msg:
            msg = "Gemini API key galat hai ya kaam nahi kar rahi."
        raise UltronError(msg)
    return r.json()


def chat(history: list[dict], user_text: str, run_tool) -> tuple[str, list]:
    """Returns (spoken reply, client actions). `run_tool(name, args, actions)` executes tools."""
    contents = []
    for m in history[-12:]:
        text = str(m.get("text", "")).strip()
        if text:
            contents.append({"role": "user" if m.get("role") == "user" else "model",
                             "parts": [{"text": text[:2000]}]})
    contents.append({"role": "user", "parts": [{"text": user_text}]})
    actions: list = []
    from ultron_tools import DECLARATIONS

    for _ in range(MAX_TOOL_STEPS):
        data = _call("text", config.get("GEMINI_MODEL"), TEXT_FALLBACKS, lambda m: {
            "systemInstruction": {"parts": [{"text": system_prompt()}]},
            "contents": contents,
            "tools": [{"functionDeclarations": DECLARATIONS}],
            "generationConfig": {"temperature": 0.8, "maxOutputTokens": 1024, **_thinking(m)},
        })
        cands = data.get("candidates") or []
        if not cands:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "unknown")
            return f"Boss, Gemini ne is request ko block kar diya ({reason}). Dusre tareeke se pucho.", actions
        parts = (cands[0].get("content") or {}).get("parts") or []
        calls = [p["functionCall"] for p in parts if "functionCall" in p]
        if not calls:
            text = "".join(p.get("text", "") for p in parts).strip()
            return text or "Boss, mujhe kuch samajh nahi aaya, dobara bolo?", actions
        contents.append({"role": "model", "parts": parts})
        responses = []
        for c in calls:
            result = run_tool(c["name"], c.get("args") or {}, actions)
            responses.append({"functionResponse": {"name": c["name"], "response": {"result": result}}})
        contents.append({"role": "user", "parts": responses})
    return "Boss, kaam thoda lamba ho gaya. Ek baar aur bolo.", actions


def generate_text(prompt: str, json_mode: bool = False) -> str:
    """Plain one-shot generation (no tools); used for Shorts ideas."""
    def build(m):
        gen = {"temperature": 0.9, "maxOutputTokens": 2048, **_thinking(m)}
        if json_mode:
            gen["responseMimeType"] = "application/json"
        return {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": gen}

    data = _call("text", config.get("GEMINI_MODEL"), TEXT_FALLBACKS, build)
    parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts).strip()


# --------------------------------------------------------------------- TTS
def pcm_to_wav(pcm: bytes, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def tts(text: str, voice: str | None = None) -> bytes:
    voice = voice or config.get("VOICE_NAME") or "Kore"
    data = _call("tts", config.get("TTS_MODEL"), TTS_FALLBACKS, lambda m: {
        "contents": [{"parts": [{"text": text[:1500]}]}],
        "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
            "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}},
    }, timeout=90)
    try:
        part = data["candidates"][0]["content"]["parts"][0]["inlineData"]
        rate = 24000
        m = re.search(r"rate=(\d+)", part.get("mimeType", ""))
        if m:
            rate = int(m.group(1))
        return pcm_to_wav(base64.b64decode(part["data"]), rate)
    except (KeyError, IndexError):
        raise UltronError("Gemini ne awaaz nahi di (TTS empty).")


# --------------------------------------------------------------------- STT
def transcribe(wav_bytes: bytes) -> str:
    data = _call("text", config.get("GEMINI_MODEL"), TEXT_FALLBACKS, lambda m: {
        "contents": [{"role": "user", "parts": [
            {"text": "Transcribe this audio exactly. It is Hinglish (Hindi + English). "
                     "Write Hindi words in Roman letters. Output only the transcript, nothing else. "
                     "If there is no speech, output nothing."},
            {"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(wav_bytes).decode()}},
        ]}],
        "generationConfig": {"temperature": 0, "maxOutputTokens": 512, **_thinking(m)},
    })
    parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts).strip()
