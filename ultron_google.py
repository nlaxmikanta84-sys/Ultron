"""Google OAuth + Gmail + Calendar + YouTube, using plain REST (no heavy Google libraries)."""
import base64
import json
import os
import re
import secrets
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from html import unescape
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import requests

import ultron_config as config
from ultron_config import UltronError

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",   # drafts only - Ultron never sends mail
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.upload",
]
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
TOKEN_FILE = config.DATA / "google_token.json"

_states: dict[str, float] = {}


class NotConnected(UltronError):
    pass


def _tz() -> ZoneInfo:
    try:
        return ZoneInfo(config.get("TIMEZONE"))
    except Exception:
        return ZoneInfo("Asia/Kolkata")


# ------------------------------------------------------------------ OAuth
def _client() -> tuple[str, str]:
    cid, sec = config.get("GOOGLE_CLIENT_ID"), config.get("GOOGLE_CLIENT_SECRET")
    if not cid or not sec:
        raise NotConnected("Google Client ID/Secret set nahi hai. Settings me daalo, phir 'Connect Google' dabao.")
    return cid, sec


def _read_token() -> dict:
    try:
        return json.loads(TOKEN_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        env_refresh = os.getenv("GOOGLE_REFRESH_TOKEN")
        return {"refresh_token": env_refresh} if env_refresh else {}


def connected() -> bool:
    return bool(_read_token().get("refresh_token"))


def refresh_token() -> str:
    return _read_token().get("refresh_token", "")


def disconnect() -> None:
    try:
        TOKEN_FILE.unlink()
    except OSError:
        pass


def auth_url(redirect_uri: str) -> str:
    cid, _ = _client()
    state = secrets.token_urlsafe(16)
    now = time.time()
    for s in [s for s, t in _states.items() if now - t > 600]:
        _states.pop(s, None)
    _states[state] = now
    return AUTH_URL + "?" + urlencode({
        "client_id": cid, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent", "state": state,
    })


def finish_auth(code: str, state: str, redirect_uri: str) -> None:
    if _states.pop(state, None) is None:
        raise UltronError("Login session expire ho gaya. Dobara 'Connect Google' dabao.")
    cid, sec = _client()
    r = requests.post(TOKEN_URL, data={
        "code": code, "client_id": cid, "client_secret": sec,
        "redirect_uri": redirect_uri, "grant_type": "authorization_code",
    }, timeout=20)
    data = r.json()
    if r.status_code != 200 or "access_token" not in data:
        raise UltronError(f"Google login fail: {data.get('error_description') or data.get('error') or r.text[:120]}")
    old = _read_token()
    tok = {
        "refresh_token": data.get("refresh_token") or old.get("refresh_token"),
        "access_token": data["access_token"],
        "expires_at": time.time() + int(data.get("expires_in", 3600)) - 60,
    }
    TOKEN_FILE.write_text(json.dumps(tok), "utf-8")
    try:
        TOKEN_FILE.chmod(0o600)
    except OSError:
        pass


def _access_token(force_refresh: bool = False) -> str:
    tok = _read_token()
    if not tok.get("refresh_token"):
        raise NotConnected("Google connect nahi hai. Settings me 'Connect Google' dabao.")
    if not force_refresh and tok.get("access_token") and tok.get("expires_at", 0) > time.time():
        return tok["access_token"]
    cid, sec = _client()
    r = requests.post(TOKEN_URL, data={
        "client_id": cid, "client_secret": sec,
        "refresh_token": tok["refresh_token"], "grant_type": "refresh_token",
    }, timeout=20)
    data = r.json()
    if r.status_code != 200 or "access_token" not in data:
        raise NotConnected("Google login expire ho gaya. Settings me dobara 'Connect Google' dabao.")
    tok["access_token"] = data["access_token"]
    tok["expires_at"] = time.time() + int(data.get("expires_in", 3600)) - 60
    TOKEN_FILE.write_text(json.dumps(tok), "utf-8")
    return tok["access_token"]


def api(method: str, url: str, **kw) -> dict:
    for attempt in (0, 1):
        headers = {"Authorization": f"Bearer {_access_token(force_refresh=bool(attempt))}"}
        headers.update(kw.pop("headers", {}))
        r = requests.request(method, url, headers=headers, timeout=30, **kw)
        if r.status_code == 401 and attempt == 0:
            continue
        break
    if r.status_code >= 400:
        try:
            msg = r.json()["error"]["message"]
        except Exception:
            msg = r.text[:150]
        if r.status_code == 403 and "has not been used" in msg:
            msg += " (Google Cloud me ye API enable karo)"
        raise UltronError(f"Google API error {r.status_code}: {msg}")
    return r.json() if r.content else {}


# ------------------------------------------------------------------ Gmail
GM = "https://gmail.googleapis.com/gmail/v1/users/me"


def _hdr(msg: dict, name: str) -> str:
    for h in msg.get("payload", {}).get("headers", []):
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def latest_emails(count: int = 5, unread_only: bool = False) -> list[dict]:
    count = max(1, min(int(count or 5), 10))
    q = "in:inbox is:unread" if unread_only else "in:inbox"
    ids = api("GET", f"{GM}/messages", params={"maxResults": count, "q": q}).get("messages", [])
    out = []
    for m in ids:
        full = api("GET", f"{GM}/messages/{m['id']}", params={
            "format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]})
        out.append({
            "id": m["id"], "from": _hdr(full, "From"), "subject": _hdr(full, "Subject"),
            "date": _hdr(full, "Date"), "snippet": unescape(full.get("snippet", "")),
            "unread": "UNREAD" in full.get("labelIds", []),
        })
    return out


def _body_text(payload: dict) -> str:
    def decode(d):
        return base64.urlsafe_b64decode(d + "=" * (-len(d) % 4)).decode("utf-8", "replace")

    plain, html = [], []

    def walk(p):
        mime, data = p.get("mimeType", ""), p.get("body", {}).get("data")
        if data and mime == "text/plain":
            plain.append(decode(data))
        elif data and mime == "text/html":
            html.append(decode(data))
        for sub in p.get("parts", []) or []:
            walk(sub)

    walk(payload)
    if plain:
        return "\n".join(plain)
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", "\n".join(html))
    return unescape(re.sub(r"<[^>]+>", " ", text))


def read_email(message_id: str) -> dict:
    full = api("GET", f"{GM}/messages/{message_id}", params={"format": "full"})
    body = re.sub(r"\s+", " ", _body_text(full.get("payload", {}))).strip()
    return {"id": message_id, "from": _hdr(full, "From"), "subject": _hdr(full, "Subject"),
            "date": _hdr(full, "Date"), "body": body[:3000]}


def draft_reply(message_id: str, reply_text: str) -> dict:
    orig = api("GET", f"{GM}/messages/{message_id}", params={
        "format": "metadata",
        "metadataHeaders": ["From", "Reply-To", "Subject", "Message-ID", "References"]})
    msg = EmailMessage()
    msg["To"] = _hdr(orig, "Reply-To") or _hdr(orig, "From")
    subj = _hdr(orig, "Subject")
    msg["Subject"] = subj if subj.lower().startswith("re:") else f"Re: {subj}"
    mid = _hdr(orig, "Message-ID")
    if mid:
        msg["In-Reply-To"] = mid
        msg["References"] = (_hdr(orig, "References") + " " + mid).strip()
    msg.set_content(reply_text)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    d = api("POST", f"{GM}/drafts", json={"message": {"raw": raw, "threadId": orig.get("threadId")}})
    return {"drafted": True, "draft_id": d.get("id"), "to": msg["To"], "subject": msg["Subject"],
            "note": "Draft Gmail ke Drafts folder me hai. Bheja nahi gaya."}


# --------------------------------------------------------------- Calendar
CAL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


def events_on(date: str | None = None, days: int = 1) -> list[dict]:
    tz = _tz()
    day = datetime.fromisoformat(date).replace(tzinfo=tz) if date else datetime.now(tz)
    start = day.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=max(1, min(int(days or 1), 14)))
    items = api("GET", CAL, params={
        "timeMin": start.isoformat(), "timeMax": end.isoformat(),
        "singleEvents": "true", "orderBy": "startTime", "maxResults": 25}).get("items", [])
    out = []
    for e in items:
        s = e.get("start", {})
        out.append({"title": e.get("summary", "(no title)"),
                    "start": s.get("dateTime") or s.get("date"),
                    "end": (e.get("end", {}) or {}).get("dateTime") or (e.get("end", {}) or {}).get("date"),
                    "all_day": "date" in s, "location": e.get("location", "")})
    return out


def add_event(title: str, start_iso: str, duration_minutes: int = 60, description: str = "") -> dict:
    tz = _tz()
    try:
        start = datetime.fromisoformat(start_iso)
    except ValueError:
        raise UltronError("Meeting ka time samajh nahi aaya. Date aur time dobara batao.")
    if start.tzinfo is None:
        start = start.replace(tzinfo=tz)
    end = start + timedelta(minutes=int(duration_minutes or 60))
    ev = api("POST", CAL, json={
        "summary": title, "description": description,
        "start": {"dateTime": start.isoformat(), "timeZone": str(tz)},
        "end": {"dateTime": end.isoformat(), "timeZone": str(tz)}})
    return {"created": True, "title": title, "start": start.isoformat(), "link": ev.get("htmlLink")}


# ---------------------------------------------------------------- YouTube
YT = "https://www.googleapis.com/youtube/v3"


def _yt_get(path: str, params: dict) -> dict:
    if connected():
        return api("GET", f"{YT}/{path}", params=params)
    key = config.get("YOUTUBE_API_KEY")
    if not key:
        raise NotConnected("YouTube ke liye Google connect karo (ya Settings me YouTube API key daalo).")
    r = requests.get(f"{YT}/{path}", params={**params, "key": key}, timeout=20)
    if r.status_code != 200:
        raise UltronError(f"YouTube API error {r.status_code}: {r.text[:150]}")
    return r.json()


def channel_stats(handle: str | None = None) -> dict:
    handle = (handle or config.get("YT_HANDLE")).lstrip("@")
    ch = _yt_get("channels", {"part": "snippet,statistics,contentDetails", "forHandle": f"@{handle}"}).get("items")
    if not ch:
        raise UltronError(f"YouTube channel @{handle} nahi mila.")
    ch = ch[0]
    st, sn = ch["statistics"], ch["snippet"]
    info = {
        "channel": sn["title"], "handle": f"@{handle}", "description": sn.get("description", "")[:400],
        "subscribers": None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0)),
        "total_views": int(st.get("viewCount", 0)), "videos": int(st.get("videoCount", 0)),
        "recent": [],
    }
    try:
        pl = ch["contentDetails"]["relatedPlaylists"]["uploads"]
        vids = _yt_get("playlistItems", {"part": "snippet", "playlistId": pl, "maxResults": 5}).get("items", [])
        ids = ",".join(v["snippet"]["resourceId"]["videoId"] for v in vids)
        if ids:
            stats = {v["id"]: v for v in _yt_get("videos", {"part": "statistics", "id": ids}).get("items", [])}
            for v in vids:
                vid = v["snippet"]["resourceId"]["videoId"]
                info["recent"].append({"title": v["snippet"]["title"],
                                       "views": int(stats.get(vid, {}).get("statistics", {}).get("viewCount", 0))})
    except UltronError:
        pass
    return info


