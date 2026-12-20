"""ULTRON video factory: idea -> Hindi script -> voiceover -> images -> video -> YouTube.

Runs on GitHub Actions (free, has ffmpeg + RAM), NOT on the Render web server.
    python ultron_factory.py              # make a video and upload it (unlisted by default)
    DRY_RUN=1 python ultron_factory.py    # make the video only, no YouTube upload

Needs: GEMINI_API_KEY. For upload: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN.
Optional: PEXELS_API_KEY (stock photo fallback), VOICE_NAME, YT_PRIVACY, CHANNEL_NICHE.
"""
import base64
import datetime
import json
import os
import pathlib
import random
import re
import subprocess
import sys
import time
import wave

import requests

import ultron_safety as _safety

API = "https://generativelanguage.googleapis.com/v1beta/models"
OUT = pathlib.Path(os.getenv("OUT_DIR", "out"))
W, H, FPS = 1080, 1920, 30

TEXT_MODELS = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.1-flash-lite", "gemini-2.5-flash"]
TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-3.1-flash-tts-preview",
              "gemini-2.5-flash-preview-tts"]
IMAGE_MODELS = ["gemini-3.1-flash-lite-image", "gemini-3.1-flash-image", "gemini-nano-banana-2.1",
                "gemini-2.5-flash-image"]

NICHE = os.getenv("CHANNEL_NICHE", "Indian mythology, Itihaas and Bharat ki kahaniyan (Mythobharat)")
STYLE = ("vertical 9:16 cinematic photorealistic 3D render, Unreal Engine 5 look, dramatic volumetric lighting, "
         "rich warm colours, ultra detailed, shallow depth of field, 8k, "
         "no text, no letters, no watermark, no captions")


_T0 = time.monotonic()


def log(*a):
    t = int(time.monotonic() - _T0)
    print(f"[factory +{t // 60}:{t % 60:02d}]", *a, flush=True)


class FactoryError(Exception):
    pass


# --------------------------------------------------------------------------- Gemini
def _model_problem(msg: str) -> bool:
    m = msg.lower()
    return any(k in m for k in ("no longer available", "not found", "not supported", "not available to new",
                                "unsupported", "is not a valid model", "high demand", "overloaded", "unavailable",
                                "try again later", "quota", "exhausted"))


def gem_post(model: str, payload: dict, timeout: int = 120, retries: int = 3, wait_step: int = 20) -> dict:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise FactoryError("GEMINI_API_KEY set nahi hai.")
    for attempt in range(retries + 1):
        r = requests.post(f"{API}/{model}:generateContent", json=payload, timeout=timeout,
                          headers={"x-goog-api-key": key, "Content-Type": "application/json"})
        if r.status_code in (429, 500, 503) and attempt < retries:
            wait = wait_step * (attempt + 1)
            log(f"{model}: HTTP {r.status_code}, {wait}s ruk ke dobara")
            time.sleep(wait)
            continue
        break
    if r.status_code != 200:
        try:
            msg = r.json()["error"]["message"]
        except Exception:
            msg = r.text[:200]
        raise FactoryError(f"{model} HTTP {r.status_code}: {msg}")
    return r.json()


def gem_try(models, payload_for, what: str) -> dict:
    """Try each model until one works. Only 'model unavailable' errors move on to the next model."""
    last = None
    for m in dict.fromkeys(x for x in models if x):
        try:
            data = gem_post(m, payload_for(m))
            log(f"{what}: {m} ok")
            return data
        except FactoryError as e:
            last = e
            log(f"{what}: {e}")
            if not _model_problem(str(e)):
                raise
    raise last or FactoryError(f"{what}: koi model nahi chala")


def parts_text(data: dict) -> str:
    parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts).strip()


def parse_json(text: str):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise FactoryError("Gemini ka JSON jawab samajh nahi aaya")
        return json.loads(m.group(0))


def thinking(model: str) -> dict:
    return {"thinkingConfig": {"thinkingBudget": 0}} if model.startswith("gemini-2.5") else {}


