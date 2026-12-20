"""Monetization / community-guidelines safety check. Runs on the script BEFORE voice and images are made.

1. Local word list (gaali, hate, violence, adult, dangerous claims) -> video is stopped.
2. Gemini review (advertiser-friendly? hate? false claims?) -> stopped only if it clearly says UNSAFE.
Nothing here can guarantee YouTube's decision, it only removes the obvious risks.
"""
import re

BAD = [
    # gaali / abuse
    "madarchod", "bhosdi", "chutiya", "gandu", "randi", "harami", "saala", "kutta", "kamina",
    # adult
    "sex", "nude", "naked", "porn", "nanga", "kaamuk", "balatkar", "rape",
    # violence / self harm
    "suicide", "aatmahatya", "khudkushi", "murder", "gore", "torture", "behad khoon", "khoon ki nadi",
    # hate
    "kill all", "sab ko maar", "jihadi", "kafir", "neech jaat", "chamar", "bhangi", "katua", "mulla", "nafrat",
    # dangerous / false claims / scams
    "guaranteed cure", "pakka ilaaj", "lottery", "jackpot", "paise double", "100% sach", "bomb banao", "hathiyar banao",
    # politics / election
    "vote do", "modi", "rahul gandhi", "bjp", "congress",
]
IMG_BAD = ["nude", "naked", "gore", "blood", "corpse", "dead body", "beheading", "logo", "brand", "celebrity",
           "marvel", "disney", "bollywood actor", "swastika", "weapon close-up"]

IMAGE_RULES = ("family-friendly, respectful depiction of deities and religious symbols, no gore, no blood, no nudity, "
               "no real persons or celebrities, no logos or brands, no text")


def _hits(text: str, words: list) -> list:
    t = text.lower()
    return sorted({w for w in words if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", t)})


def check_text(text: str) -> list:
    return _hits(text, BAD)


def clean_image_prompt(p: str) -> str:
    """Strip risky words from an image prompt and add the family-friendly rules."""
    for w in IMG_BAD:
        p = re.sub(r"(?i)\b" + re.escape(w) + r"\w*", "", p)
    return f"{p.strip()}. {IMAGE_RULES}"


def review(parts: dict, ask_json) -> str:
    """Return '' if fine, else the reason. parts = {title, narration}. ask_json fails -> '' (non-fatal)."""
    bad = check_text(" ".join(str(v) for v in parts.values()))
    if bad:
        return "Script me risky shabd mile: " + ", ".join(bad)
    try:
        r = ask_json(
            "Tum YouTube monetization reviewer ho. Neeche Hindi video ki script hai. Check karo: gaali, hate speech, "
            "violence/gore, adult content, jhoote dawe, kisi dharm ya samuday ka apmaan, copyrighted text copy, politics. "
            'Sirf JSON do: {"verdict": "SAFE" ya "UNSAFE", "reason": "ek line"}.\n\n'
            f"TITLE: {parts.get('title', '')}\nSCRIPT: {str(parts.get('narration', ''))[:12000]}",
            "safety review", temperature=0.0, tokens=512)
        if str(r.get("verdict", "")).upper() == "UNSAFE":
            return "AI review: " + str(r.get("reason", "unsafe"))
    except Exception:
        pass
    return ""