SHORTS_DIR = config.DATA / "shorts"


def upload_short(file_name: str, title: str, description: str = "", tags: list | None = None,
                 privacy: str = "private") -> dict:
    path = (SHORTS_DIR / os.path.basename(file_name))
    if not path.is_file():
        have = [p.name for p in SHORTS_DIR.glob("*") if p.is_file()] if SHORTS_DIR.exists() else []
        raise UltronError(f"Video '{file_name}' nahi mila. Settings me upload karo. Abhi files: {have or 'koi nahi'}")
    if privacy not in ("private", "unlisted", "public"):
        privacy = "private"
    title = title[:90]
    if "#shorts" not in (title + description).lower():
        description = (description + "\n\n#Shorts").strip()
    meta = {"snippet": {"title": title, "description": description, "tags": (tags or [])[:15],
                        "categoryId": "22"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    token = _access_token()
    init = requests.post(
        "https://www.googleapis.com/upload/youtube/v3/videos",
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers={"Authorization": f"Bearer {token}", "X-Upload-Content-Type": "video/*",
                 "X-Upload-Content-Length": str(path.stat().st_size)},
        json=meta, timeout=30)
    if init.status_code != 200:
        raise UltronError(f"YouTube upload start fail {init.status_code}: {init.text[:150]}")
    with open(path, "rb") as f:
        up = requests.put(init.headers["Location"], data=f, timeout=600,
                          headers={"Content-Type": "video/*"})
    if up.status_code not in (200, 201):
        raise UltronError(f"YouTube upload fail {up.status_code}: {up.text[:150]}")
    vid = up.json().get("id")
    return {"uploaded": True, "video_id": vid, "url": f"https://youtube.com/shorts/{vid}", "privacy": privacy}