# ------------------------------------------------------------------- YouTube auth
def yt_token():
    cid, sec, rt = (os.getenv(k) for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN"))
    if not (cid and sec and rt):
        return None
    r = requests.post("https://oauth2.googleapis.com/token", timeout=30, data={
        "client_id": cid, "client_secret": sec, "refresh_token": rt, "grant_type": "refresh_token"})
    if r.status_code != 200:
        raise FactoryError(f"Google login fail ({r.status_code}). Token dobara banao: ULTRON Settings > CONNECT GOOGLE.")
    return r.json()["access_token"]


def recent_titles(token) -> list:
    if not token:
        return []
    try:
        h = {"Authorization": f"Bearer {token}"}
        ch = requests.get("https://www.googleapis.com/youtube/v3/channels", headers=h, timeout=30,
                          params={"part": "contentDetails", "mine": "true"}).json()
        pl = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        items = requests.get("https://www.googleapis.com/youtube/v3/playlistItems", headers=h, timeout=30,
                             params={"part": "snippet", "playlistId": pl, "maxResults": 30}).json().get("items", [])
        return [i["snippet"]["title"] for i in items]
    except Exception as e:  # de-duplication is a nice-to-have, never fatal
        log("purane titles nahi mile:", e.__class__.__name__)
        return []


# --------------------------------------------------------------------------- idea
def trending_titles(token) -> list:
    """Top-viewed Shorts of the last 7 days in our niche (best effort) - inspiration for what works now."""
    if not token:
        return []
    try:
        since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        r = requests.get("https://www.googleapis.com/youtube/v3/search", timeout=30,
                         headers={"Authorization": f"Bearer {token}"},
                         params={"part": "snippet", "type": "video", "order": "viewCount", "videoDuration": "short",
                                 "publishedAfter": since, "regionCode": "IN", "relevanceLanguage": "hi",
                                 "q": os.getenv("TREND_QUERY", "mahabharat ramayan hindu mythology itihaas shorts"),
                                 "maxResults": 10})
        return [i["snippet"]["title"] for i in r.json().get("items", [])][:10] if r.status_code == 200 else []
    except Exception as e:
        log("trending nahi mila:", e.__class__.__name__)
        return []


def pick_idea(recent: list, trending: list | None = None) -> dict:
    hot = "\n".join(f"- {t}" for t in (trending or [])) or "(not available)"
    avoid = "\n".join(f"- {t}" for t in recent) or "(none yet)"
    prompt = (
        f"You research ideas for a YouTube Shorts channel. Channel niche: {NICHE}.\n"
        "Use Google Search to find ONE topic in this niche that is likely to do well as a 45-second Short right now "
        "(trending, curious, emotionally gripping, evergreen mythology/history stories also fine). "
        "It must be a topic you can back with well-documented facts from epics, puranas or reliable history. "
        "Do not choose anything communal, political or disrespectful to any faith.\n"
        f"Videos in this niche that got the most views this week (learn what hooks work; do NOT copy):\n{hot}\n\n"
        f"Do NOT repeat or closely resemble these recent videos:\n{avoid}\n\n"
        'Reply with ONLY JSON: {"topic": "...", "angle": "the surprising hook", '
        '"facts": ["5 short verified facts, with the source name in brackets"]}')

    def build(m, with_search=True):
        p = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
             "generationConfig": {"temperature": 1.0, "maxOutputTokens": 2048, **thinking(m)}}
        if with_search:
            p["tools"] = [{"google_search": {}}]
        return p

    try:
        data = gem_try(TEXT_MODELS, build, "idea(search)")
    except FactoryError as e:
        log("search wala idea fail, bina search ke:", e)
        data = gem_try(TEXT_MODELS, lambda m: build(m, False), "idea")
    idea = parse_json(parts_text(data))
    if not idea.get("topic"):
        raise FactoryError("Idea me topic nahi mila")
    log("topic:", idea["topic"])
    return idea


