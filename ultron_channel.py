"""Mythobharat channel manager. Runs on GitHub Actions every ~30 minutes (see .github/workflows/channel.yml).

1. New subscribers: compares the subscriber count with the last run and sends a phone notification (ntfy.sh).
2. Comments: replies to new comments in the commenter's language (Gemini). Skips spam, links, abuse.
   Replies are only POSTED when COMMENT_AUTO_REPLY=true. Otherwise it is a dry run: it only lists what it would say.

State (last subscriber count, comments already answered) lives in state.json, committed back by the workflow.
Env: GEMINI_API_KEY, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN, NTFY_TOPIC (optional),
     COMMENT_AUTO_REPLY, REPLY_MIN_AGE_SECONDS (2400 = 40 min), REPLY_MAX_AGE_HOURS (72), MAX_REPLIES_PER_RUN (8)
"""
import json
import os
import pathlib
import random
import sys
import time
from datetime import datetime, timezone

import requests

from ultron_factory import FactoryError, TEXT_MODELS, gem_try, log, parts_text, thinking, yt_token

YT = "https://www.googleapis.com/youtube/v3"
STATE = pathlib.Path(os.getenv("STATE_FILE", "state.json"))
OUT = pathlib.Path(os.getenv("OUT_DIR", "out"))
MIN_AGE_S = int(os.getenv("REPLY_MIN_AGE_SECONDS", "2400"))   # 40 minute baad reply
MAX_AGE_H = int(os.getenv("REPLY_MAX_AGE_HOURS", "72"))
MAX_REPLIES = int(os.getenv("MAX_REPLIES_PER_RUN", "8"))


# ------------------------------------------------------------------------- helpers
def load_state() -> dict:
    try:
        return json.loads(STATE.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(st: dict) -> None:
    st["replied"] = st.get("replied", [])[-800:]
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), "utf-8")


def notify(title: str, message: str) -> None:
    topic = os.getenv("NTFY_TOPIC", "").strip()
    if not topic:
        log("(ntfy topic nahi hai, notification skip):", title)
        return
    try:
        requests.post("https://ntfy.sh/", timeout=20, json={
            "topic": topic, "title": title, "message": message, "priority": 4, "tags": ["tada"]})
    except requests.RequestException as e:
        log("notification nahi gayi:", e.__class__.__name__)


def yt(token: str, method: str, path: str, **kw) -> dict:
    r = requests.request(method, f"{YT}/{path}", headers={"Authorization": f"Bearer {token}"}, timeout=30, **kw)
    if r.status_code not in (200, 201):
        hint = ""
        if r.status_code == 403 and "insufficient" in r.text.lower():
            hint = " (Google dobara connect karo: ULTRON Settings > CONNECT GOOGLE, naya token Render aur GitHub me daalo)"
        raise FactoryError(f"YouTube {path} fail {r.status_code}: {r.text[:200]}{hint}")
    return r.json()


def my_channel(token: str) -> dict:
    items = yt(token, "GET", "channels", params={"part": "snippet,statistics", "mine": "true"}).get("items") or []
    if not items:
        raise FactoryError("Is Google account par YouTube channel nahi mila.")
    c = items[0]
    return {"id": c["id"], "title": c["snippet"]["title"], "subs": int(c["statistics"].get("subscriberCount", 0))}


def _when(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


# --------------------------------------------------------------------- subscribers
def recent_subscriber_names(token: str, n: int) -> list:
    """Best effort: only people whose subscriptions are public show up."""
    try:
        items = yt(token, "GET", "subscriptions", params={
            "part": "subscriberSnippet", "mySubscribers": "true", "order": "recent", "maxResults": max(1, min(n, 5))}
        ).get("items", [])
        return [i["subscriberSnippet"]["title"] for i in items if i.get("subscriberSnippet", {}).get("title")]
    except FactoryError:
        return []


def check_subscribers(token: str, ch: dict, st: dict) -> int:
    now, prev = ch["subs"], st.get("subs")
    st["subs"] = now
    if prev is None:
        log(f"subscribers: abhi {now} (pehli baar, count save kiya)")
        return 0
    gain = now - prev
    if gain <= 0:
        log(f"subscribers: {now} (koi naya nahi)")
        return 0
    names = recent_subscriber_names(token, gain)
    msg = f"Boss, {gain} naya subscriber aaya! Ab total {now}."
    if names:
        msg += " Naye: " + ", ".join(names)
    log(msg)
    notify(f"{ch['title']}: +{gain} subscriber", msg)
    return gain


# ---------------------------------------------------------------------- comments
def write_reply(comment: str) -> str | None:
    """Short reply in the commenter's own language. None = do not reply."""
    low = comment.lower()
    if any(k in low for k in ("http", "www.", ".com", "t.me/", "whatsapp.com")) or len(comment.strip()) < 2:
        return None
    prompt = (
        "You manage replies for the YouTube Shorts channel Mythobharat (Indian mythology and history, Hindi).\n"
        "Write ONE short, warm reply (max 2 sentences, under 200 characters) to the viewer comment below.\n"
        "Rules: reply in the SAME language and script as the comment (Hindi in Devanagari, Hinglish in Roman, English in English). "
        "Be friendly and genuine, thank praise, answer simple questions only with well-known facts, never promise anything, "
        "never add links, never ask for subscribe in every reply, at most one emoji.\n"
        "Reply with exactly SKIP (nothing else) if the comment is spam, abusive, hateful, communal/political, "
        "a link or promotion, or if a reply is not appropriate.\n\n"
        f"Comment:\n\"\"\"{comment[:600]}\"\"\"")

    def build(m):
        return {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.7, "maxOutputTokens": 200, **thinking(m)}}

    text = parts_text(gem_try(TEXT_MODELS, build, "reply")).strip().strip('"').strip()
    if not text or text.upper().startswith("SKIP") or "http" in text.lower():
        return None
    return text[:300]


