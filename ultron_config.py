"""Settings: .env / environment variables, overridable from the in-app settings panel.

Nothing secret is hardcoded. Order of priority:
settings.json (saved from the app)  >  environment / .env  >  default
"""
import json
import os
import pathlib

from dotenv import load_dotenv

BASE = pathlib.Path(__file__).resolve().parent
load_dotenv(BASE / ".env")

# Where tasks.md, memory.json, settings.json and the Google token live.
# On a host with a persistent disk, point DATA_DIR at it.
DATA = pathlib.Path(os.getenv("DATA_DIR") or BASE)
DATA.mkdir(parents=True, exist_ok=True)

SETTINGS_FILE = DATA / "settings.json"

DEFAULTS = {
    "GEMINI_API_KEY": "",
    "GEMINI_MODEL": "gemini-2.5-flash",
    "TTS_MODEL": "gemini-2.5-flash-preview-tts",
    "VOICE_NAME": "Kore",
    "GOOGLE_CLIENT_ID": "",
    "GOOGLE_CLIENT_SECRET": "",
    "YOUTUBE_API_KEY": "",
    "YT_HANDLE": "mythobharat_lk",
    "DEFAULT_CITY": "Nashik",
    "STOCK_WATCHLIST": "RELIANCE.NS,TCS.NS,AAPL",
    "TIMEZONE": "Asia/Kolkata",
    "COUNTRY_CODE": "91",
    "STT_LANG": "hi-IN",
}

# Keys the settings panel may change (the PIN is deliberately env-only).
EDITABLE = [
    "GEMINI_API_KEY", "VOICE_NAME", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET",
    "YOUTUBE_API_KEY", "YT_HANDLE", "DEFAULT_CITY", "STOCK_WATCHLIST",
    "TIMEZONE", "STT_LANG",
]
SECRET = {"GEMINI_API_KEY", "GOOGLE_CLIENT_SECRET", "YOUTUBE_API_KEY"}


def _load_overrides() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def get(name: str, default=None):
    over = _load_overrides().get(name)
    if over not in (None, ""):
        return over
    env = os.getenv(name)
    if env not in (None, ""):
        return env
    if default is not None:
        return default
    return DEFAULTS.get(name, "")


def save_overrides(values: dict) -> None:
    current = _load_overrides()
    for k, v in values.items():
        if k not in EDITABLE or v is None:
            continue
        v = str(v).strip()
        if k in SECRET and v.startswith("•"):  # masked value sent back unchanged
            continue
        if v == "":
            current.pop(k, None)
        else:
            current[k] = v
    SETTINGS_FILE.write_text(json.dumps(current, indent=2), "utf-8")


def public_view() -> dict:
    """Settings for the UI; secrets are masked, never sent in full."""
    out = {}
    for k in EDITABLE:
        v = str(get(k))
        if k in SECRET and v:
            v = "••••••••" + v[-4:]
        out[k] = v
    return out


class UltronError(Exception):
    """An error whose message is safe/useful to show to the user."""