# -------------------------------------------------------------------------- script
def write_script(idea: dict) -> dict:
    prompt = (
        f"Write a YouTube Short for the channel Mythobharat ({NICHE}).\n"
        f"Topic: {idea['topic']}\nAngle: {idea.get('angle', '')}\nVerified facts to use (use ONLY these facts):\n"
        + "\n".join(f"- {f}" for f in idea.get("facts", [])) + "\n\n"
        "Rules:\n"
        "- Narration language: simple spoken HINDI in Devanagari script. Warm storyteller tone.\n"
        "- Exactly 5 scenes. Total spoken text 100-125 words (about 40-50 seconds). "
        "RETENTION: scene 1 is a 1-sentence shock/curiosity hook (a question or a startling claim) that makes people stay; "
        "tease an open loop early ('aur aakhir mein jo hua...') and pay it off in the last scene; short punchy sentences, no filler; "
        "make the last line connect back to the first line so the Short feels like it loops.\n"
        "Last scene ends with a short question for comments + 'Mythobharat ko follow karein'.\n"
        "- DIALOGUE: mix a Narrator with 1-2 story characters who SPEAK in first person (short, dramatic lines, in Hindi). "
        "Each scene has one speaker: 'Narrator' or the character's name (Devanagari or English). Scene 1 and the last scene are the Narrator. "
        "For every non-Narrator speaker give gender: 'male' or 'female'. Narrator gender 'male'.\n"
        "- characters: list of {name, look} where look is an English visual description (age, clothes, face, build) reused in every image_prompt "
        "where that character appears, so the character looks the same in all scenes.\n"
        "- Do not invent shlokas, quotes, or facts. If unsure, leave it out. Respectful to all faiths.\n"
        "- image_prompt: ENGLISH, one vivid visual description of that scene (cinematic realistic 3D render, dramatic lighting, no text in image). "
        "stock_query: 2-3 English words for a stock photo search. Show the speaking character in the frame.\n"
        "- title: Hindi, curiosity hook, under 70 characters, no hashtags. description: 2 Hindi lines. "
        "hashtags: 5 items starting with #. tags: 12 search keywords for YouTube (mix Hindi in Devanagari and English, no #).\n"
        'Reply ONLY JSON: {"title": "", "description": "", "hashtags": [], "tags": [], "characters": [{"name": "", "look": ""}], "scenes": '
        '[{"speaker": "Narrator", "gender": "male", "narration": "", "image_prompt": "", "stock_query": ""}]}')

    def build(m):
        return {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.8, "maxOutputTokens": 4096,
                                     "responseMimeType": "application/json", **thinking(m)}}

    sc = parse_json(parts_text(gem_try(TEXT_MODELS, build, "script")))
    scenes = [s for s in sc.get("scenes", []) if str(s.get("narration", "")).strip()]
    if not 4 <= len(scenes) <= 10 or not sc.get("title"):
        raise FactoryError("Script ka format theek nahi aaya (scenes/title)")
    sc["scenes"] = scenes
    words = sum(len(s["narration"].split()) for s in scenes)
    if not 85 <= words <= 140:
        log(f"dhyan do: script {words} words ka hai (target 100-125)")
    log(f"script: {len(scenes)} scenes, {words} words, title: {sc['title']}")
    return sc


# ---------------------------------------------------------------------------- SEO
def gem_json(prompt: str, what: str, temperature: float = 0.0, tokens: int = 512):
    data = gem_try(TEXT_MODELS, lambda m: {"contents": [{"parts": [{"text": prompt}]}],
                   "generationConfig": {"temperature": temperature, "maxOutputTokens": tokens,
                                        "responseMimeType": "application/json"}}, what)
    return parse_json(parts_text(data))


def youtube_suggestions(query: str, limit: int = 10) -> list:
    """Real YouTube search-box suggestions (what people actually type). Best effort, never fatal."""
    try:
        r = requests.get("https://suggestqueries.google.com/complete/search", timeout=15,
                         params={"client": "firefox", "ds": "yt", "hl": "hi", "gl": "IN", "q": query})
        data = r.json() if r.status_code == 200 else []
        return [str(x) for x in data[1]][:limit] if len(data) > 1 else []
    except Exception as e:
        log("suggestions nahi mile:", e.__class__.__name__)
        return []


