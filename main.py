"""ULTRON - run with:  python main.py"""
import hmac
import html
import os
import sys

try:
    from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
    from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
    from fastapi.staticfiles import StaticFiles
    from pydantic import BaseModel
    from starlette.concurrency import run_in_threadpool
except ImportError:  # friendly message instead of a scary traceback
    print("Packages install nahi hain. Pehle chalao:  pip install -r requirements.txt")
    sys.exit(1)

import ultron_config as config
import ultron_gemini as gemini
import ultron_google as google
import ultron_memory as memory
import ultron_about as about
import ultron_tasks as tasks
import ultron_tools as tools
from ultron_config import UltronError

STATIC = config.BASE / "static"
PIN = os.getenv("ULTRON_PIN", "").strip()

app = FastAPI(title="ULTRON", docs_url=None, redoc_url=None)


def check_pin(x_ultron_pin: str | None = Header(default=None)):
    if PIN and not hmac.compare_digest(x_ultron_pin or "", PIN):
        raise HTTPException(status_code=401, detail="PIN galat hai")


api = APIRouter(prefix="/api", dependencies=[Depends(check_pin)])


@app.exception_handler(UltronError)
async def ultron_error(_: Request, exc: UltronError):
    return JSONResponse({"error": str(exc)}, status_code=502)


@app.get("/health")
def health():
    return {"status": "ULTRON // ONLINE"}


@app.get("/api/pin-required")
def pin_required():
    return {"required": bool(PIN)}


# ------------------------------------------------------------ 1. tasks
@api.get("/startup")
def startup():
    pend = tasks.pending()
    greeting = "Ultron online hai, boss."
    greeting += (f" tasks.md me {len(pend)} pending kaam hain." if pend else " tasks.md me koi pending kaam nahi hai.")
    return {"greeting": greeting, "tasks": pend, "memory_count": len(memory.list_facts()),
            "ready": bool(config.get("GEMINI_API_KEY")), "google": google.connected(),
            "stt_lang": config.get("STT_LANG"), "voice": config.get("VOICE_NAME")}


@api.get("/tasks")
def get_tasks():
    return {"text": tasks.read_raw()}


class TextIn(BaseModel):
    text: str


@api.put("/tasks")
def put_tasks(body: TextIn):
    tasks.write_raw(body.text[:20000])
    return {"ok": True, "pending": tasks.pending()}


@api.get("/about")
def get_about():
    return {"text": about.read_raw()}


@api.put("/about")
def put_about(body: TextIn):
    about.write_raw(body.text)
    return {"ok": True}


# ----------------------------------------------------------- 2/3. voice + brain
class ChatIn(BaseModel):
    text: str
    history: list[dict] = []


@api.post("/chat")
def chat(body: ChatIn):
    text = body.text.strip()[:1500]
    if not text:
        raise UltronError("Kuch suna nahi, dobara bolo.")
    fact = memory.match_remember(text)
    if fact:
        res = memory.add_fact(fact)
        return {"reply": f"Done boss, yaad rakh liya: {res['text']}.", "actions": []}
    reply, actions = gemini.chat(body.history, text, tools.run)
    return {"reply": reply, "actions": actions}


class TtsIn(BaseModel):
    text: str
    voice: str | None = None


