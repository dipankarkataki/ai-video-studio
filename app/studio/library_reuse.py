"""Reuse before you generate: look in the library of finished work first, and use something only if it really fits.

Pictures (the costly asset): before a video's pictures are drawn, each shot that shows no people (a place, an object, an
establishing view) is compared with the shots of your other videos whose pictures you approved. A picture is reused only
when ALL of these hold - the same visual style, the same kind of story, the description of the shot and of its setting are
very close, nobody is in the picture, the picture passed the inspector, and the file still exists. Anything less is drawn
new. It is plain text comparison: no AI call, no cost, and the picture memory's exact-request reuse still applies on top.

Sounds and music are already reuse-first: sound effects and background sounds are picked from your library before anything
is searched for, and the studio never generates music (it uses the file you chose). Voice lines are reused when the very
same text is spoken in the very same voice (see pipeline/voice.py).

A reused picture says where it came from (qa.reused_from), so you can redraw it with one click if it doesn't fit.
"""
import re
from typing import List, Optional, Set, Tuple

from app.core import logs
from app.media import frame
from app.studio import storage

log = logs.get("library")
PROMPT_MIN = 0.65          # how alike the shot descriptions must be (share of shared content words)
SETTING_MIN = 0.6          # and the places they are set in
USED_STAGES = ("test_video", "clips", "review", "done")     # the creator has approved the pictures of these videos
_STOP = set("with that this from have were their there into over under about while which where when then them they "
            "very more some each just like also than such only both same other onto upon being been your what".split())


def _tokens(text: str) -> Set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", (text or "").lower()) if w not in _STOP}


def similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def _style(d: dict) -> str:
    return " ".join(((d.get("script") or {}).get("style_bible") or "").lower().split())


def _empty_of_people(shot: dict) -> bool:
    """Only shots that were planned as people-free (a place or an object) may take a picture from another video."""
    return "people_in_frame" in shot and not shot["people_in_frame"] and not int(shot.get("extra_people") or 0)


def candidates(exclude: str) -> List[dict]:
    """Approved, inspected, people-free pictures of other videos that still exist on disk."""
    out = []
    for p in storage.list_projects():
        if p["slug"] == exclude or p.get("stage") not in USED_STAGES:
            continue
        try:
            d = storage.load(p["slug"])
        except (FileNotFoundError, ValueError):
            continue
        if d.get("cleaned") or not d.get("script"):
            continue
        style = _style(d)
        for sh in storage.all_shots(d):
            if sh.get("image_status") != "done" or not _empty_of_people(sh) or (sh.get("qa") or {}).get("ok") is False:
                continue
            path = storage.image_file(p["slug"], sh)
            if path.exists():
                out.append({"slug": p["slug"], "shot": sh["id"], "path": path, "style": style,
                            "genre": (d.get("settings") or {}).get("genre"), "prompt": sh.get("image_prompt_en", ""),
                            "setting": sh.get("setting", ""), "focus": sh.get("focus") or [], "orientation": frame.of(d)})
    return out


def best_match(d: dict, shot: dict, pool: List[dict], taken: Set[Tuple[str, str]]) -> Optional[dict]:
    """The one library picture that fits this shot, or None (None is the normal case)."""
    if not _empty_of_people(shot) or not shot.get("image_prompt_en"):
        return None
    style, genre = _style(d), (d.get("settings") or {}).get("genre")
    best, best_score = None, 0.0
    for c in pool:
        if ((c["slug"], c["shot"]) in taken or c["style"] != style or c["genre"] != genre
                or c.get("orientation", frame.HORIZONTAL) != frame.of(d)):
            continue
        sp = similarity(shot["image_prompt_en"], c["prompt"])
        ss = similarity(shot.get("setting", ""), c["setting"]) if shot.get("setting") and c["setting"] else 0.0
        if sp >= PROMPT_MIN and ss >= SETTING_MIN and sp + ss > best_score:
            best, best_score = c, sp + ss
    return best


def reuse(slug: str, shot_ids: List[str]) -> List[str]:
    """Fill the shots that a library picture fits; returns the shot ids that no longer need drawing."""
    d = storage.load(slug)
    pool = candidates(slug)
    if not pool:
        return []
    from app.ai import picture_memory
    taken: Set[Tuple[str, str]] = set()
    done = []
    for sid in shot_ids:
        shot = storage.find_shot(d, sid)
        hit = best_match(d, shot, pool, taken)
        if not hit:
            continue
        out = storage.image_file(slug, shot)
        from app.studio import assets
        assets.put(hit["path"], out)
        with assets.about(shot=sid, purpose="shot picture"):
            assets.reused("picture", out, f"library: {hit['slug']}, shot {hit['shot']}")
        taken.add((hit["slug"], hit["shot"]))

        def fn(x, sid=sid, hit=hit, out=out):
            s = storage.find_shot(x, sid)
            s.update(image=storage.rel(out, slug), image_status="done", error=None, focus=hit["focus"],
                     qa={"ok": True, "reused_from": f"{hit['slug']}:{hit['shot']}"})
        storage.update(slug, fn)
        picture_memory.count_saving(picture_memory.one_picture_price(), "library picture")
        storage.log(slug, f"Shot {sid}: reused the picture of shot {hit['shot']} from '{hit['slug']}' (same style and place) - redraw it if it doesn't fit")
        done.append(sid)
    return done
