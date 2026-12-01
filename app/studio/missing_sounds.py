"""Sound effects that weren't found, across every video - so each is solved once, not once per video.

- listing(): every missing effect, grouped by what was asked for, with the videos and scenes that need it.
- find_similar(): tries a similar sound for them in ONE matching call (the library grows as other videos find
  sounds, so a stand-in is often already there); only what's still missing is searched online, with the broader
  words (the exact search already failed). A found sound is applied to every video that needs it.
- use_file(): your own recording for one effect, kept in the library and applied the same way.
Approved videos are left alone (re-open one to change it); a video whose final cut uses old sounds is marked
out of date, so Re-make picks the new ones up.
"""
from pathlib import Path
from typing import Callable, Dict, List, Optional

from app.media import sfx
from app.studio import storage

LIVE = lambda d: d.get("stage") != "done" and not d.get("cleaned")   # noqa: E731 - approved videos stay as they are


def _norm(s: str) -> str:
    return " ".join((s or "").lower().split())


def _projects() -> List[dict]:
    out = []
    for p in storage.list_projects():
        try:
            d = storage.load(p["slug"])
        except (FileNotFoundError, ValueError):
            continue
        if LIVE(d) and d.get("script"):
            out.append(d)
    return out


def _missing_beats(d: dict):
    for sc in d["script"].get("scenes", []):
        for b in sc.get("beats") or []:
            if b.get("kind") == "sfx" and (b.get("sound_en") or "").strip() and (b.get("resolved") or {}).get("missing"):
                yield sc, b


def listing() -> List[dict]:
    """[{sound, videos: [{slug, title, scenes}], uses}] - most-needed first."""
    groups: Dict[str, dict] = {}
    for d in _projects():
        for sc, b in _missing_beats(d):
            g = groups.setdefault(_norm(b["sound_en"]), {"sound": " ".join(b["sound_en"].split()), "videos": {}, "uses": 0})
            v = g["videos"].setdefault(d["slug"], {"slug": d["slug"], "title": d["script"].get("title_hi") or d.get("topic"),
                                                   "scenes": []})
            if sc["id"] not in v["scenes"]:
                v["scenes"].append(sc["id"])
            g["uses"] += 1
    rows = [{**g, "videos": list(g["videos"].values())} for g in groups.values()]
    return sorted(rows, key=lambda r: (-r["uses"], r["sound"]))


def apply(found: Dict[str, Optional[dict]]) -> int:
    """Put found sounds on every missing beat that asked for them. Returns how many beats were filled."""
    want = {_norm(k): v for k, v in found.items() if v}
    if not want:
        return 0
    filled = 0
    for d in _projects():
        n = [0]

        def fn(x, n=n):
            if not LIVE(x):
                return
            for _sc, b in _missing_beats(x):
                e = want.get(_norm(b["sound_en"]))
                if e:
                    b["resolved"] = e
                    n[0] += 1
            if n[0] and x.get("final"):
                x["final"]["stale"] = True      # the finished cut doesn't have them yet: Re-make adds them
        storage.update(d["slug"], fn)
        if n[0]:
            storage.log(d["slug"], f"Sound effects filled from the missing-sounds list: {n[0]}")
            filled += n[0]
    return filled


def find_similar(sounds: Optional[List[str]] = None, say: Callable[[str], None] = lambda s: None) -> str:
    """Try a similar sound for these missing effects (all of them when none are named)."""
    rows = listing()
    asked = {_norm(s) for s in sounds or []}
    todo = [r["sound"] for r in rows if not asked or _norm(r["sound"]) in asked]
    if not todo:
        return "Nothing is missing"
    say(f"Looking for similar sounds for {len(todo)} effect{'s' if len(todo) > 1 else ''}…")
    found = sfx.resolve_many(todo, log=say, similar_first=True)
    ok = [s for s in todo if found.get(s)]
    filled = apply(found)
    still = len(todo) - len(ok)
    return (f"Found {len(ok)} of {len(todo)} - used in {filled} place{'s' if filled != 1 else ''}"
            + (f"; {still} still need{'s' if still == 1 else ''} your own recording" if still else ""))


def use_file(sound: str, path: Path) -> int:
    """Your own recording (already saved in the sound-effects library) for one missing effect."""
    entry = {"path": str(path), "licence": "your own", "source": "your library", "title": path.name,
             "credit": "", "similar": False, "heard": sound}
    return apply({sound: entry})