@api.post("/tts")
def tts(body: TtsIn):
    voice = body.voice if body.voice and body.voice.isalpha() else None
    wav = gemini.tts(body.text.strip()[:1500], voice)
    return Response(wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@api.post("/stt")
async def stt(request: Request):
    audio = await request.body()
    if not audio or len(audio) > 5_000_000:
        raise UltronError("Audio khaali ya bahut bada hai.")
    return {"text": await run_in_threadpool(gemini.transcribe, audio)}


# ------------------------------------------------------------- 6. memory
@api.get("/memory")
def get_memory():
    return {"facts": memory.list_facts()}


@api.delete("/memory/{index}")
def del_memory(index: int):
    return {"ok": memory.delete_index(index)}


# ------------------------------------------------------------- settings
@api.get("/settings")
def get_settings():
    return {"settings": config.public_view()}


@api.post("/settings")
def set_settings(body: dict):
    config.save_overrides(body)
    return {"ok": True, "settings": config.public_view()}


# ----------------------------------------------------------- google / shorts
@api.get("/google/status")
def google_status():
    return {"connected": google.connected(),
            "has_client": bool(config.get("GOOGLE_CLIENT_ID") and config.get("GOOGLE_CLIENT_SECRET"))}


@api.post("/google/disconnect")
def google_disconnect():
    google.disconnect()
    return {"ok": True}


@api.post("/shorts/upload")
async def shorts_upload(request: Request, name: str):
    data = await request.body()
    if not data or len(data) > 100_000_000:
        raise UltronError("Video khaali ya 100MB se bada hai.")
    google.SHORTS_DIR.mkdir(parents=True, exist_ok=True)
    safe = os.path.basename(name).replace(" ", "_") or "short.mp4"
    (google.SHORTS_DIR / safe).write_bytes(data)
    return {"saved": safe}


def _redirect_uri(request: Request) -> str:
    base = os.getenv("PUBLIC_URL", "").rstrip("/") or str(request.base_url).rstrip("/")
    return base + "/auth/callback"


@app.get("/auth/google")
def auth_google(request: Request, pin: str = ""):
    # Browser navigation can't send headers, so the PIN comes in the query string here.
    if PIN and not hmac.compare_digest(pin, PIN):
        raise HTTPException(status_code=401, detail="PIN galat hai")
    return RedirectResponse(google.auth_url(_redirect_uri(request)))


@app.get("/auth/callback", response_class=HTMLResponse)
def auth_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error or not code:
        return HTMLResponse(f"<h3>Google login cancel/fail: {error or 'no code'}</h3><a href='/'>Wapas</a>", 400)
    google.finish_auth(code, state, _redirect_uri(request))
    # Free hosting wipes files on sleep/restart. Show the refresh token ONCE so the boss can save it
    # in Render as GOOGLE_REFRESH_TOKEN and stay logged in. It is only reachable right after a valid login.
    rt = html.escape(google.refresh_token() or "")
    return HTMLResponse(
        "<body style='background:#050a18;color:#7df;font-family:monospace;padding:1.5rem;word-break:break-all'>"
        "<h2>ULTRON // GOOGLE CONNECTED</h2>"
        "<p>Login ho gaya. <b>Zaroori:</b> Render free par server sone ke baad login mit jata hai. "
        "Neeche wala token copy karo, Render &rarr; Ultron &rarr; Environment me "
        "<b>KEY</b> = <code>GOOGLE_REFRESH_TOKEN</code>, <b>VALUE</b> = ye token daalo, aur Save karo.</p>"
        f"<textarea readonly rows='5' style='width:100%;background:#0a1630;color:#fff;border:1px solid #27e4ff;padding:8px' "
        f"onclick='this.select()'>{rt}</textarea>"
        "<p style='color:#f99'>Ye token kisi ko mat bhejna, chat me bhi nahi.</p>"
        "<a style='color:#fff' href='/'>Open ULTRON</a></body>")


app.include_router(api)


class NoCacheStatic(StaticFiles):
    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if path in ("sw.js", "manifest.json", "index.html", "", "."):
            resp.headers["Cache-Control"] = "no-cache"
        return resp


app.mount("/", NoCacheStatic(directory=str(STATIC), html=True), name="static")

if __name__ == "__main__":
    import uvicorn

    tasks.ensure_file()
    pend = tasks.pending()
    print(f"\n  ULTRON // ONLINE   tasks.md: {len(pend)} pending, memory: {len(memory.list_facts())} facts")
    for t in pend:
        print(f"   - {t}")
    if not config.get("GEMINI_API_KEY"):
        print("\n  ! GEMINI_API_KEY nahi mila. .env me daalo ya app ki Settings me paste karo.")
    port = int(os.getenv("PORT", "8000"))
    print(f"\n  Browser me kholo: http://localhost:{port}\n")
    uvicorn.run(app, host="0.0.0.0", port=port, proxy_headers=True, forwarded_allow_ips="*",
                log_level="warning")
