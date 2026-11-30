"""The channel playbook: lessons the studio learns about what works for THIS channel's audience.

workspace/playbook/<channel id or "general">.json  →  {"lessons": [...], "updated": ts}
A lesson: {id, area (hook|pacing|topic|title|thumbnail|visuals|voice|length|structure), lesson, evidence,
confidence (0-1), source ("youtube" | "inspector" | "creator" | "review"), at, active}.

The Analyst agent writes lessons from YouTube analytics; the picture inspector adds recurring picture problems; the
creator can add, edit or switch off any lesson. Every AI step reads the active lessons through _channel_brief().
"""
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import List, Optional

from app.core.config import ROOT

DIR = ROOT / "workspace" / "playbook"
AREAS = ("hook", "pacing", "structure", "topic", "title", "thumbnail", "visuals", "voice", "length", "audience")
_lock = threading.Lock()


def _file(cid: Optional[str]) -> Path:
    key = cid if cid and re.fullmatch(r"[a-z0-9]{6,20}", cid) else "general"
    return DIR / f"{key}.json"


def load(cid: Optional[str]) -> dict:
    f = _file(cid)
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {"lessons": [], "updated": 0}


def _save(cid: Optional[str], data: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    data["updated"] = time.time()
    tmp = _file(cid).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_file(cid))


def add(cid: Optional[str], area: str, lesson: str, evidence: str = "", confidence: float = 0.6,
        source: str = "creator") -> dict:
    """Add a lesson, or strengthen an existing one that says the same thing."""
    lesson = " ".join(str(lesson).split())[:400]
    if not lesson:
        raise ValueError("Empty lesson")
    area = area if area in AREAS else "structure"
    with _lock:
        data = load(cid)
        same = next((x for x in data["lessons"] if x["lesson"].lower() == lesson.lower()), None)
        if same:
            same["confidence"] = round(min(1.0, max(same["confidence"], confidence) + 0.05), 2)
            same["evidence"] = (evidence or same["evidence"])[:600]
            same["at"] = time.time()
            item = same
        else:
            item = {"id": uuid.uuid4().hex[:10], "area": area, "lesson": lesson, "evidence": evidence[:600],
                    "confidence": round(min(1.0, max(0.0, confidence)), 2), "source": source, "at": time.time(),
                    "active": True}
            data["lessons"].append(item)
        data["lessons"] = sorted(data["lessons"], key=lambda x: -x["confidence"])[:80]
        _save(cid, data)
    return item


def update(cid: Optional[str], lid: str, **changes) -> dict:
    with _lock:
        data = load(cid)
        item = next((x for x in data["lessons"] if x["id"] == lid), None)
        if not item:
            raise KeyError(lid)
        for k in ("lesson", "area", "active", "confidence"):
            if k in changes and changes[k] is not None:
                item[k] = changes[k]
        _save(cid, data)
    return item


def remove(cid: Optional[str], lid: str) -> None:
    with _lock:
        data = load(cid)
        data["lessons"] = [x for x in data["lessons"] if x["id"] != lid]
        _save(cid, data)


def active(cid: Optional[str], limit: int = 15) -> List[dict]:
    """This channel's active lessons, plus studio-wide ones (picture rules learned on any channel)."""
    own = [x for x in load(cid)["lessons"] if x.get("active", True)]
    general = [x for x in load(None)["lessons"] if x.get("active", True)] if cid else []
    return sorted(own + general, key=lambda x: -x["confidence"])[:limit]


def for_prompt(cid: Optional[str]) -> str:
    items = active(cid)
    if not items:
        return ""
    return ("LESSONS LEARNED FROM THIS CHANNEL'S PAST VIDEOS (apply them):\n"
            + "\n".join(f"- [{x['area']}] {x['lesson']}" for x in items))