def seo_pack(idea: dict, script: dict, long: bool = False) -> dict:
    """Runs before every video: keyword research, then title/description/tags/hashtags written around real searches."""
    seeds = [idea["topic"], f"{idea['topic']} shorts", "mythology stories hindi", "itihaas hindi shorts"]
    seen, sugg = set(), []
    for q in seeds:
        for x in youtube_suggestions(q):
            if x.lower() not in seen:
                seen.add(x.lower())
                sugg.append(x)
    story = " ".join(s["narration"] for s in script["scenes"])[:900]
    kind = "long documentary-style video (8-10 minutes)" if long else "Short"
    prompt = (
        f"You are a YouTube SEO expert for the Hindi channel Mythobharat ({NICHE}). This is a {kind}.\n"
        f"Topic: {idea['topic']}\nStory (Hindi): {story}\n"
        "Real YouTube search suggestions people type (use the relevant ones naturally, do not invent searches):\n"
        + ("\n".join(f"- {x}" for x in sugg[:30]) or "(none)") + "\n\n"
        "Write the final metadata:\n"
        "- title: Hindi (Devanagari), max 70 characters, main search keyword in the first half, curiosity hook, "
        "no clickbait lies, no hashtags, no emojis spam (max 1).\n"
        "- description: line 1 = the main keyword sentence that hooks; lines 2-3 = what the video tells (Hindi); "
        f"then one line 'Mythobharat ko follow karein, roz ek nayi kahani.'; keep under {1200 if long else 600} characters. No fake claims. "
        "Do NOT write timestamps/chapters, they are added separately.\n"
        "- tags: 15 tags, mix of Hindi (Devanagari) and English, most important first, each under 30 characters, no #.\n"
        "- hashtags: exactly 3 to 5 starting with #, the first three are the most relevant (YouTube shows them above the title).\n"
        "- keywords: the 5 main search phrases you targeted.\n"
        'Reply ONLY JSON: {"title": "", "description": "", "tags": [], "hashtags": [], "keywords": []}')

    def build(m):
        return {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.4, "maxOutputTokens": 2048,
                                     "responseMimeType": "application/json", **thinking(m)}}
    try:
        seo = parse_json(parts_text(gem_try(TEXT_MODELS, build, "seo")))
        if not str(seo.get("title", "")).strip():
            raise FactoryError("SEO title khali")
    except Exception as e:   # SEO is an upgrade; the script's own metadata is the safe fallback
        log("SEO step fail, script ka metadata use ho raha hai:", e)
        return {"keywords": [], "used": False}
    out = {"title": str(seo["title"]).strip()[:95], "used": True,
           "description": str(seo.get("description") or script.get("description", "")).strip(),
           "tags": [str(x).strip().lstrip("#") for x in seo.get("tags", []) if str(x).strip()][:20],
           "hashtags": [("#" + str(x).strip().lstrip("#").replace(" ", "")) for x in seo.get("hashtags", []) if str(x).strip()][:5],
           "keywords": [str(x) for x in seo.get("keywords", [])][:8]}
    log(f"SEO: {len(sugg)} suggestions, title: {out['title']}")
    return out


# ----------------------------------------------------------------------------- TTS
MALE_VOICES = ["Fenrir", "Orus", "Puck", "Charon"]
FEMALE_VOICES = ["Kore", "Aoede", "Leda", "Zephyr"]


def assign_voices(scenes: list) -> list:
    """Narrator = VOICE_NAME (default Charon); each character gets its own voice, kept the same across scenes."""
    narr = os.getenv("VOICE_NAME") or "Charon"
    used, mapping, out = {narr}, {}, []
    for sc in scenes:
        who = str(sc.get("speaker") or "Narrator").strip()
        if who.lower() in ("narrator", "सूत्रधार", "narration"):
            out.append(narr)
            continue
        if who not in mapping:
            pool = FEMALE_VOICES if str(sc.get("gender", "")).lower().startswith("f") else MALE_VOICES
            mapping[who] = next((v for v in pool if v not in used), pool[len(mapping) % len(pool)])
            used.add(mapping[who])
        out.append(mapping[who])
    return out


