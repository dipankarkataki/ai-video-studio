"""Talking shots: a character says their own line on screen, in their own studio voice.

A video model animates the shot's picture while saying the words; its sound is thrown away and the picture is retimed
to the studio's recording (app/media/lipfit.py). Music and background sound are added as for any other shot.

This module only reads: which shots can talk, which words and seconds of the scene's recording they cover, and where
the cuts then fall. A long line is split at its sentences, so each part fits one clip.

shot["talk"] = {status: running|done|failed, speaker, words, beat, file, preview, score, image, off, error}
"""
import hashlib
import itertools
import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.core import logs
from app.core.config import VEO_DURATIONS, VEO_MAX_SECONDS, VEO_PRICE_PER_SECOND
from app.media import lipfit
from app.studio import dialogue, prefs, storage

LEAD = 0.2       # the mouth starts moving in the picture a moment before the words
TAIL = 0.15      # … and stays a moment after them
_ENDS = re.compile(r"(?<=[।॥?!….])\s+")


def enabled() -> bool:
    return bool(prefs.value("TALKING_SHOTS"))


def clip_seconds(window: float) -> int:
    """The shortest clip the video model makes that covers this much screen time."""
    return next((x for x in VEO_DURATIONS if x >= window - 0.25), VEO_MAX_SECONDS)


def price(seconds: int) -> float:
    return round(seconds * VEO_PRICE_PER_SECOND, 2)


def scene_audio(slug: str, sc: dict) -> Optional[Path]:
    rel = (sc.get("audio") or "").split("?")[0]
    f = storage.project_dir(slug) / rel if rel else None
    return f if f and f.exists() else None


def image_mark(slug: str, shot: dict) -> str:
    f = storage.image_file(slug, shot)
    return hashlib.sha256(f.read_bytes()).hexdigest()[:16] if f.exists() else ""


def _sentence_times(wav: str, stamp: float, start: float, end: float, text: str) -> Tuple[Tuple[str, float, float], ...]:
    """(sentence, start, end) of one recorded line, in the scene's time. Sentence breaks are the real pause nearest to
    where the words' length says they should be. `stamp` (the file's date) drops the answer when the line is re-recorded."""
    return timed(wav, stamp, start, end, tuple(p for p in _ENDS.split(text.strip()) if p))


@lru_cache(maxsize=1024)
def timed(wav: str, stamp: float, start: float, end: float, parts: Tuple[str, ...]) -> Tuple[Tuple[str, float, float], ...]:
    """(part, start, end) for pieces of text spoken one after another between start and end of a recording: each break
    is the real pause nearest to where the length of the text says it should be."""
    parts = list(parts)
    y = lipfit.sound(Path(wav), start, end - start)
    quiet = lipfit.quiet_stretches(y)
    length = len(y) / lipfit.RATE
    spoken_to = quiet[-1][0] + 0.1 if quiet and quiet[-1][1] >= length - 0.05 else length      # not the room's echo
    pauses = [(a + b) / 2 for a, b in quiet if a > 0.2 and b < spoken_to]
    edges, done, total = [0.0], 0, sum(len(p) for p in parts)
    for p in parts[:-1]:
        done += len(p)
        guess = spoken_to * done / total
        near = [t for t in pauses if t > edges[-1] + 0.3 and abs(t - guess) <= 1.5]
        edges.append(min(near, key=lambda t: abs(t - guess)) if near else max(guess, edges[-1] + 0.3))
    edges.append(spoken_to)
    return tuple((p, round(start + a, 3), round(start + b, 3)) for p, a, b in zip(parts, edges, edges[1:], strict=False))


def _lines(slug: str, sc: dict) -> List[Tuple[dict, tuple]]:
    """Every character line of a scene with its sentences and their times."""
    wav = scene_audio(slug, sc)
    if not wav:
        return []
    out = []
    for e in sc.get("timeline") or []:
        if e.get("kind") == "line" and e.get("speaker") != dialogue.NARRATOR and (e.get("text_hi") or "").strip():
            out.append((e, _sentence_times(str(wav), wav.stat().st_mtime, e["start"], e["end"], e["text_hi"])))
    return out


def _segments(slug: str, sc: dict) -> List[dict]:
    """The pieces of character speech that each fit one clip: whole sentences, as many together as fit."""
    most = VEO_MAX_SECONDS + 0.25 - LEAD - TAIL
    out = []
    for e, parts in _lines(slug, sc):
        group: list = []
        for part in [*parts, None]:
            if group and (part is None or part[2] - group[0][1] > most):
                start, end = group[0][1], group[-1][2]
                out.append({"beat": e["i"], "speaker": e["speaker"], "words": " ".join(p[0] for p in group),
                            "start": start, "end": end, "long": end - start > most})
                group = []
            if part:
                group.append(part)
    return out


def speech_of(slug: str, sc: dict, talk: dict) -> Optional[Tuple[float, float]]:
    """When the words of a talking shot are spoken in the scene as it is recorded now (None: the line has changed)."""
    for e, parts in _lines(slug, sc):
        if e["i"] == talk.get("beat") and e["speaker"] == talk.get("speaker"):
            for a in range(len(parts)):
                for b in range(a, len(parts)):
                    if " ".join(p[0] for p in parts[a:b + 1]) == talk.get("words"):
                        return parts[a][1], parts[b][2]
    return None


def planned(sc: dict) -> List[float]:
    """Where the cuts of a scene fall without talking shots: n shots → n + 1 times."""
    from app.pipeline.assemble import shot_spans
    return list(itertools.accumulate(shot_spans(sc), initial=0.0))


