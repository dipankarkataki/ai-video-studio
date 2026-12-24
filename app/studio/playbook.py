"""The channel playbook: the studio's long-term memory of what works for THIS channel's audience.

workspace/playbook/<channel id or "general">.json  →  {"lessons": [...], "updated": ts}
A lesson: {id, area, lesson, evidence, confidence (0-1), source, at, active, pinned?, superseded_by?, merged?}
  source: "youtube" (the analyst) | "inspector" | "creator" (you) | "fix" (applied with Fix) | "review"
  pinned: your own rules, Fix rules and the inspector's picture guardrails - always in the prompt.

Memory is managed, not just appended to:
- near-duplicates are merged when added (plain wording overlap) - the newer wording wins, confidence combines;
- the analyst (in the analysis call it already makes) says which old lessons a new one REPLACES: the old one is kept,
  switched off and marked superseded (auditable, reversible) - so the playbook never fills with paraphrases;
- what reaches the AI is chosen by code (selection()): pinned lessons first, then at most PER_AREA per area by
  confidence and freshness, within MAX_PROMPT - nothing is dropped silently: left-out lessons and why are reported.
Every AI step reads the selection through _channel_brief().
"""
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from app.core.config import ROOT

DIR = ROOT / "workspace" / "playbook"
AREAS = ("hook", "pacing", "structure", "topic", "title", "thumbnail", "visuals", "voice", "length", "audience")
PINNED_SOURCES = ("creator", "fix", "inspector")   # your rules, Fix rules, picture guardrails (each defect = a paid redraw)
# what holds for one video shape only; a lesson about the topic, voice, hook or look holds for both
FORMAT_BOUND = ("length", "pacing", "structure", "thumbnail")
MAX_LESSONS = 80          # stored per channel (superseded/switched-off ones are dropped first)
MAX_PROMPT = 20           # lessons sent to the AI per step
MAX_PINNED = 12           # of which pinned
PER_AREA = 2              # learned lessons per area (one area can't crowd out the others)
HALF_LIFE_DAYS = 60       # an older lesson counts half as much after this long (fresh evidence wins)
SAME = 0.8                # word overlap at which two lessons are the same lesson
_lock = threading.Lock()
_STOP = set("the a an and or to of in on at for with every all must be is are by from into that this than as it its "
            "their our your video videos script scripts writers writer should".split())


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
    tmp = _file(cid).with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_file(cid))


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP and len(w) > 2}


def overlap(a: str, b: str) -> float:
    """Share of the shorter lesson's key words found in the other (1.0 = one says everything the other says)."""
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / max(1, min(len(wa), len(wb)))


def _live(x: dict) -> bool:
    return x.get("active", True) and not x.get("superseded_by")


def _keep(lessons: List[dict]) -> List[dict]:
    """Cap the stored lessons: live and pinned ones stay; superseded/switched-off ones go first."""
    rank = sorted(lessons, key=lambda x: (not is_pinned(x), not _live(x), -x.get("confidence", 0)))
    return rank[:MAX_LESSONS]