def _tts_one(text: str, voice: str, narrator: bool):
    style = ("Read this in Hindi, in a calm, deep, engaging storytelling voice, at a steady natural pace:\n"
             if narrator else
             "Say this line in Hindi as a character in a dramatic film scene, with emotion and expression:\n")

    def build(m):
        return {"contents": [{"parts": [{"text": style + text}]}],
                "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}

    data = gem_try(TTS_MODELS, build, "voice")
    try:
        part = data["candidates"][0]["content"]["parts"][0]["inlineData"]
    except (KeyError, IndexError):
        raise FactoryError("TTS se awaaz nahi mili")
    rate = 24000
    m = re.search(r"rate=(\d+)", part.get("mimeType", ""))
    if m:
        rate = int(m.group(1))
    return base64.b64decode(part["data"]), rate


def make_voice(scenes: list, path: pathlib.Path) -> float:
    """One TTS call per scene (different voice per speaker). Stores each scene's real length in s['_dur']."""
    voices = assign_voices(scenes)
    narr = os.getenv("VOICE_NAME") or "Charon"
    pcm_all, rate0, gap = b"", None, 0.25
    for sc, v in zip(scenes, voices):
        pcm, rate = _tts_one(sc["narration"].strip(), v, v == narr)
        if rate0 is None:
            rate0 = rate
        elif rate != rate0:
            raise FactoryError("Alag sample rate aaya, voice jodna mushkil")
        pause = b"\x00\x00" * int(rate * gap)
        pcm_all += pcm + pause
        sc["_dur"] = (len(pcm) + len(pause)) / 2 / rate
        time.sleep(1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate0)
        w.writeframes(pcm_all)
    dur = len(pcm_all) / 2 / rate0
    log(f"voice: {dur:.1f}s, voices: {sorted(set(voices))}")
    return dur


# --------------------------------------------------------------------------- images
def gradient_image(path: pathlib.Path, seed: int):
    from PIL import Image, ImageDraw
    rnd = random.Random(seed)
    img = Image.new("RGB", (W, H))
    px = ImageDraw.Draw(img)
    c1, c2 = (8, 14, 40), (rnd.randint(150, 230), rnd.randint(70, 120), rnd.randint(10, 50))
    for y in range(H):
        t = (y / H) ** 1.6
        px.line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(c1, c2)))
    cx, cy = int(W * rnd.uniform(0.3, 0.7)), int(H * rnd.uniform(0.3, 0.55))
    for i in range(rnd.randint(5, 10), 0, -1):
        r = i * rnd.choice((55, 70, 90))
        px.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(255, 200, 90), width=2)
    img.save(path, "JPEG", quality=90)


_USED_STOCK: set = set()


def _pick_new(urls: list):
    """Pick a photo not used earlier in this video."""
    fresh = [u for u in urls if u not in _USED_STOCK] or urls
    u = random.choice(fresh)
    _USED_STOCK.add(u)
    return u


def pexels_image(query: str, path: pathlib.Path) -> bool:
    key = os.getenv("PEXELS_API_KEY")
    if not key:
        return False
    try:
        r = requests.get("https://api.pexels.com/v1/search", headers={"Authorization": key}, timeout=30,
                         params={"query": query, "orientation": "landscape" if W > H else "portrait", "per_page": 8})
        photos = r.json().get("photos") or []
        if not photos:
            return False
        url = _pick_new([p["src"]["large2x"] for p in photos])
        path.write_bytes(requests.get(url, timeout=60).content)
        return True
    except Exception as e:
        log("pexels fail:", e.__class__.__name__)
        return False


def pixabay_image(query: str, path: pathlib.Path) -> bool:
    """Free alternative to Pexels (key: PIXABAY_API_KEY). Photos only, safe search on."""
    key = os.getenv("PIXABAY_API_KEY")
    if not key:
        return False
    try:
        r = requests.get("https://pixabay.com/api/", timeout=30,
                         params={"key": key, "q": query[:90], "image_type": "photo", "safesearch": "true",
                                 "orientation": "horizontal" if W > H else "vertical", "per_page": 20, "min_width": 1000})
        hits = r.json().get("hits") or []
        if not hits:
            return False
        url = _pick_new([h.get("largeImageURL") or h.get("webformatURL") for h in hits])
        path.write_bytes(requests.get(url, timeout=60).content)
        return True
    except Exception as e:
        log("pixabay fail:", e.__class__.__name__)
        return False


PHOTO_CREDITS: list = []   # "Photo by X on Unsplash" lines; added to the video description (Unsplash rules)


def unsplash_image(query: str, path: pathlib.Path) -> bool:
    """Free key (UNSPLASH_ACCESS_KEY). Demo limit is 50 requests/hour; attribution is added automatically."""
    key = os.getenv("UNSPLASH_ACCESS_KEY")
    if not key:
        return False
    try:
        hdr = {"Authorization": f"Client-ID {key}", "Accept-Version": "v1"}
        r = requests.get("https://api.unsplash.com/search/photos", headers=hdr, timeout=30,
                         params={"query": query[:90], "per_page": 15, "content_filter": "high",
                                 "orientation": "landscape" if W > H else "portrait"})
        res = r.json().get("results") or []
        if not res:
            return False
        fresh = [x for x in res if x["id"] not in _USED_STOCK] or res
        p = random.choice(fresh)
        _USED_STOCK.add(p["id"])
        path.write_bytes(requests.get(p["urls"]["regular"], timeout=60).content)
        try:   # Unsplash asks apps to report downloads
            requests.get(p["links"]["download_location"], headers=hdr, timeout=15)
        except Exception:
            pass
        name = (p.get("user") or {}).get("name") or "Unsplash photographer"
        line = f"Photo by {name} on Unsplash"
        if line not in PHOTO_CREDITS:
            PHOTO_CREDITS.append(line)
        return True
    except Exception as e:
        log("unsplash fail:", e.__class__.__name__)
        return False


