"""Feature 1: tasks.md - what Ultron should do. Read on startup (and on every reply)."""
import re

import ultron_config as config

FILE = config.DATA / "tasks.md"

TEMPLATE = """# ULTRON tasks

Yahan likho Ultron ko kya karna hai. Ek line = ek kaam.
`- [ ]` matlab pending, `- [x]` matlab ho gaya.

- [ ] Roz subah Mythobharat ke liye ek viral Shorts idea batao
- [ ] Mere meetings aur important emails yaad dilao
"""

_ITEM = re.compile(r"^\s*[-*]\s*\[(?P<done>[ xX])\]\s*(?P<text>.+?)\s*$")


def ensure_file() -> None:
    if not FILE.exists():
        FILE.write_text(TEMPLATE, "utf-8")


def read_raw() -> str:
    ensure_file()
    return FILE.read_text("utf-8")


def write_raw(text: str) -> None:
    FILE.write_text(text, "utf-8")


def parse(raw: str | None = None) -> list[dict]:
    raw = read_raw() if raw is None else raw
    items = []
    for line in raw.splitlines():
        m = _ITEM.match(line)
        if m:
            items.append({"text": m.group("text"), "done": m.group("done").lower() == "x"})
    return items


def pending() -> list[str]:
    return [t["text"] for t in parse() if not t["done"]]


def as_prompt() -> str:
    p = pending()
    return "\n".join(f"- {t}" for t in p) if p else "(koi pending task nahi)"