def add(cid: Optional[str], area: str, lesson: str, evidence: str = "", confidence: float = 0.6,
        source: str = "creator", replaces: Iterable[str] = (), shape: Optional[str] = None) -> dict:
    """Add a lesson. The same lesson again (or a near-duplicate) strengthens the existing one; `replaces` names
    older lessons this one supersedes (they are switched off and kept for the record).
    `shape`: "vertical" / "horizontal" when learned from videos of that shape, "both", or None."""
    lesson = " ".join(str(lesson).split())[:400]
    if not lesson:
        raise ValueError("Empty lesson")
    area = area if area in AREAS else "structure"
    with _lock:
        data = load(cid)
        live = [x for x in data["lessons"] if _live(x) and x["area"] == area]
        same = next((x for x in live if x["lesson"].lower() == lesson.lower()), None) or \
            next((x for x in live if overlap(x["lesson"], lesson) >= SAME), None)
        now = time.time()
        if same:
            if shape and shape_of(same) not in (None, shape):
                same["shape"] = "both"                        # seen in both shapes: it holds for both
            elif shape and not same.get("shape") and shape_of(same) == shape:
                same["shape"] = shape
            if same["lesson"].lower() != lesson.lower():
                same.setdefault("merged", []).append(same["lesson"])
                same["merged"] = same["merged"][-5:]
                same["lesson"] = lesson                       # the newer wording wins
            same["confidence"] = round(min(1.0, max(same["confidence"], confidence) + 0.05), 2)
            same["evidence"] = (evidence or same["evidence"])[:600]
            same["at"] = now
            if source in PINNED_SOURCES:
                same["pinned"], same["source"] = True, source
            item = same
        else:
            item = {"id": uuid.uuid4().hex[:10], "area": area, "lesson": lesson, "evidence": evidence[:600],
                    "confidence": round(min(1.0, max(0.0, confidence)), 2), "source": source, "at": now,
                    "active": True, **({"shape": shape} if shape else {})}
            if source in PINNED_SOURCES:
                item["pinned"] = True
            data["lessons"].append(item)
        for old in data["lessons"]:
            if old["id"] in set(replaces) and old["id"] != item["id"] and not is_pinned(old):
                old["superseded_by"], old["superseded_at"] = item["id"], now
        data["lessons"] = _keep(data["lessons"])
        _save(cid, data)
    return item


def promote_trial(cid: str, lid: str, area: str, lesson: str, evidence: str, *, shape: str) -> Optional[dict]:
    with _lock:
        data = load(cid)
        if any(x["id"] == lid or (_live(x) and overlap(x["lesson"], lesson) >= SAME) for x in data["lessons"]):
            return None
        item = {"id": lid, "area": area, "lesson": lesson, "evidence": evidence, "confidence": 0.65,
                "source": "autonomy_trial", "active": True, "at": time.time(), "shape": shape}
        data["lessons"] = _keep([*data["lessons"], item])
        if item not in data["lessons"]:
            return None
        _save(cid, data)
        return item


def rollback_trial(cid: str, before: dict) -> bool:
    with _lock:
        data = load(cid)
        item = next((x for x in data["lessons"] if x["id"] == before["id"]), None)
        if item != before:
            return False
        item["active"] = False
        _save(cid, data)
        return True


def trial_exposures(cid: Optional[str], prompt: str) -> list:
    return [x["id"] for x in load(cid)["lessons"] if x.get("source") == "autonomy_trial" and _live(x)
            and f"- [{x['area']}] {x['lesson']}" in prompt.splitlines()]


def consolidate(cid: Optional[str], groups: Iterable[dict]) -> int:
    """Retire lessons that repeat another existing lesson: groups = [{"keep": id, "retire": [ids]}] (named by the
    growth analysis, in the call it already makes). Only live lessons of the same playbook, never a pinned rule;
    a retired lesson is kept for the record and comes back if switched on again. Returns how many were retired."""
    n = 0
    for scope in ([cid, None] if cid else [None]):     # a channel's analysis also sees the studio-wide lessons
        with _lock:
            data = load(scope)
            live = {x["id"]: x for x in data["lessons"] if _live(x)}
            now = time.time()
            for g in groups or []:
                keep = live.get(str(g.get("keep") or ""))
                if not keep:
                    continue
                for rid in g.get("retire") or []:
                    old = live.get(str(rid))
                    if old and old is not keep and not is_pinned(old):
                        if shape_of(old) != shape_of(keep):
                            keep["shape"] = "both"
                        old["superseded_by"], old["superseded_at"] = keep["id"], now
                        keep["confidence"] = round(min(1.0, max(keep["confidence"], old["confidence"]) + 0.02), 2)
                        live.pop(old["id"])
                        n += 1
            _save(scope, data)
    return n