def eligible(thread: dict, my_id: str, replied: set, now: datetime) -> bool:
    top = thread.get("snippet", {}).get("topLevelComment", {})
    sn = top.get("snippet", {})
    if not top.get("id") or top["id"] in replied or thread["snippet"].get("canReply") is False:
        return False
    if sn.get("authorChannelId", {}).get("value") == my_id:
        return False
    for r in thread.get("replies", {}).get("comments", []):
        if r.get("snippet", {}).get("authorChannelId", {}).get("value") == my_id:
            return False   # already answered (by Ultron or by you)
    age = (now - _when(sn["publishedAt"])).total_seconds()
    return MIN_AGE_S <= age <= MAX_AGE_H * 3600


def reply_comments(token: str, ch: dict, st: dict, auto: bool) -> list:
    threads = yt(token, "GET", "commentThreads", params={
        "part": "snippet,replies", "allThreadsRelatedToChannelId": ch["id"], "order": "time",
        "maxResults": 50, "textFormat": "plainText"}).get("items", [])
    replied = set(st.get("replied", []))
    now = datetime.now(timezone.utc)
    done = []
    for t in threads:
        if len(done) >= MAX_REPLIES:
            break
        if not eligible(t, ch["id"], replied, now):
            continue
        top = t["snippet"]["topLevelComment"]
        text = top["snippet"].get("textDisplay") or top["snippet"].get("textOriginal", "")
        reply = write_reply(text)
        item = {"comment_id": top["id"], "comment": text[:200], "reply": reply, "posted": False}
        if auto:
            st.setdefault("replied", []).append(top["id"])     # also remember SKIPs so they are not re-checked
        if reply and auto:
            time.sleep(random.uniform(2, 6))                   # natural gap between replies
            yt(token, "POST", "comments", params={"part": "snippet"},
               json={"snippet": {"parentId": top["id"], "textOriginal": reply}})
            item["posted"] = True
        done.append(item)
        log(("POSTED" if item["posted"] else "DRY" if reply else "SKIP"), "|", text[:60].replace("\n", " "), "->", reply)
    return done


# -------------------------------------------------------------------------- main
def main() -> int:
    auto = os.getenv("COMMENT_AUTO_REPLY", "").lower() in ("1", "true", "yes")
    token = yt_token()
    if not token:
        raise FactoryError("GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET / GOOGLE_REFRESH_TOKEN chahiye.")
    st = load_state()
    ch = my_channel(token)
    log(f"channel: {ch['title']} ({ch['subs']} subscribers), comment auto-reply: {'ON' if auto else 'OFF (dry run)'}")
    failed = 0
    try:
        check_subscribers(token, ch, st)
    except FactoryError as e:
        failed += 1
        log("subscriber check fail:", e)
    try:
        done = reply_comments(token, ch, st, auto)
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "replies.json").write_text(json.dumps(done, ensure_ascii=False, indent=1), "utf-8")
        posted = sum(1 for d in done if d["posted"])
        if posted:
            notify("Mythobharat: comments", f"Boss, Ultron ne {posted} comment ka reply de diya.")
    except FactoryError as e:
        failed += 1
        log("comments fail:", e)
    save_state(st)
    return 1 if failed == 2 else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except FactoryError as e:
        print("ERROR:", e, file=sys.stderr)
        sys.exit(1)
