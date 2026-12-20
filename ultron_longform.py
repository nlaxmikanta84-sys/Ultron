"""Mythobharat LONG video maker (8-10 minutes, 16:9) - for public watch hours.

Flow: idea (Google Search) -> outline (8 chapters) -> chapter-by-chapter script (beats with dialogue)
      -> SEO pack -> voice -> AI images (2 per beat) -> ffmpeg video with Hindi captions -> thumbnail
      -> YouTube upload as PRIVATE by default (you review and press Public) -> phone alert (ntfy).

Reuses ultron_factory (Gemini fallbacks, TTS, images, ffmpeg, upload, SEO).
Env: GEMINI_API_KEY, GOOGLE_* (upload), NTFY_TOPIC, DRY_RUN, LONG_PRIVACY (private|unlisted|public, default private),
     LONG_CHAPTERS (8), LONG_BEATS (3), BG_MUSIC (optional mp3 path), VOICE_NAME
"""
import json
import os
import pathlib
import sys

import requests

import ultron_factory as F
from ultron_factory import FactoryError, TEXT_MODELS, gem_try, log, parse_json, parts_text, thinking

OUT = pathlib.Path(os.getenv("OUT_DIR", "out"))
CHAPTERS = int(os.getenv("LONG_CHAPTERS", "8"))
BEATS = int(os.getenv("LONG_BEATS", "3"))
SHOTS_PER_BEAT = int(os.getenv("LONG_SHOTS_PER_BEAT", "2"))      # picture changes per beat
IMAGES_PER_BEAT = int(os.getenv("LONG_IMAGES_PER_BEAT", "1"))    # new AI images per beat (2 = more variety, more quota)


# ------------------------------------------------------------------------------ helpers
def ask_json(prompt: str, what: str, temperature: float = 0.8, search: bool = False, tokens: int = 4096) -> dict:
    def build(m, with_search=search):
        p = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
             "generationConfig": {"temperature": temperature, "maxOutputTokens": tokens, **thinking(m)}}
        if with_search:
            p["tools"] = [{"google_search": {}}]
        else:
            p["generationConfig"]["responseMimeType"] = "application/json"
        return p

    try:
        data = gem_try(TEXT_MODELS, build, what)
    except FactoryError as e:
        if not search:
            raise
        log(f"{what}: search ke saath fail, bina search ke:", e)
        data = gem_try(TEXT_MODELS, lambda m: build(m, False), what)
    out = parse_json(parts_text(data))
    # Gemini sometimes wraps the answer in a list: [ {...} ]
    if isinstance(out, list) and len(out) == 1 and isinstance(out[0], dict):
        out = out[0]
    return out


def fmt_time(sec: float) -> str:
    sec = int(sec)
    h, m, s = sec // 3600, sec // 60 % 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ------------------------------------------------------------------------------ idea + script
def pick_long_idea(recent: list, trending: list) -> dict:
    hot = "\n".join(f"- {t}" for t in trending) or "(not available)"
    avoid = "\n".join(f"- {t}" for t in recent) or "(none yet)"
    prompt = (
        f"You research ideas for a YouTube channel. Niche: {F.NICHE}.\n"
        "Use Google Search to find ONE topic that can hold viewers for a 9-minute Hindi documentary-style story "
        "(a gripping story arc with a mystery, a turning point and a payoff; people actually search for it; "
        "backed by well-documented facts from epics, puranas or reliable history). "
        "Nothing communal, political or disrespectful to any faith.\n"
        f"Popular videos in this niche this week (learn what works; do NOT copy):\n{hot}\n\n"
        f"Do NOT repeat or closely resemble these recent videos:\n{avoid}\n\n"
        'Reply ONLY JSON: {"topic": "...", "angle": "the surprising hook", '
        '"facts": ["10 to 12 short verified facts, each with the source name in brackets"]}')
    idea = ask_json(prompt, "long idea", temperature=1.0, search=True, tokens=3072)
    if not idea.get("topic"):
        raise FactoryError("Idea me topic nahi mila")
    log("topic:", idea["topic"])
    return idea


