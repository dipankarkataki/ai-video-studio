"""The variation guard: is this script a copy of the channel's own recent videos?

YouTube does not monetise mass-produced, template-like videos (the same narrated story with only superficial
changes). The guard compares a new script with the same channel's latest videos - local text comparison, no AI call,
no cost - and tells the creator when the opening, the wording or the shape repeats too much.
"""
import re
from typing import Dict, List, Optional

from app.studio import storage

RECENT = 8                  # how many of the channel's latest videos to compare with
OPENING_WORDS = 45          # the opening is where "same video again" is felt first
_CACHE: Dict[tuple, list] = {}


def _words(text: str) -> List[str]:
    return re.findall(r"[\wऀ-ॿ]+", (text or "").lower())


def _grams(words: List[str], n: int = 4) -> set:
    return {tuple(words[i:i + n]) for i in range(max(0, len(words) - n + 1))}


def _overlap(a: set, b: set) -> float:
    """Share of the smaller set that also appears in the other (0-1)."""
    return len(a & b) / max(1, min(len(a), len(b)))


def _text(script: dict) -> List[str]:
    return _words(" ".join(sc.get("narration_hi") or "" for sc in script.get("scenes", [])))


def _shape(script: dict) -> tuple:
    sc = script.get("scenes", [])
    sfx = sum(1 for s in sc for b in s.get("beats") or [] if b.get("kind") == "sfx")
    first = (sc[0].get("beats") or [{}])[0].get("kind") if sc else None
    return len(sc), sfx, first


def _recent(d: dict) -> List[dict]:
    """The same channel's other videos that have a script, newest first."""
    cid = (d.get("settings") or {}).get("channel_id") or ""
    out = []
    for p in storage.list_projects():
        if p["slug"] == d["slug"] or p.get("part_of") == d["slug"] or d.get("part_of") == p["slug"]:
            continue
        try:
            o = storage.load(p["slug"])
        except (FileNotFoundError, ValueError):
            continue
        if (o.get("script") or {}).get("scenes") and ((o.get("settings") or {}).get("channel_id") or "") == cid:
            out.append(o)
        if len(out) >= RECENT:
            break
    return out


def check(d: dict) -> List[dict]:
    """[{level, title, detail}] - empty when the script is clearly its own."""
    script = d.get("script") or {}
    if not script.get("scenes"):
        return []
    key = (d["slug"], d.get("script_version"))
    if key in _CACHE:
        return _CACHE[key]
    mine, my_open = _text(script), _words(" ".join((script["scenes"][0].get("narration_hi") or "").split()[:OPENING_WORDS]))
    my_grams, my_open_grams, my_shape = _grams(mine), _grams(my_open, 3), _shape(script)
    same_open, same_text, same_shape = [], [], []
    for o in _recent(d):
        osc = o["script"]
        title = osc.get("title_hi") or o.get("topic") or o["slug"]
        o_open = _words(" ".join((osc["scenes"][0].get("narration_hi") or "").split()[:OPENING_WORDS]))
        if len(my_open_grams) >= 3 and _overlap(my_open_grams, _grams(o_open, 3)) >= 0.5:
            same_open.append(title)
        if len(my_grams) >= 20 and _overlap(my_grams, _grams(_text(osc))) >= 0.25:
            same_text.append(title)
        if _shape(osc) == my_shape and my_shape[0] >= 4:
            same_shape.append(title)
    tips = []
    if same_text:
        tips.append({"level": "warn", "title": "This script repeats a lot of wording from your earlier videos",
                     "detail": "YouTube does not pay for template-like videos with only small changes. Overlaps with: "
                               + "; ".join(same_text[:3]) + ". Ask for a revision with a different structure and fresh wording.",
                     "key": "variation-text"})
    if same_open:
        tips.append({"level": "warn", "title": "The opening is almost the same as an earlier video",
                     "detail": "Opens like: " + "; ".join(same_open[:3]) + ". Viewers who watch your channel notice the "
                     "same opening - start from a different sound, fact or question.", "key": "variation-open"})
    if len(same_shape) >= 3:
        tips.append({"level": "info", "title": f"{len(same_shape)} of your recent videos have the same shape",
                     "detail": "Same number of scenes, sound effects and the same kind of first beat. A different "
                     "structure (a twist earlier, a different ending) keeps the channel fresh.",
                     "key": "variation-shape"})
    if len(_CACHE) > 200:
        _CACHE.clear()
    _CACHE[key] = tips
    return tips


def revision_request(tips: List[dict]) -> Optional[str]:
    if not tips:
        return None
    return ("Make this script clearly different from the channel's earlier videos: " + " ".join(t["detail"] for t in tips)
            + " Keep the facts and the story; change the structure, the opening and the wording.")[:1500]
