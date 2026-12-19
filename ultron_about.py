"""About-me note: everything Ultron should know about the boss. Used in every reply.
Sources (both are merged): env var ABOUT_ME (private, survives Render restarts) and about_me.md (editable in Settings).
"""
import os

import ultron_config as config

FILE = config.DATA / "about_me.md"
MAX_CHARS = 6000

TEMPLATE = """# Mere baare mein (Ultron ke liye)

Yahan apne baare mein sab likho. Ultron har jawab mein ise dhyan mein rakhega.
Ek line = ek baat. Jo likhoge wahi jaanega, kuch nahi likhoge to andaza nahi lagayega.

- Naam:
- Umar / sheher / gaon:
- Kaam / job:
- Family (bhai, behen, etc.):
- Pasand (khana, gaane, hobbies):
- Channel Mythobharat (topic, kaisi videos):
- Goals (is saal kya karna hai):
- Roz ka schedule:
- Ultron ko kaise baat karni hai:
"""


def ensure_file() -> None:
    if not FILE.exists():
        FILE.write_text(TEMPLATE, "utf-8")


def read_raw() -> str:
    ensure_file()
    return FILE.read_text("utf-8")


def write_raw(text: str) -> None:
    FILE.write_text(text[:20000], "utf-8")


def as_prompt() -> str:
    parts = []
    env = (os.getenv("ABOUT_ME") or "").strip()
    if env:
        parts.append(env)
    try:
        raw = read_raw()
    except OSError:
        raw = ""
    # Skip the untouched template: keep only lines where the boss actually wrote something.
    lines = [ln for ln in raw.splitlines()
             if ln.strip() and not ln.lstrip().startswith("#") and not ln.rstrip().endswith(":")
             and ln.strip() != "-" and "Yahan apne baare mein" not in ln and "Ek line = ek baat" not in ln]
    if lines:
        parts.append("\n".join(lines))
    text = "\n".join(parts).strip()
    return text[:MAX_CHARS] if text else "(abhi kuch likha nahi)"
