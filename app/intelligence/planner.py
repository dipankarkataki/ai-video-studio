"""Content calendar (T30): what you plan to publish and when. Yours to edit; nothing is made or bought from it.

workspace/calendar/<channel id or "general">.json → {"entries": [{id, date, title, genre, minutes, note, idea_id, slug}]}
The status is read from the linked video each time, so it can't go stale. Suggestions come from the stories already
found, in score order, and are added only when you ask. Counted in code; no AI.
"""
import datetime
import json
import re
import threading
import uuid
from pathlib import Path
from typing import List, Optional

from app.core.config import ROOT
from app.intelligence import topics
from app.studio import ideas, storage

DIR = ROOT / "workspace" / "calendar"
MAX_ENTRIES = 200
FIELDS = ("date", "title", "genre", "minutes", "note", "idea_id", "slug")
_lock = threading.Lock()


def _file(cid: Optional[str]) -> Path:
    key = cid if cid and re.fullmatch(r"[a-z0-9]{6,20}", cid) else "general"
    return DIR / f"{key}.json"


def _load(cid: Optional[str]) -> List[dict]:
    try:
        return json.loads(_file(cid).read_text(encoding="utf-8"))["entries"]
    except (FileNotFoundError, ValueError, KeyError):
        return []


def _save(cid: Optional[str], rows: List[dict]) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = _file(cid).with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps({"entries": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_file(cid))


def _clean(changes: dict) -> dict:
    """The known fields, checked. ValueError says what is wrong."""
    out = {k: v for k, v in changes.items() if k in FIELDS and v is not None}
    if "date" in out:
        try:
            out["date"] = datetime.date.fromisoformat(str(out["date"])).isoformat()
        except ValueError:
            raise ValueError("The date must look like 2026-12-31.")
    if "title" in out:
        out["title"] = " ".join(str(out["title"]).split())[:200]
        if not out["title"]:
            raise ValueError("Give it a title.")
    if "note" in out:
        out["note"] = str(out["note"]).strip()[:600]
    if "minutes" in out:
        out["minutes"] = float(out["minutes"])
        if not 0.5 <= out["minutes"] <= 120:
            raise ValueError("Length must be between half a minute and two hours.")
    if out.get("slug") and not (storage.project_dir(out["slug"]) / "project.json").exists():
        raise ValueError("There is no such video.")
    return out


def add(cid: Optional[str], entry: dict) -> dict:
    item = _clean(entry)
    if "date" not in item or "title" not in item:
        raise ValueError("A plan needs a date and a title.")
    item["id"] = uuid.uuid4().hex[:10]
    with _lock:
        rows = _load(cid)
        if len(rows) >= MAX_ENTRIES:
            raise ValueError(f"The calendar holds {MAX_ENTRIES} entries; remove old ones first.")
        _save(cid, rows + [item])
    return item


def update(cid: Optional[str], eid: str, changes: dict) -> dict:
    clean = _clean(changes)
    with _lock:
        rows = _load(cid)
        item = next((x for x in rows if x["id"] == eid), None)
        if not item:
            raise KeyError(eid)
        item.update(clean)
        _save(cid, rows)
    return item


def remove(cid: Optional[str], eid: str) -> None:
    with _lock:
        rows = _load(cid)
        if not any(x["id"] == eid for x in rows):
            raise KeyError(eid)
        _save(cid, [x for x in rows if x["id"] != eid])


def _status(entry: dict, today: datetime.date) -> str:
    slug = entry.get("slug")
    if slug and (storage.project_dir(slug) / "project.json").exists():
        d = storage.load(slug)
        if d.get("youtube_id"):
            return "published"
        state = "ready" if d.get("stage") == "done" else "making"
    else:
        state = "planned"
    return "late" if entry["date"] < today.isoformat() else state


def view(cid: Optional[str], today: Optional[datetime.date] = None) -> List[dict]:
    today = today or datetime.date.today()
    return [{**e, "status": _status(e, today)} for e in sorted(_load(cid), key=lambda x: (x["date"], x["title"]))]


def suggest(cid: Optional[str], count: int = 4, every_days: int = 7, today: Optional[datetime.date] = None) -> List[dict]:
    """Put the best-scoring stories not yet planned on free dates. Returns what was added."""
    today = today or datetime.date.today()
    rows = _load(cid)
    planned = {x.get("idea_id") for x in rows} | {x["title"].lower() for x in rows}
    taken = {x["date"] for x in rows}
    found = [i for i in topics.scored(ideas.load(cid).get("ideas") or [], cid)
             if i.get("id") not in planned and i.get("title_hi") and i["title_hi"].lower() not in planned]
    out, day = [], today
    for idea in found[:max(0, min(count, 12))]:
        day += datetime.timedelta(days=every_days)
        while day.isoformat() in taken:
            day += datetime.timedelta(days=1)
        got = idea["opportunity"]["score"]
        out.append(add(cid, {"date": day.isoformat(), "title": idea["title_hi"], "genre": idea.get("genre"), "idea_id": idea.get("id"),
                             "note": f"suggested: opportunity {got}/100" if got is not None else "suggested: not scored"}))
    return out
