"""Feature 6: memory.json - facts about the boss, injected into every reply."""
import json
import re
import threading
from datetime import datetime

import ultron_config as config

FILE = config.DATA / "memory.json"
_lock = threading.Lock()
MAX_FACTS = 200


def _load() -> list:
    try:
        data = json.loads(FILE.read_text("utf-8"))
        return data.get("facts", []) if isinstance(data, dict) else []
    except (OSError, ValueError):
        return []


def _save(facts: list) -> None:
    FILE.write_text(json.dumps({"facts": facts}, ensure_ascii=False, indent=2), "utf-8")


def list_facts() -> list:
    with _lock:
        return _load()


def add_fact(text: str) -> dict:
    text = " ".join(text.split()).strip(" .,-:")
    if not text:
        return {"saved": False, "error": "empty"}
    with _lock:
        facts = _load()
        if any(f["text"].lower() == text.lower() for f in facts):
            return {"saved": True, "text": text, "duplicate": True}
        facts.append({"text": text, "added": datetime.now().strftime("%Y-%m-%d %H:%M")})
        _save(facts[-MAX_FACTS:])
    return {"saved": True, "text": text}


def forget(query: str) -> dict:
    q = query.lower().strip()
    with _lock:
        facts = _load()
        keep = [f for f in facts if q not in f["text"].lower()]
        removed = len(facts) - len(keep)
        if removed:
            _save(keep)
    return {"removed": removed}


def delete_index(i: int) -> bool:
    with _lock:
        facts = _load()
        if 0 <= i < len(facts):
            facts.pop(i)
            _save(facts)
            return True
    return False


def as_prompt() -> str:
    facts = list_facts()
    if not facts:
        return "(abhi kuch yaad nahi)"
    return "\n".join(f"- {f['text']}" for f in facts)


# "yaad rakhna ..." fast path (Roman or Devanagari). Gemini also has a tool for this,
# but this works even if the model forgets to call it.
_REMEMBER = re.compile(
    r"^\s*(?:(?:hey|hi|हे)\s+)?(?:ultron\s*,?\s*)?"
    r"(?:yaad\s+rakh(?:na|o)?|याद\s+रख(?:ना|ो)?|remember)(?=[\s,:\-]|$)"
    r"(?:\s+(?:ki|कि|that))?[\s,:\-]*(?P<fact>.+)$",
    re.IGNORECASE | re.DOTALL,
)


def match_remember(text: str):
    m = _REMEMBER.match(text or "")
    return m.group("fact").strip() if m and m.group("fact").strip() else None
