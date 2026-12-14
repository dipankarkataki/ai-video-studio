"""Takes of single dialogue lines (PE5.1): pace and pronunciation per line, compare, use and approve.

A recording is identified by exactly what was sent: model, voice and words (with the delivery tag). Its takes are the
files already kept under takes/audio/lines/. In project.json:
    line_takes      {recording key: content hash}   the take you approved - used for that line from then on, never re-recorded
    line_settings   {line id: {"pace", "say"}}      kept apart from the script, so editing a scene doesn't drop them
    line_untagged   [recording key]                 the voice read the delivery tag aloud: recorded without it from then on
Editing a line's words, voice or emotion makes it a different recording, so an approval never covers new words.
"""
import hashlib
import re
from pathlib import Path
from typing import List, Optional

from app.core.config import GEMINI_TTS_MODEL
from app.media import ffmpeg as media
from app.studio import assets, dialogue, storage

PACE = (0.8, 1.25)


def key(voice: str, text: str) -> str:
    return hashlib.sha1(f"{GEMINI_TTS_MODEL}|{voice}|{text}".encode(), usedforsecurity=False).hexdigest()[:20]


def line_id(beat: dict) -> str:
    return hashlib.sha1(f"{beat.get('speaker')}|{beat.get('text_hi')}".encode(), usedforsecurity=False).hexdigest()[:16]


def settings(d: dict, beat: dict) -> dict:
    got = (d.get("line_settings") or {}).get(line_id(beat)) or {}
    return {"pace": got.get("pace") or 1.0, "say": got.get("say") or ""}


def set_settings(slug: str, beat: dict, pace: float, say: str) -> None:
    pace = round(min(PACE[1], max(PACE[0], float(pace or 1.0))), 2)
    say = re.sub(r"\[[^\[\]]*\]", " ", say or "").strip()[:3000]          # delivery tags are chosen, not typed
    say = "" if say == beat.get("text_hi") else say

    def fn(d):
        rows = d.setdefault("line_settings", {})
        if pace == 1.0 and not say:
            rows.pop(line_id(beat), None)
        else:
            rows[line_id(beat)] = {"pace": pace, "say": say}
    storage.update(slug, fn)


def texts(d: dict, beat: dict) -> tuple:
    """(what is said, what is sent to the voice). Captions always keep the line's own words."""
    spoken = settings(d, beat)["say"] or media.apply_pronunciations(beat["text_hi"], d["settings"].get("pronunciations") or {})
    return spoken, dialogue.tts_text(beat, spoken)


def sent(d: dict, beat: dict) -> str:
    """The text to record this line with."""
    spoken, tagged = texts(d, beat)
    return spoken if key(dialogue.voice_for(d, beat["speaker"]), tagged) in (d.get("line_untagged") or []) else tagged


def cache(slug: str, k: str) -> Path:
    return storage.project_dir(slug) / "audio" / "lines" / f"{k}.wav"


def takes_of(slug: str, k: str) -> List[dict]:
    """Every kept recording of this line, oldest first: {"sha", "file", "at"}."""
    root = storage.project_dir(slug)
    folder = root / assets.TAKES / "audio" / "lines"
    mine = re.compile(rf"{k}-[0-9a-f]{{16}}([0-9a-f]{{48}})?\.wav")
    files = [f for f in (folder.iterdir() if folder.is_dir() else []) if mine.fullmatch(f.name)]
    if cache(slug, k).is_file():
        files.append(cache(slug, k))
    found: dict = {}
    for f in files:
        sha = assets._sha(f)
        at = f.stat().st_mtime
        if sha not in found or at < found[sha]["at"]:
            found[sha] = {"sha": sha, "file": f.relative_to(root).as_posix(), "at": at}
    return sorted(found.values(), key=lambda t: t["at"])


def take_file(slug: str, k: str, sha: Optional[str]) -> Optional[Path]:
    got = next((t for t in takes_of(slug, k) if t["sha"] == sha), None)
    return storage.project_dir(slug) / got["file"] if got else None


def approve(slug: str, k: str, sha: Optional[str]) -> None:
    def fn(d):
        rows = d.setdefault("line_takes", {})
        if sha:
            rows[k] = sha
        else:
            rows.pop(k, None)
    storage.update(slug, fn)


def view(slug: str, d: dict, scene: dict) -> List[dict]:
    """The scene's spoken lines with their settings and takes."""
    names = {c["id"]: c.get("name", c["id"]) for c in (d.get("script") or {}).get("characters", [])}
    out = []
    for i, b in enumerate(dialogue.beats_of(scene)):
        if b["kind"] != "line":
            continue
        voice = dialogue.voice_for(d, b["speaker"])
        k = key(voice, sent(d, b))
        current = assets._sha(cache(slug, k)) if cache(slug, k).is_file() else None
        out.append({"i": i, "speaker": b["speaker"], "name": names.get(b["speaker"], "Narrator"), "text_hi": b["text_hi"],
                    "emotion": b.get("emotion") or "",
                    "emotions": list(dialogue.NARRATOR_EMOTIONS if b["speaker"] == dialogue.NARRATOR else dialogue.EMOTIONS),
                    "voice": voice, "key": k, "current": current, "approved": (d.get("line_takes") or {}).get(k),
                    **settings(d, b), "takes": takes_of(slug, k)})
    return out
