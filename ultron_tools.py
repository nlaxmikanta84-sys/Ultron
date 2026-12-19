"""Feature 5: tools Gemini can call (function calling) + the daily briefing."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import requests

import ultron_config as config
import ultron_gemini as gemini
import ultron_google as google
import ultron_memory as memory
from ultron_config import UltronError

_S = "STRING"
_I = "INTEGER"

DECLARATIONS = [
    {"name": "gmail_latest",
     "description": "Read the boss's latest Gmail inbox emails (sender, subject, snippet, id).",
     "parameters": {"type": "OBJECT", "properties": {
         "count": {"type": _I, "description": "How many emails, default 5, max 10"},
         "unread_only": {"type": "BOOLEAN", "description": "Only unread emails"}}}},
    {"name": "gmail_read",
     "description": "Read the full body of one email by id, so it can be summarised.",
     "parameters": {"type": "OBJECT", "properties": {"message_id": {"type": _S}}, "required": ["message_id"]}},
    {"name": "gmail_draft_reply",
     "description": "Create a Gmail DRAFT reply to an email (never sends). Write the reply text yourself.",
     "parameters": {"type": "OBJECT", "properties": {
         "message_id": {"type": _S}, "reply_text": {"type": _S, "description": "Full body of the reply"}},
         "required": ["message_id", "reply_text"]}},
    {"name": "calendar_events",
     "description": "List the boss's Google Calendar meetings. Default is today.",
     "parameters": {"type": "OBJECT", "properties": {
         "date": {"type": _S, "description": "YYYY-MM-DD, omit for today"},
         "days": {"type": _I, "description": "Number of days from that date, default 1"}}}},
    {"name": "calendar_add",
     "description": "Add a meeting/event to Google Calendar.",
     "parameters": {"type": "OBJECT", "properties": {
         "title": {"type": _S},
         "start": {"type": _S, "description": "Local start time as ISO 8601, e.g. 2026-12-18T17:00:00"},
         "duration_minutes": {"type": _I, "description": "Default 60"},
         "description": {"type": _S}}, "required": ["title", "start"]}},
    {"name": "youtube_channel_stats",
     "description": "Stats of the boss's YouTube channel Mythobharat: subscribers, views, videos, recent uploads.",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "youtube_shorts_ideas",
     "description": "Come up with viral YouTube Shorts topics + short Hinglish scripts for the boss's channel niche.",
     "parameters": {"type": "OBJECT", "properties": {
         "count": {"type": _I, "description": "How many ideas, default 3"},
         "focus": {"type": _S, "description": "Optional topic/theme the boss wants"}}}},
    {"name": "youtube_upload_short",
     "description": "Upload a video file (already uploaded by the boss in Settings > Shorts) to YouTube as a Short. "
                    "Default privacy is private; only use public if the boss says so.",
     "parameters": {"type": "OBJECT", "properties": {
         "file_name": {"type": _S}, "title": {"type": _S}, "description": {"type": _S},
         "tags": {"type": "ARRAY", "items": {"type": _S}},
         "privacy": {"type": _S, "description": "private | unlisted | public"}},
         "required": ["file_name", "title"]}},
    {"name": "whatsapp_open",
     "description": "Prepare a WhatsApp chat with a prefilled message. The boss taps a button to open it.",
     "parameters": {"type": "OBJECT", "properties": {
         "phone": {"type": _S, "description": "Number with country code, digits only. Omit to let boss pick contact."},
         "message": {"type": _S}}, "required": ["message"]}},
    {"name": "spotify_play",
     "description": "Open Spotify with a song, artist, album or playlist search so the boss can play it. "
                    "Use for 'gaana bajao', 'play ... on Spotify'. The boss taps the button to open the Spotify app.",
     "parameters": {"type": "OBJECT", "properties": {
         "query": {"type": _S, "description": "Song / artist / album / playlist / mood, e.g. 'Arijit Singh' or 'lofi study'"}},
         "required": ["query"]}},
    {"name": "stock_quote",
     "description": "Latest price and today's change for a ticker. Yahoo symbols: AAPL, RELIANCE.NS, TCS.NS, ^NSEI.",
     "parameters": {"type": "OBJECT", "properties": {"ticker": {"type": _S}}, "required": ["ticker"]}},
    {"name": "weather",
     "description": "Current weather and today's forecast for a city (default: boss's city).",
     "parameters": {"type": "OBJECT", "properties": {"city": {"type": _S}}}},
    {"name": "morning_briefing",
     "description": "Collect weather, today's meetings, latest emails and watchlist stocks in one go, "
                    "then give ONE short spoken summary (max 6 sentences).",
     "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "remember_fact",
     "description": "Save a fact about the boss (name, likes, upcoming meetings, anything) to long-term memory.",
     "parameters": {"type": "OBJECT", "properties": {"fact": {"type": _S}}, "required": ["fact"]}},
    {"name": "forget_fact",
     "description": "Delete remembered facts that contain the given words.",
     "parameters": {"type": "OBJECT", "properties": {"text": {"type": _S}}, "required": ["text"]}},
]


# ------------------------------------------------------------------ stocks
_UA = {"User-Agent": "Mozilla/5.0 (compatible; Ultron/1.0)"}


def stock_quote(ticker: str) -> dict:
    sym = ticker.strip().upper().replace(" ", "")
    tries = [sym] + ([sym + ".NS"] if "." not in sym and not sym.startswith("^") else [])
    for s in tries:
        try:
            r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(s)}",
                             params={"range": "5d", "interval": "1d"}, headers=_UA, timeout=15)
            res = (r.json().get("chart", {}).get("result") or [None])[0]
        except (requests.RequestException, ValueError):
            res = None
        if not res:
            continue
        meta = res["meta"]
        closes = [c for c in (res["indicators"]["quote"][0].get("close") or []) if c is not None]
        price = meta.get("regularMarketPrice") or (closes[-1] if closes else None)
        prev = closes[-2] if len(closes) >= 2 else meta.get("chartPreviousClose")
        if price is None or not prev:
            continue
        ch = price - prev
        return {"symbol": s, "name": meta.get("longName") or meta.get("shortName") or s,
                "price": round(price, 2), "currency": meta.get("currency"),
                "change": round(ch, 2), "change_percent": round(ch / prev * 100, 2)}
    raise UltronError(f"'{ticker}' ka price nahi mila. Symbol check karo (jaise RELIANCE.NS).")


# ----------------------------------------------------------------- weather
_WMO = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "fog", 48: "fog",
        51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain",
        65: "heavy rain", 71: "light snow", 73: "snow", 75: "heavy snow", 80: "rain showers",
        81: "rain showers", 82: "violent showers", 95: "thunderstorm", 96: "thunderstorm with hail",
        99: "thunderstorm with hail"}


def weather(city: str | None = None) -> dict:
    city = city or config.get("DEFAULT_CITY")
    try:
        g = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                         params={"name": city, "count": 1}, timeout=15).json().get("results")
        if not g:
            raise UltronError(f"City '{city}' nahi mili.")
        g = g[0]
        w = requests.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto", "forecast_days": 1,
            "current": "temperature_2m,apparent_temperature,weather_code,relative_humidity_2m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max"}, timeout=15).json()
    except requests.RequestException:
        raise UltronError("Weather service abhi nahi mil rahi.")
    cur, day = w["current"], w["daily"]
    return {"city": g["name"], "now_c": cur["temperature_2m"], "feels_like_c": cur["apparent_temperature"],
            "condition": _WMO.get(cur["weather_code"], "unknown"), "humidity": cur["relative_humidity_2m"],
            "high_c": day["temperature_2m_max"][0], "low_c": day["temperature_2m_min"][0],
            "rain_chance_percent": day["precipitation_probability_max"][0]}


# ---------------------------------------------------------------- whatsapp
def whatsapp_link(message: str, phone: str | None = None) -> str:
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 10:  # bare Indian-style number -> add country code
        digits = config.get("COUNTRY_CODE") + digits
    base = f"https://wa.me/{digits}" if digits else "https://wa.me/"
    return f"{base}?text={quote(message)}"


# -------------------------------------------------------------- shorts ideas
def shorts_ideas(count: int = 3, focus: str = "") -> dict:
    count = max(1, min(int(count or 3), 5))
    try:
        ch = google.channel_stats()
        ctx = (f"Channel: {ch['channel']} ({ch['handle']}). About: {ch['description']}\n"
               f"Recent videos: {json.dumps(ch['recent'], ensure_ascii=False)}")
    except UltronError:
        ctx = f"Channel: Mythobharat ({config.get('YT_HANDLE')}), Indian mythology / Bharat stories niche (guess from name)."
    prompt = (f"{ctx}\n\nGive {count} fresh viral YouTube Shorts ideas in the SAME niche as this channel. "
              f"{('Theme: ' + focus + '. ') if focus else ''}"
              "Each must have: title (max 70 chars, curiosity hook), hook (first 3 seconds line), "
              "script (about 80-100 words, Hinglish in Roman letters, 30-40 seconds), hashtags (5). "
              "Only use facts you are confident are accurate; no made-up shlokas or sources. "
              'Return JSON: {"ideas":[{"title":"","hook":"","script":"","hashtags":[]}]}')
    raw = gemini.generate_text(prompt, json_mode=True)
    try:
        ideas = json.loads(raw)["ideas"]
    except (ValueError, KeyError, TypeError):
        raise UltronError("Shorts ideas ka format bigad gaya, ek baar aur try karo.")
    return {"ideas": ideas}


# ----------------------------------------------------------------- briefing
def morning_briefing() -> dict:
    def safe(fn, *a):
        try:
            return fn(*a)
        except UltronError as e:
            return {"error": str(e)}
        except Exception as e:  # never let one section kill the briefing
            return {"error": e.__class__.__name__}

    watch = [s.strip() for s in config.get("STOCK_WATCHLIST").split(",") if s.strip()][:5]
    with ThreadPoolExecutor(max_workers=8) as ex:
        f_w = ex.submit(safe, weather)
        f_c = ex.submit(safe, google.events_on)
        f_m = ex.submit(safe, google.latest_emails, 5, True)
        f_s = [ex.submit(safe, stock_quote, s) for s in watch]
        out = {"weather": f_w.result(), "meetings_today": f_c.result(),
               "unread_emails": f_m.result(), "stocks": [f.result() for f in f_s]}
    return out


# ----------------------------------------------------------------- dispatch
def run(name: str, args: dict, actions: list):
    """Execute a tool call from Gemini. Always returns JSON-able data; errors become {"error": ...}."""
    try:
        if name == "gmail_latest":
            return {"emails": google.latest_emails(args.get("count", 5), bool(args.get("unread_only")))}
        if name == "gmail_read":
            return google.read_email(args["message_id"])
        if name == "gmail_draft_reply":
            return google.draft_reply(args["message_id"], args["reply_text"])
        if name == "calendar_events":
            return {"events": google.events_on(args.get("date"), args.get("days", 1))}
        if name == "calendar_add":
            return google.add_event(args["title"], args["start"], args.get("duration_minutes", 60),
                                    args.get("description", ""))
        if name == "youtube_channel_stats":
            return google.channel_stats()
        if name == "youtube_shorts_ideas":
            res = shorts_ideas(args.get("count", 3), args.get("focus", ""))
            text = "\n\n".join(f"{i + 1}. {d.get('title')}\nHOOK: {d.get('hook')}\n{d.get('script')}\n"
                               f"{' '.join(d.get('hashtags', []))}" for i, d in enumerate(res["ideas"]))
            actions.append({"type": "card", "title": "SHORTS IDEAS", "text": text})
            return {"ideas_shown_on_screen": True, "titles": [d.get("title") for d in res["ideas"]]}
        if name == "youtube_upload_short":
            return google.upload_short(args["file_name"], args["title"], args.get("description", ""),
                                       args.get("tags"), args.get("privacy", "private"))
        if name == "whatsapp_open":
            url = whatsapp_link(args["message"], args.get("phone"))
            actions.append({"type": "open_url", "label": "WhatsApp kholo", "url": url})
            return {"prepared": True, "note": "Boss ko screen par button dikh raha hai, wo tap karega."}
        if name == "spotify_play":
            q = str(args.get("query", "")).strip()[:150]
            if not q:
                return {"error": "Kya bajana hai? Gaane ya artist ka naam batao."}
            actions.append({"type": "open_url", "label": "Spotify kholo", "url": "https://open.spotify.com/search/" + quote(q)})
            return {"prepared": True, "query": q, "note": "Boss ko Spotify kholne ka button dikh raha hai, wahan gaana tap karke bajayega."}
        if name == "stock_quote":
            return stock_quote(args["ticker"])
        if name == "weather":
            return weather(args.get("city"))
        if name == "morning_briefing":
            return morning_briefing()
        if name == "remember_fact":
            return memory.add_fact(args["fact"])
        if name == "forget_fact":
            return memory.forget(args["text"])
        return {"error": f"unknown tool {name}"}
    except google.NotConnected as e:
        actions.append({"type": "need_google"})
        return {"error": str(e)}
    except UltronError as e:
        return {"error": str(e)}
    except KeyError as e:
        return {"error": f"missing argument {e}"}
    except Exception as e:  # keep the conversation alive whatever happens
        return {"error": f"tool failed: {e.__class__.__name__}"}