def window(start: float, end: float, k: int, edges: List[float]) -> Optional[Tuple[float, float]]:
    """How long shot k must be on screen to hold these words: its planned time, widened only as far as the words reach
    past it. None when that would leave the shot before or after it too short."""
    n, total = len(edges) - 1, edges[-1]
    a = 0.0 if k == 0 else max(0.0, min(edges[k], start - LEAD))
    b = total if k == n - 1 else min(total, max(edges[k + 1], end + TAIL))
    if (k > 0 and a < edges[k] - 0.001 and a < edges[k - 1] + 1.2) or \
       (k < n - 1 and b > edges[k + 1] + 0.001 and b > edges[k + 2] - 1.2):
        return None
    return a, b


def current(slug: str, sc: dict, k: int) -> Optional[dict]:
    """The talking clip that shot k of this scene can use as things are now: {file, start, end, a, b}."""
    shot = sc["shots"][k]
    talk = shot.get("talk") or {}
    if talk.get("status") != "done" or not talk.get("file") or talk.get("image") != image_mark(slug, shot):
        return None
    clip = storage.project_dir(slug) / talk["file"].split("?")[0]
    said = speech_of(slug, sc, talk)
    at = window(*said, k, planned(sc)) if said and sc.get("scene_duration") else None
    if not at or not clip.exists():
        return None
    return {"file": clip, "start": said[0], "end": said[1], "a": at[0], "b": at[1]}


def pins(slug: str, sc: dict) -> Dict[int, dict]:
    """The talking shots of a scene that the video will use."""
    out = {}
    for k, shot in enumerate(sc.get("shots") or []):
        if (shot.get("talk") or {}).get("off"):
            continue
        try:
            found = current(slug, sc, k)
        except (OSError, RuntimeError):        # unreadable sound: the shot is built as usual
            continue
        if found:
            out[k] = found
    return out


def _in_picture(sc: dict, shot: dict, speaker: str) -> bool:
    seen = shot.get("people_in_frame")
    return speaker in (seen if seen is not None else sc.get("characters") or [])


def _scene_options(slug: str, d: dict, sc: dict) -> Dict[str, dict]:
    """shot id → what that shot could say: the speech it overlaps most, one shot per piece, in story order."""
    shots = sc.get("shots") or []
    if not shots or not sc.get("scene_duration"):
        return {}
    segments = _segments(slug, sc)
    edges = planned(sc)
    taken: Dict[int, int] = {}                       # shot index → segment index
    for k, shot in enumerate(shots):                 # a shot that already has a clip keeps its words
        talk = shot.get("talk") or {}
        for i, s in enumerate(segments):
            if talk.get("status") in ("done", "running") and s["beat"] == talk.get("beat") and s["words"] == talk.get("words"):
                taken[k] = i
    pairs, long_ones = [], set()
    for k, shot in enumerate(shots):
        for i, s in enumerate(segments):
            overlap = min(edges[k + 1], s["end"]) - max(edges[k], s["start"])
            if overlap < 0.5 or not _in_picture(sc, shot, s["speaker"]):
                continue
            if s["long"]:
                long_ones.add(k)
            elif window(s["start"], s["end"], k, edges):
                pairs.append((shot.get("people_in_frame") == [s["speaker"]], overlap, k, i))
    for _, _, k, i in sorted(pairs, reverse=True):
        if k not in taken and i not in taken.values() and all((k < k2) == (i < i2) for k2, i2 in taken.items()):
            taken[k] = i
    names = {c["id"]: c.get("name", c["id"]) for c in d["script"].get("characters", [])}
    out = {}
    for k, i in taken.items():
        s = segments[i]
        at = window(s["start"], s["end"], k, edges)
        if at:
            seconds = clip_seconds(s["end"] - s["start"] + LEAD + TAIL)      # you pay for the words, not the whole shot
            out[shots[k]["id"]] = {"speaker": s["speaker"], "name": names.get(s["speaker"], s["speaker"]),
                                   "words": s["words"], "beat": s["beat"], "start": s["start"], "end": s["end"],
                                   "a": max(at[0], s["start"] - LEAD), "b": min(at[1], s["end"] + TAIL),
                                   "seconds": seconds, "usd": price(seconds)}
    for k in long_ones:
        out.setdefault(shots[k]["id"], {"why": f"the sentence here takes longer than {VEO_MAX_SECONDS} seconds"})
    return out


def options(slug: str, d: dict) -> Dict[str, dict]:
    """For every shot that could be a talking shot: the speaker, the words, the clip length and its price."""
    out: Dict[str, dict] = {}
    for sc in (d.get("script") or {}).get("scenes") or []:
        out.update(_scene_options(slug, d, sc))
    return out


def brief(slug: str, d: dict) -> Optional[dict]:
    """What the screen needs; None when there is nothing to show."""
    shots = storage.all_shots(d)
    have = any(s.get("talk") for s in shots)
    if d.get("stage") not in ("images", "clips", "review") or not (enabled() or have):
        return None
    stale, offered = [], {}
    try:                                       # the project page must open even if a sound file can't be read
        for sc in d["script"]["scenes"]:
            for k, shot in enumerate(sc.get("shots") or []):
                if (shot.get("talk") or {}).get("status") == "done" and not current(slug, sc, k):
                    stale.append(shot["id"])
        offered = options(slug, d) if enabled() else {}
    except (OSError, RuntimeError) as e:
        logs.get("talking").warning("%s: %s", slug, str(e)[:200])
    return {"enabled": enabled(), "options": offered, "stale": stale}