def update(cid: Optional[str], lid: str, **changes) -> dict:
    with _lock:
        data = load(cid)
        item = next((x for x in data["lessons"] if x["id"] == lid), None)
        if not item:
            raise KeyError(lid)
        for k in ("lesson", "area", "active", "confidence", "pinned"):
            if k in changes and changes[k] is not None:
                item[k] = changes[k]
        if changes.get("active"):                       # switched back on by the creator: no longer superseded
            item.pop("superseded_by", None)
        _save(cid, data)
    return item


def remove(cid: Optional[str], lid: str) -> None:
    with _lock:
        data = load(cid)
        data["lessons"] = [x for x in data["lessons"] if x["id"] != lid]
        for x in data["lessons"]:                       # lessons it had replaced come back
            if x.get("superseded_by") == lid:
                x.pop("superseded_by", None)
        _save(cid, data)


def active(cid: Optional[str], limit: int = 15) -> List[dict]:
    """This channel's live lessons, plus studio-wide ones (picture rules learned on any channel), best first."""
    own = [x for x in load(cid)["lessons"] if _live(x)]
    general = [{**x, "studio": True} for x in load(None)["lessons"] if _live(x)] if cid else []
    return sorted(own + general, key=lambda x: (not is_pinned(x), -_score(x)))[:limit]


def is_pinned(x: dict) -> bool:
    return bool(x.get("pinned")) or x.get("source") in PINNED_SOURCES


def _score(x: dict, now: Optional[float] = None) -> float:
    age_days = max(0.0, ((now or time.time()) - x.get("at", 0)) / 86400)
    return x.get("confidence", 0.5) * 0.5 ** (age_days / HALF_LIFE_DAYS)


def shape_of(x: dict) -> Optional[str]:
    """The only video shape a lesson is for, or None for both. A lesson learned from YouTube before shapes were kept
    apart came from horizontal videos: its advice on length, pacing, structure or thumbnails stays with those."""
    if is_pinned(x) or x.get("shape") == "both":
        return None
    if x.get("shape"):
        return x["shape"]
    return "horizontal" if x.get("source") == "youtube" and x.get("area") in FORMAT_BOUND else None


def selection(cid: Optional[str], shape: Optional[str] = None) -> Dict[str, List[dict]]:
    """Which lessons the AI gets for a video of this shape, and which are left out and why (shown on the Grow page)."""
    pool = active(cid, 10_000)
    other = [x for x in pool if shape and shape_of(x) not in (None, shape)]
    pool = [x for x in pool if x not in other]
    pinned = [x for x in pool if is_pinned(x)]
    learned = sorted((x for x in pool if not is_pinned(x)), key=lambda x: -_score(x))
    used, out, per = list(pinned[:MAX_PINNED]), [], {}
    out += [{**x, "why": f"over the {MAX_PINNED} always-used rules"} for x in pinned[MAX_PINNED:]]
    out += [{**x, "why": f"learned from {shape_of(x)} videos, not used for {shape} ones"} for x in other]
    for x in learned:          # studio-wide rules (e.g. the inspector's picture rules) have their own budget
        slot = (bool(x.get("studio")), x["area"])
        if per.get(slot, 0) >= PER_AREA:
            out.append({**x, "why": f"{PER_AREA} stronger {'studio-wide ' if slot[0] else ''}'{x['area']}' lessons are used"})
        elif len(used) >= MAX_PROMPT:
            out.append({**x, "why": f"the prompt holds {MAX_PROMPT} lessons"})
        else:
            used.append(x)
            per[slot] = per.get(slot, 0) + 1
    return {"used": used, "left_out": out}


def for_prompt(cid: Optional[str], shape: Optional[str] = None) -> str:
    items = selection(cid, shape)["used"]
    if not items:
        return ""
    return ("LESSONS LEARNED FROM THIS CHANNEL'S PAST VIDEOS (apply them; [rule] = the creator's own rule):\n"
            + "\n".join(f"- [{x['area']}]{' [rule]' if is_pinned(x) else ''} {x['lesson']}" for x in items))