def write_outline(idea: dict) -> dict:
    prompt = (
        f"Plan a 9-minute Hindi YouTube video for the channel Mythobharat ({F.NICHE}).\n"
        f"Topic: {idea['topic']}\nAngle: {idea.get('angle', '')}\nVerified facts (use ONLY these):\n"
        + "\n".join(f"- {x}" for x in idea.get("facts", [])) + "\n\n"
        f"Create exactly {CHAPTERS} chapters with a retention-first structure: chapter 1 opens with the most gripping moment (no greeting, "
        "no 'welcome to my channel'); every chapter ends with a small open question that pulls the viewer into the next; "
        f"chapter {max(3, CHAPTERS // 2)} contains a surprising twist (a re-hook); the last chapter pays off the promise from the start, "
        "then asks ONE comment question and teases the next story.\n"
        "- title: Hindi (Devanagari), max 70 characters, curiosity, no lies.\n"
        "- thumb_text: 2-4 Hindi words, very punchy, for the thumbnail.\n"
        "- characters: 1-3 story characters {name, gender: male|female, look: English visual description (age, clothes, face, build)}.\n"
        "- chapters: each {heading: short Hindi heading (max 5 words), summary: 1 English sentence}.\n"
        'Reply ONLY JSON: {"title": "", "thumb_text": "", "characters": [{"name": "", "gender": "male", "look": ""}], '
        '"chapters": [{"heading": "", "summary": ""}]}')
    ol = ask_json(prompt, "outline", temperature=0.8)
    chs = [c for c in ol.get("chapters", []) if str(c.get("heading", "")).strip()]
    if len(chs) < 4 or not str(ol.get("title", "")).strip():
        raise FactoryError("Outline ka format theek nahi aaya")
    ol["chapters"] = chs
    return ol


