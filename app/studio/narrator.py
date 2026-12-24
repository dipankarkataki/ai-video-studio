"""The narrator in a circle: a channel's own narrator face, lip-synced to every narrator line, in the corner of the video.

The channel keeps one portrait (Channels → Brand assets → Narrator face). Every narrator line is cut at its sentences
(and, when a sentence is too long for one clip, at its pauses) into pieces the video model can say in one clip. Each
piece is one talking clip that starts from the same portrait, so the face stays the same all through; its sound is
thrown away and the picture is retimed to the studio's recording (app/media/lipfit.py), as for a talking shot.

The circle shows only while the narrator speaks: it hides while a story character speaks, for the end screen, and
for any piece whose clip is missing or could not be fitted. Clips are bought only on your click, at the price shown.

This module only reads. d["narrator"] = {"clips": {key: {status, file, words, scene, beat, seconds, usd, image,
score, error}}, "running": bool}; d["settings"]["narrator_circle"] (default on) says whether the video uses them.
"""
import hashlib
import re
from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Tuple

from app.core.config import VEO_MAX_SECONDS
from app.media import frame
from app.studio import dialogue, storage, talking
from app.studio.talking import LEAD, TAIL

END_SCREEN_S = 9.0      # the last seconds of the video belong to YouTube's end screen: no circle there
JOIN_GAP = 2.5          # narrator pieces this close together share one appearance (the still fills the pause): no blinking at scene changes
SIZE = {frame.HORIZONTAL: 0.16, frame.VERTICAL: 0.28}     # the circle's width, as a share of the video's width
MARGIN = 0.025          # its distance from the right and bottom edges, as a share of the width
FADE = 0.25             # the circle fades in and out this fast
CROSS = 0.2             # one clip melts into the next this fast
TEST_SECONDS = 20       # the paid test buys at most this many clip seconds
MOST = VEO_MAX_SECONDS + 0.25 - LEAD - TAIL                 # the longest piece one clip can hold
_CLAUSES = re.compile(r"(?<=[,;:—–])\s+")


def portrait(d: dict) -> Optional[Path]:
    """The narrator face of the video's channel, if the channel has one."""
    from app.studio import channels
    cid = (d.get("settings") or {}).get("channel_id")
    try:
        return channels.media_file(cid, "narrator") if cid else None
    except FileNotFoundError:
        return None


def mark(path: Optional[Path]) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path and path.exists() else ""


def wanted(d: dict) -> bool:
    """The video is meant to show the circle: switched on, a channel face, and a narrator who speaks."""
    from app.studio import cinema
    return bool((d.get("settings") or {}).get("narrator_circle", True)) and bool(portrait(d)) and not cinema.no_narrator(d)


def key(scene_id, beat, words: str) -> str:
    return hashlib.sha256(f"{scene_id}|{beat}|{words}".encode()).hexdigest()[:12]


def _split(wav: Path, start: float, end: float, text: str) -> List[Tuple[str, float, float]]:
    """A line cut into parts that each fit one clip: sentences, then clauses, then halves at the nearest pause."""
    stamp = wav.stat().st_mtime
    out = []
    for part in talking.timed(str(wav), stamp, start, end, tuple(p for p in talking._ENDS.split(text.strip()) if p)):
        out += _shorter(wav, stamp, part, clauses=True)
    return out