def credits_text() -> str:
    return ("\n\nPhoto credits: " + "; ".join(PHOTO_CREDITS[:25])) if PHOTO_CREDITS else ""


def stock_image(query: str, path: pathlib.Path) -> bool:
    return pexels_image(query, path) or pixabay_image(query, path) or unsplash_image(query, path)


_IMG_DEAD: set = set()       # models that keep failing (limit / overload / retired) are skipped for the rest of the run
_IMG_STRIKES: dict = {}
_IMG_DEADLINE: list = [None]  # time budget for the whole image stage (IMAGE_BUDGET_SEC)


def gemini_image(prompt: str, path: pathlib.Path) -> bool:
    """One image. Never burns more than ~2 minutes: rate limits make a model 'dead' after 2 strikes instead of waiting."""
    if _IMG_DEADLINE[0] and time.monotonic() > _IMG_DEADLINE[0]:
        return False
    wide = W > H
    style = STYLE.replace("vertical 9:16", "horizontal 16:9") if wide else STYLE
    variants = [
        {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "16:9" if wide else "9:16"}},
        {"responseModalities": ["TEXT", "IMAGE"]},
    ]
    for model in IMAGE_MODELS:
        if model in _IMG_DEAD:
            continue
        for gen in variants:
            try:
                data = gem_post(model, {"contents": [{"parts": [{"text": f"{prompt}. Style: {style}"}]}],
                                        "generationConfig": gen}, timeout=90, retries=1, wait_step=8)
            except (FactoryError, requests.RequestException) as e:
                msg = str(e)
                if model not in _IMG_STRIKES:
                    log(f"image {model} pehli error: {msg[:160]}")
                if _model_problem(msg) or isinstance(e, requests.RequestException):
                    gone = any(k in msg.lower() for k in ("not found", "no longer available", "not supported", "unsupported"))
                    _IMG_STRIKES[model] = _IMG_STRIKES.get(model, 0) + (2 if gone else 1)
                    if _IMG_STRIKES[model] >= 2:
                        _IMG_DEAD.add(model)
                        log(f"image model {model} band (baar-baar fail): {msg[:90]}")
                    break  # next model
                continue  # next generationConfig variant
            for p in ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []:
                inline = p.get("inlineData") or p.get("inline_data")
                if inline and inline.get("data"):
                    path.write_bytes(base64.b64decode(inline["data"]))
                    _IMG_STRIKES[model] = 0
                    return True
    return False


def make_images(scenes: list, folder: pathlib.Path) -> list:
    """Per scene: AI image -> Pexels -> reuse an earlier image of this video -> gradient. Time-boxed by IMAGE_BUDGET_SEC."""
    import shutil
    _USED_STOCK.clear()
    _IMG_DEAD.clear()
    _IMG_STRIKES.clear()
    _IMG_DEADLINE[0] = time.monotonic() + float(os.getenv("IMAGE_BUDGET_SEC", "1500"))
    paths, good, ai = [], [], set()
    for i, s in enumerate(scenes):
        p = folder / f"scene{i}.img"
        how = "gemini"
        if s.get("reuse_prev") and paths and (len(paths) - 1) in ai:
            shutil.copy(paths[-1], p)       # same picture, the next shot zooms the other way
            how = "reuse"
        elif gemini_image(_safety.clean_image_prompt(s.get("image_prompt") or s.get("stock_query") or "ancient Indian temple at dawn"), p):
            good.append(p)
            ai.add(i)
        else:
            how = "pexels"
            if stock_image(s.get("stock_query") or "temple india", p):
                good.append(p)
            elif good:
                how = "reuse"
                shutil.copy(good[i % len(good)], p)
            else:
                how = "gradient"
                gradient_image(p, i)
        log(f"scene {i + 1}/{len(scenes)}: image via {how}")
        paths.append(p)
    return paths