def write_chapter(idea: dict, ol: dict, i: int, prev_tail: str) -> list:
    chs = ol["chapters"]
    n = len(chs)
    chars = "\n".join(f"- {c.get('name')} ({c.get('gender', 'male')}): {c.get('look', '')}" for c in ol.get("characters", []))
    extra = ""
    if i == 0:
        extra = ("This is the OPENING: beat 1 must be a 30-40 word hook (a gripping scene or a startling question) that is spoken in the "
                 "first 12 seconds. No greeting, no intro, no channel name.\n")
    elif i == n - 1:
        extra = ("This is the FINAL chapter: pay off the opening promise, then in the last beat ask ONE comment question, tease the next story, "
                 "and say 'Mythobharat ko follow karein' once.\n")
    elif i == max(2, n // 2):
        extra = "This chapter contains the TWIST. Make it land: a short pause-like line, then the surprising fact.\n"
    prompt = (
        f"You are writing chapter {i + 1} of {n} of a 9-minute Hindi YouTube story for Mythobharat.\n"
        f"Topic: {idea['topic']}\nFull chapter plan:\n"
        + "\n".join(f"{k + 1}. {c['heading']}: {c.get('summary', '')}" for k, c in enumerate(chs)) + "\n"
        f"Write ONLY chapter {i + 1}: {chs[i]['heading']} - {chs[i].get('summary', '')}\n"
        f"The previous chapter ended with: {prev_tail or '(nothing, this is the start)'}\n"
        "Verified facts (use ONLY these, never invent shlokas, quotes or facts):\n"
        + "\n".join(f"- {x}" for x in idea.get("facts", [])) + "\n"
        f"Characters:\n{chars or '(none)'}\n\n"
        f"{extra}"
        f"Rules: exactly {BEATS} beats. Each beat = 50-60 spoken Hindi words (Devanagari), short punchy sentences, vivid, no filler. "
        "Mostly the Narrator; characters may speak a short first-person line when it adds drama (speaker = the character's name, with gender). "
        "End the chapter with a line that makes people want the next chapter. Respectful to all faiths.\n"
        "Each beat also gets a stock_query: 2-3 plain ENGLISH words for a free stock-photo search that matches the scene visually (e.g. 'ancient temple sunrise', 'river valley mist', 'old stone fort', 'forest path', 'sacred fire') - never names of gods, people or brands.\nEach beat gets exactly 2 image_prompts: ENGLISH, one vivid cinematic realistic 3D render each (different camera angles), "
        "dramatic lighting, no text in the image; repeat the full 'look' of any character who appears so they look the same everywhere.\n"
        'Reply ONLY JSON: {"beats": [{"speaker": "Narrator", "gender": "male", "narration": "", "stock_query": "", "image_prompts": ["", ""]}]}')
    data = ask_json(prompt, f"chapter {i + 1}", temperature=0.8, tokens=4096)
    if isinstance(data, list):             # a bare list of beats
        data = {"beats": data}
    raw = data.get("beats", []) if isinstance(data, dict) else []
    beats = [b for b in raw if isinstance(b, dict) and str(b.get("narration", "")).strip()]
    if not beats:
        raise FactoryError(f"Chapter {i + 1} ki script nahi mili")
    for b in beats:
        b["chapter"] = i
        ps = [str(p) for p in (b.get("image_prompts") or []) if str(p).strip()][:3]
        b["image_prompts"] = ps or ["ancient Indian temple at dawn, cinematic"]
    return beats


def write_script(idea: dict, ol: dict) -> list:
    beats, tail = [], ""
    for i in range(len(ol["chapters"])):
        got = None
        for attempt in (1, 2, 3):          # a chapter must not kill a 40-minute run
            try:
                got = write_chapter(idea, ol, i, tail)
                break
            except (FactoryError, AttributeError, KeyError, TypeError, ValueError) as e:
                log(f"chapter {i + 1}: try {attempt} fail: {str(e)[:100]}")
        if not got:
            raise FactoryError(f"Chapter {i + 1} 3 baar try karke bhi nahi bana")
        tail = got[-1]["narration"][-160:]
        beats += got
        log(f"chapter {i + 1}/{len(ol['chapters'])}: {len(got)} beats")
    words = sum(len(b["narration"].split()) for b in beats)
    log(f"script: {len(beats)} beats, {words} words (~{words / 2.3 / 60:.1f} min)")
    return beats


# ------------------------------------------------------------------------------ shots + chapters
_FALLBACK_Q = ["ancient temple sunrise", "river valley mist", "old stone fort", "forest path sunlight", "sacred fire flames",
               "mountain clouds", "temple lamps night", "desert dunes sunset"]


def _b_query(b: dict, alt: bool = False) -> str:
    q = str(b.get("stock_query") or "").strip()
    if not q:
        q = _FALLBACK_Q[(b.get("chapter", 0) * 3 + (1 if alt else 0)) % len(_FALLBACK_Q)]
    elif alt:
        q = q + " landscape"
    return q


def to_shots(beats: list) -> list:
    """Each beat has 2 images; split its narration (for captions) and its real audio time across them."""
    shots = []
    for b in beats:
        ps = b["image_prompts"]
        words = b["narration"].split()
        k = max(1, min(SHOTS_PER_BEAT, 3))
        per = max(1, -(-len(words) // k))
        for j in range(k):
            chunk = " ".join(words[j * per:(j + 1) * per])
            if not chunk and j:
                continue
            # AI images are the slow, rate-limited part: by default 1 new image per beat, the next shot reuses it
            # and zooms the other way (the cut still happens every ~12 s).
            new_img = j < IMAGES_PER_BEAT
            shots.append({"speaker": "Narrator", "narration": chunk, "image_prompt": ps[min(j, len(ps) - 1)],
                          "stock_query": (_b_query(b) if j == 0 else _b_query(b, alt=True)), "chapter": b["chapter"], "_beat": b,
                          "reuse_prev": not new_img})
    for sh in shots:   # equal time share of the beat for each of its shots
        b = sh["_beat"]
        sh["_dur"] = b["_dur"] / sum(1 for x in shots if x["_beat"] is b)
    return shots


def chapter_lines(beats: list, headings: list) -> str:
    """YouTube chapters (needs 0:00 first, 3+ chapters, 10s+ each)."""
    t, starts = 0.0, {}
    for b in beats:
        starts.setdefault(b["chapter"], t)
        t += b["_dur"]
    lines = [f"{fmt_time(starts[c])} {headings[c]}" for c in sorted(starts) if c < len(headings)]
    return "\n".join(lines) if len(lines) >= 3 else ""


# ------------------------------------------------------------------------------ thumbnail
def find_font() -> str | None:
    env = os.getenv("THUMB_FONT")
    if env and os.path.exists(env):
        return env
    import glob
    for pat in ("/usr/share/fonts/**/NotoSansDevanagari*Bold*.ttf", "/usr/share/fonts/**/NotoSansDevanagari*.ttf",
                "/usr/share/fonts/**/Lohit-Devanagari*.ttf", "/usr/share/fonts/**/*Devanagari*.ttf"):
        hit = sorted(glob.glob(pat, recursive=True))
        if hit:
            return hit[0]
    return None


def make_thumbnail(image: pathlib.Path, text: str, out: pathlib.Path) -> bool:
    """1280x720 JPEG: the most gripping image, darkened on the left, big Hindi text with a black outline."""
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageOps
        img = ImageOps.fit(Image.open(image).convert("RGB"), (1280, 720))
        shade = Image.new("L", (1280, 720))
        d = ImageDraw.Draw(shade)
        for x in range(1280):
            d.line([(x, 0), (x, 720)], fill=int(190 * max(0.0, 1 - x / 900)))
        img = Image.composite(Image.new("RGB", (1280, 720), (0, 0, 0)), img, shade)
        fp = find_font()
        if not fp:   # without a Devanagari font the text would be empty boxes: better no custom thumbnail than a broken one
            log("Hindi font nahi mila, thumbnail skip (Actions me fonts-noto-core lagta hai)")
            return False
        dr = ImageDraw.Draw(img)
        words = text.split() or ["रहस्य"]
        lines, cur = [], ""
        for w in words:
            if len((cur + " " + w).strip()) > 11 and cur:
                lines.append(cur)
                cur = w
            else:
                cur = (cur + " " + w).strip()
        lines.append(cur)
        size = 150 if len(lines) <= 2 else 118
        try:
            from PIL import features
            eng = ImageFont.Layout.RAQM if features.check("raqm") else ImageFont.Layout.BASIC
            font = ImageFont.truetype(fp, size, layout_engine=eng) if fp else ImageFont.load_default()
        except Exception:
            font = ImageFont.load_default()
        y = 360 - len(lines) * size * 0.62
        for ln in lines:
            dr.text((60, y), ln, font=font, fill=(255, 221, 0), stroke_width=9, stroke_fill=(0, 0, 0))
            y += size * 1.25
        img.save(out, "JPEG", quality=88)
        return out.stat().st_size < 2_000_000
    except Exception as e:
        log("thumbnail nahi bana:", e.__class__.__name__, e)
        return False


def set_thumbnail(video_id: str, thumb: pathlib.Path, token: str) -> bool:
    try:
        r = requests.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set", timeout=120,
                          params={"videoId": video_id, "uploadType": "media"},
                          headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"},
                          data=thumb.read_bytes())
        if r.status_code != 200:
            log(f"thumbnail upload nahi hua ({r.status_code}): {r.text[:200]}")
        return r.status_code == 200
    except requests.RequestException as e:
        log("thumbnail upload error:", e.__class__.__name__)
        return False


def alert(title: str, msg: str) -> None:
    try:
        from ultron_channel import notify
        notify(title, msg)
    except Exception as e:   # an alert must never break the run
        log("alert nahi gaya:", e.__class__.__name__)


# ------------------------------------------------------------------------------ main
def main() -> int:
    dry = os.getenv("DRY_RUN", "").lower() in ("1", "true", "yes")
    F.W, F.H, F.FPS = 1920, 1080, 24
    OUT.mkdir(parents=True, exist_ok=True)
    work = OUT / "work"
    work.mkdir(exist_ok=True)

    token = None
    try:
        token = F.yt_token()
    except FactoryError as e:
        if not dry:
            raise
        log("(dry run) Google token skip:", e)
    if not token and not dry:
        raise FactoryError("Upload ke liye GOOGLE_CLIENT_ID/SECRET/REFRESH_TOKEN chahiye. Ya DRY_RUN=1 se chalao.")

    idea = pick_long_idea(F.recent_titles(token), F.trending_titles(token))
    ol = write_outline(idea)
    beats = write_script(idea, ol)
    for b in beats:                       # make_voice reads these keys
        b.setdefault("speaker", "Narrator")
    why = F._safety.review({"title": ol.get("title", ""), "narration": " ".join(b["narration"] for b in beats)}, ask_json)
    if why:
        raise FactoryError("Safety check ne video roka (upload nahi hoga): " + why)
    seo = F.seo_pack(idea, {"scenes": beats, "description": ""}, long=True)
    title = (seo.get("title") if seo.get("used") else None) or ol["title"]

    voice = work / "voice.wav"
    total = F.make_voice(beats, voice)
    if total < 360:
        log(f"dhyan do: video sirf {total / 60:.1f} minute ka hai (target 8-10). LONG_CHAPTERS/LONG_BEATS badhao.")
    shots = to_shots(beats)
    images = F.make_images(shots, work)
    thumb_src = work / "thumb_src.img"
    thumb_src.write_bytes(images[0].read_bytes())
    thumb = OUT / "thumbnail.jpg"
    has_thumb = make_thumbnail(thumb_src, ol.get("thumb_text") or title, thumb)

    video = work / "video.mp4"
    F.build_video(images, shots, voice, total, video)
    final = OUT / "long.mp4"
    video.replace(final)
    for f in work.glob("*"):
        f.unlink(missing_ok=True)
    work.rmdir()

    chapters = chapter_lines(beats, [c["heading"] for c in ol["chapters"]])
    desc = (seo.get("description") if seo.get("used") else "") or f"{idea['topic']}\n\nMythobharat ko follow karein."
    if chapters:
        desc += "\n\n" + chapters
    desc += F.credits_text()
    meta = {"title": title[:95], "description": desc, "hashtags": seo.get("hashtags", ["#Mythobharat", "#Itihaas", "#Hindi"]),
            "tags": seo.get("tags", []), "topic": idea["topic"], "facts": idea.get("facts", []),
            "seconds": round(total, 1), "minutes": round(total / 60, 1), "chapters": chapters,
            "seo_keywords": seo.get("keywords", []), "thumb_text": ol.get("thumb_text", "")}
    (OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), "utf-8")
    log(f"long video tayyar: {final} ({final.stat().st_size // (1024 * 1024)} MB, {total / 60:.1f} min)")

    if dry:
        log("DRY_RUN: upload nahi kiya. 'Artifacts' me long.mp4 aur thumbnail.jpg download karke dekho.")
        return 0
    privacy = os.getenv("LONG_PRIVACY", "private")
    res = F.upload(final, meta, token, short=False, privacy=privacy)
    res["thumbnail_set"] = bool(has_thumb and set_thumbnail(res["video_id"], thumb, token))
    (OUT / "upload.json").write_text(json.dumps(res, indent=2), "utf-8")
    log(f"UPLOAD HO GAYA ({res['privacy']}): {res['url']}  thumbnail: {res['thumbnail_set']}")
    note = ("YouTube Studio me dekho aur Public dabao." if res["privacy"] != "public" else "Public ho gaya.")
    alert("ULTRON: naya lamba video tayyar", f"{meta['title']}\n{meta['minutes']} min. {note}\n{res['url']}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except FactoryError as e:
        log("FAIL:", e)
        sys.exit(1)