def _shorter(wav: Path, stamp: float, part: tuple, clauses: bool) -> List[tuple]:
    text, a, b = part
    if b - a <= MOST:
        return [part]
    pieces = [p for p in _CLAUSES.split(text) if p] if clauses else []
    if len(pieces) < 2:
        words = text.split()
        if len(words) < 2:
            return [part]                          # one word longer than a clip: left to the picture
        pieces = [" ".join(words[:len(words) // 2]), " ".join(words[len(words) // 2:])]
        clauses = False
    out = []
    for p in talking.timed(str(wav), stamp, a, b, tuple(pieces)):
        out += _shorter(wav, stamp, p, clauses)
    return out


def _lines(sc: dict) -> List[dict]:
    return [e for e in sc.get("timeline") or []
            if e.get("kind") == "line" and e.get("speaker") == dialogue.NARRATOR and (e.get("text_hi") or "").strip()]


@lru_cache(maxsize=64)
def _story_end(paths: Tuple[Tuple[str, float], ...]) -> float:
    from app.media import ffmpeg as media
    return sum(media.duration(Path(p)) for p, _ in paths)


def hidden_from(d: dict) -> float:
    """Where, in the story's own time, the end screen begins: the circle stays away from there on."""
    total = sum(float(sc.get("scene_duration") or 0) for sc in d["script"]["scenes"])
    after = 0.0
    try:
        from app.pipeline.assemble import bumpers
        from app.studio import prefs
        intro, outro, _ = bumpers(d)
        back = [p for p in ([intro] if prefs.for_video(d, "COLD_OPEN") and intro else []) + [outro] if p]
        after = _story_end(tuple((str(p), p.stat().st_mtime) for p in back)) if back else 0.0
    except Exception:  # noqa: BLE001 - unknown ending: keep the whole end-screen time free in the story
        after = 0.0
    return total - max(0.0, END_SCREEN_S - after)


def pieces(slug: str, d: dict) -> List[dict]:
    """Every piece of narration that gets a clip, in story order, with its times in the scene and in the story."""
    out, at = [], 0.0
    stop = hidden_from(d)
    for sc in (d.get("script") or {}).get("scenes") or []:
        wav = talking.scene_audio(slug, sc)
        if wav and sc.get("scene_duration"):
            for e in _lines(sc):
                group: list = []
                for part in [*_split(wav, e["start"], e["end"], e["text_hi"]), None]:
                    if group and (part is None or part[2] - group[0][1] > MOST):
                        start, end = group[0][1], group[-1][2]
                        words = " ".join(p[0] for p in group)
                        if at + start < stop:
                            seconds = talking.clip_seconds(end - start + LEAD + TAIL)
                            out.append({"key": key(sc["id"], e["i"], words), "scene": sc["id"], "beat": e["i"],
                                        "words": words, "start": start, "end": end, "at": at,
                                        "a": max(0.0, start - LEAD), "b": min(float(sc["scene_duration"]), end + TAIL),
                                        "seconds": seconds, "usd": talking.price(seconds), "long": end - start > MOST})
                        group = []
                    if part:
                        group.append(part)
        at += float(sc.get("scene_duration") or 0)
    return out


def character_times(d: dict) -> List[Tuple[float, float]]:
    """When a story character speaks, in the story's time: the circle never shows then."""
    out, at = [], 0.0
    for sc in d["script"]["scenes"]:
        out += [(at + e["start"], at + e["end"]) for e in sc.get("timeline") or []
                if e.get("kind") == "line" and e.get("speaker") != dialogue.NARRATOR]
        at += float(sc.get("scene_duration") or 0)
    return out


def usable(slug: str, d: dict, plan: Optional[List[dict]] = None) -> List[dict]:
    """The pieces whose clip the video can use now: made from today's portrait, saying today's words."""
    clips = (d.get("narrator") or {}).get("clips") or {}
    face = mark(portrait(d))
    out = []
    for p in plan if plan is not None else pieces(slug, d):
        c = clips.get(p["key"]) or {}
        f = storage.project_dir(slug) / c["file"].split("?")[0] if c.get("file") else None
        if c.get("status") == "done" and f and f.exists() and c.get("image") == face and not c.get("off"):
            out.append({**p, "file": f})
    return out


def windows(placed: List[dict], characters: List[Tuple[float, float]], stop: float) -> List[List[dict]]:
    """The pieces grouped into appearances of the circle: close pieces share one, a character's line ends one."""
    out: List[List[dict]] = []
    for p in sorted(placed, key=lambda x: x["at"] + x["a"]):
        a = p["at"] + p["a"]
        if out:
            b = out[-1][-1]["at"] + out[-1][-1]["b"]
            if a - b < JOIN_GAP and not any(s < a and e > b for s, e in characters):
                out[-1].append(p)
                continue
        out.append([p])
    return [w for w in out if w[0]["at"] + w[0]["a"] < stop]


def brief(slug: str, d: dict) -> Optional[dict]:
    """What the project page shows about the narrator circle; None when the video's channel has no narrator face."""
    face = portrait(d)
    if not face or d.get("stage") not in ("images", "clips", "review", "done") or not d.get("script"):
        return None
    from app.studio import cinema
    from app.studio import channels
    cid = d["settings"].get("channel_id")
    c = channels.get(cid) or {}
    out = {"on": bool(d["settings"].get("narrator_circle", True)), "portrait": (c.get("narrator") or {}).get("url"),
           "running": bool((d.get("narrator") or {}).get("running")), "no_narrator": cinema.no_narrator(d)}
    try:
        plan = pieces(slug, d)
        have = {p["key"] for p in usable(slug, d, plan)}
    except (OSError, RuntimeError) as e:          # the project page must open even if a sound file can't be read
        return {**out, "error": str(e)[:200]}
    clips = (d.get("narrator") or {}).get("clips") or {}
    missing = [p for p in plan if p["key"] not in have and not p["long"]]
    test, secs = [], 0
    for p in (q for q in plan if not q["long"]):  # the paid test: the first ~20 paid seconds of narration - always the
        if test and secs + p["seconds"] > TEST_SECONDS:    # same pieces, so trying a failed one again adds no other
            break
        test.append(p["key"])
        secs += p["seconds"]
    test = [k for k in test if k not in have]
    scores = [clips[k]["score"] for k in have if isinstance(clips.get(k, {}).get("score"), (int, float))]
    failed = [p["key"] for p in missing if (clips.get(p["key"]) or {}).get("error")]
    return {**out, "pieces": len(plan), "made": len(have), "seconds": round(sum(p["end"] - p["start"] for p in plan), 1),
            "total_usd": round(sum(p["usd"] for p in plan), 2),
            "missing": [p["key"] for p in missing], "missing_usd": round(sum(p["usd"] for p in missing), 2),
            "test": test, "test_usd": round(sum(p["usd"] for p in missing if p["key"] in test), 2),
            "too_long": sum(p["long"] for p in plan), "failed": len(failed),
            "score": round(sum(scores) / len(scores), 2) if scores else None,
            "stale": sum(1 for k, v in clips.items() if v.get("status") == "done" and k not in have)}