# ---------------------------------------------------------------------- captions/video
def ass_time(t: float) -> str:
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def scene_times(scenes: list, total: float) -> list:
    if all("_dur" in x for x in scenes):
        t, out = 0.0, []
        for i, x in enumerate(scenes):
            d = x["_dur"] + (total - sum(y["_dur"] for y in scenes) if i == len(scenes) - 1 else 0)
            out.append((t, t + d))
            t += d
        return out
    weights = [max(1, len(s["narration"])) for s in scenes]
    s = sum(weights)
    t, out = 0.0, []
    for w in weights:
        d = total * w / s
        out.append((t, t + d))
        t += d
    return out


def write_ass(scenes: list, times: list, path: pathlib.Path):
    font = os.getenv("CAPTION_FONT", "Noto Sans Devanagari")
    head = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 2\n\n"
        "[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,"
        "Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,"
        "MarginR,MarginV,Encoding\n"
        f"Style: Default,{font},{84 if H > W else 60},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,"
        f"{6 if H > W else 5},2,2,{70 if H > W else 160},{70 if H > W else 160},{430 if H > W else 70},1\n\n"
        "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n")
    lines = []
    for sc, (a, b) in zip(scenes, times):
        words = sc["narration"].split()
        if str(sc.get("speaker", "Narrator")).lower() not in ("narrator", "सूत्रधार", "narration") and words:
            words[0], words[-1] = "“" + words[0], words[-1] + "”"
        chunks = [" ".join(words[i:i + 4]) for i in range(0, len(words), 4)] or [""]
        tot = sum(len(c) for c in chunks) or 1
        t = a
        for c in chunks:
            d = (b - a) * len(c) / tot
            safe = c.replace("{", "(").replace("}", ")").replace("\n", " ")
            lines.append(f"Dialogue: 0,{ass_time(t)},{ass_time(t + d)},Default,,0,0,0,,{safe}")
            t += d
    path.write_text(head + "\n".join(lines) + "\n", "utf-8")


def run(cmd: list, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise FactoryError(f"ffmpeg fail: {' '.join(cmd[:3])} ...\n{r.stderr[-800:]}")


def build_video(images: list, scenes: list, voice: pathlib.Path, audio_dur: float, out: pathlib.Path):
    work = out.parent
    times = scene_times(scenes, audio_dur + 0.5)
    clips = []
    for i, (img, (a, b)) in enumerate(zip(images, times)):
        dur = b - a
        frames = max(2, int(dur * FPS))
        zoom = ("min(zoom+0.0007,1.18)" if i % 2 == 0 else "if(eq(on,0),1.18,max(zoom-0.0007,1.0))")
        vf = (f"scale={int(W * 1.25)}:{int(H * 1.25)}:force_original_aspect_ratio=increase,"
              f"crop={int(W * 1.25)}:{int(H * 1.25)},"
              f"zoompan=z='{zoom}':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS},"
              "format=yuv420p")
        clip = work / f"clip{i}.mp4"
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(img), "-vf", vf, "-frames:v", str(frames),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", str(clip)])
        clips.append(clip)
    (work / "list.txt").write_text("".join(f"file '{c.name}'\n" for c in clips), "utf-8")
    write_ass(scenes, times, work / "captions.ass")
    music = pathlib.Path(os.getenv("BG_MUSIC", "assets/bg.mp3"))
    if music.exists():   # optional soft background music (only use music you have the rights to)
        vol = os.getenv("BG_MUSIC_VOLUME", "0.12")
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "list.txt",
               "-i", voice.name, "-stream_loop", "-1", "-i", str(music.resolve()),
               "-filter_complex", f"[1:a]volume=1.0[v];[2:a]volume={vol}[m];[v][m]amix=inputs=2:duration=first,volume=2,alimiter=limit=0.95[a]",
               "-vf", "subtitles=captions.ass", "-map", "0:v", "-map", "[a]"]
    else:
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "list.txt",
               "-i", voice.name, "-vf", "subtitles=captions.ass", "-map", "0:v", "-map", "1:a"]
    run(cmd + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out.name], cwd=work)
    for c in clips:
        c.unlink(missing_ok=True)


# ---------------------------------------------------------------------------- upload
def upload(video: pathlib.Path, meta: dict, token: str, short: bool = True, privacy: str | None = None) -> dict:
    privacy = privacy or os.getenv("YT_PRIVACY", "unlisted")
    if privacy not in ("private", "unlisted", "public"):
        privacy = "unlisted"
    tags, seen, total = [], set(), 0
    for t in list(meta.get("tags", [])) + [h.lstrip("#") for h in meta.get("hashtags", [])] + (["Shorts", "Mythobharat"] if short else ["Mythobharat"]):
        t = str(t).strip().lstrip("#")
        if t and t.lower() not in seen and total + len(t) + 1 <= 450:
            seen.add(t.lower())
            tags.append(t)
            total += len(t) + 1
    desc = (meta.get("description", "") + "\n\n" + " ".join(meta.get("hashtags", [])) + (" #Shorts" if short else "")).strip()
    body = {"snippet": {"title": meta["title"][:95], "description": desc, "tags": tags, "categoryId": "27",
                           "defaultLanguage": "hi", "defaultAudioLanguage": "hi"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False,
                       "containsSyntheticMedia": True}}  # honest AI-content disclosure
    size = video.stat().st_size
    init = requests.post("https://www.googleapis.com/upload/youtube/v3/videos", timeout=60,
                         params={"uploadType": "resumable", "part": "snippet,status"},
                         headers={"Authorization": f"Bearer {token}", "X-Upload-Content-Type": "video/mp4",
                                  "X-Upload-Content-Length": str(size)}, json=body)
    if init.status_code != 200:
        raise FactoryError(f"YouTube upload shuru nahi hua ({init.status_code}): {init.text[:300]}")
    with open(video, "rb") as f:
        up = requests.put(init.headers["Location"], data=f, timeout=900, headers={"Content-Type": "video/mp4"})
    if up.status_code not in (200, 201):
        raise FactoryError(f"YouTube upload fail ({up.status_code}): {up.text[:300]}")
    vid = up.json().get("id")
    return {"video_id": vid, "url": (f"https://youtube.com/shorts/{vid}" if short else f"https://youtube.com/watch?v={vid}"),
            "privacy": privacy}


# ------------------------------------------------------------------------------ main
def main() -> int:
    dry = os.getenv("DRY_RUN", "").lower() in ("1", "true", "yes")
    OUT.mkdir(parents=True, exist_ok=True)
    work = OUT / "work"
    work.mkdir(exist_ok=True)

    token = None
    try:
        token = yt_token()
    except FactoryError as e:
        if not dry:
            raise
        log("(dry run) Google token skip:", e)
    if not token and not dry:
        raise FactoryError("Upload ke liye GOOGLE_CLIENT_ID/SECRET/REFRESH_TOKEN chahiye. Ya DRY_RUN=1 se chalao.")

    idea = pick_idea(recent_titles(token), trending_titles(token))
    script = write_script(idea)
    why = _safety.review({"title": script.get("title", ""), "narration": " ".join(x["narration"] for x in script["scenes"])},
                         lambda p, w, **k: gem_json(p, w, **k))
    if why:
        raise FactoryError("Safety check ne video roka (upload nahi hoga): " + why)
    seo = seo_pack(idea, script)
    if seo.get("used"):
        for k in ("title", "description", "tags", "hashtags"):
            if seo.get(k):
                script[k] = seo[k]
    voice = work / "voice.wav"
    dur = make_voice(script["scenes"], voice)
    if dur > 170:
        raise FactoryError(f"Awaaz {dur:.0f}s ki hai, Short ke liye bahut lambi. Dobara chalao.")
    images = make_images(script["scenes"], work)
    video = work / "short.mp4"
    build_video(images, script["scenes"], voice, dur, video)
    final = OUT / "short.mp4"
    video.replace(final)
    for f in work.glob("*"):
        f.unlink(missing_ok=True)
    work.rmdir()

    meta = {"title": script["title"], "description": script.get("description", "") + credits_text(),
            "hashtags": script.get("hashtags", []), "tags": script.get("tags", []), "topic": idea["topic"], "facts": idea.get("facts", []),
            "script": [s["narration"] for s in script["scenes"]], "seconds": round(dur, 1),
            "seo_keywords": seo.get("keywords", [])}
    (OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), "utf-8")
    log(f"video tayyar: {final} ({final.stat().st_size // 1024} KB, {dur:.0f}s)")

    if dry:
        log("DRY_RUN: upload nahi kiya. Video 'Artifacts' me download karke dekho.")
        return 0
    res = upload(final, meta, token)
    (OUT / "upload.json").write_text(json.dumps(res, indent=2), "utf-8")
    log(f"UPLOAD HO GAYA ({res['privacy']}): {res['url']}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except FactoryError as e:
        log("FAIL:", e)
        sys.exit(1)
