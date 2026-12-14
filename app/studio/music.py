"""Music per scene from your own licensed files (DQ.3, decision D5).

Files live in assets/music. What you know about each one - where it came from, its licence, the moods it suits - is in
workspace/music.json. A scene uses the cue you chose for it; otherwise a licensed file whose moods match the scene's
mood; otherwise the video's usual music. Nothing is generated, bought or downloaded.
"""
import json
import re
import uuid
from pathlib import Path
from typing import List, Optional

from app.core import config
from app.media import ffmpeg as media

FILE = config.ROOT / "workspace" / "music.json"
EXT = (".mp3", ".m4a", ".wav", ".aac", ".ogg")
FADE_S = 1.0


def info() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def files() -> List[Path]:
    folder = config.MUSIC_DIR
    return sorted(f for f in folder.rglob("*") if f.suffix.lower() in EXT and f.is_file()) if folder.is_dir() else []


def _name(f: Path) -> str:
    return f.relative_to(config.MUSIC_DIR).as_posix()


def library() -> List[dict]:
    known = info()
    out = []
    for f in files():
        row = known.get(_name(f)) or {}
        out.append({"file": _name(f), "source": row.get("source", ""), "licence": row.get("licence", ""),
                    "moods": row.get("moods", ""), "licensed": bool(row.get("source") and row.get("licence"))})
    return out


def set_info(name: str, source: str, licence: str, moods: str) -> dict:
    if name not in {_name(f) for f in files()}:
        raise FileNotFoundError("No such music file")
    known = info()
    known[name] = {"source": source.strip()[:300], "licence": licence.strip()[:200], "moods": moods.strip()[:200]}
    FILE.parent.mkdir(parents=True, exist_ok=True)
    part = FILE.parent / f".{uuid.uuid4().hex}.tmp"
    part.write_text(json.dumps(known, ensure_ascii=False, indent=1), encoding="utf-8")
    part.replace(FILE)
    return known[name]


def _words(text) -> set:
    return {w for w in re.findall(r"\w+", str(text or "").casefold()) if len(w) > 2}


def cue(scene: dict, rows: List[dict]) -> Optional[str]:
    """The scene's own music: a file name, "none" for silence, or None for the video's usual music."""
    chosen = scene.get("music")
    if chosen == "none" or (chosen and any(r["file"] == chosen for r in rows)):
        return chosen
    mood = _words((scene.get("sound") or {}).get("mood"))
    best = max((r for r in rows if r["licensed"]), key=lambda r: len(mood & _words(r["moods"])), default=None)
    return best["file"] if best and mood & _words(best["moods"]) else None


def plan(d: dict, usual: Optional[Path]) -> Optional[list]:
    """[(seconds, file or None)] along the story, neighbours joined. None: every scene has the usual music."""
    rows = library()
    out: list = []
    changed = False
    for sc in (d.get("script") or {}).get("scenes", []):
        got = cue(sc, rows)
        track = usual if got is None else None if got == "none" else config.MUSIC_DIR / got
        changed = changed or track != usual
        seconds = float(sc.get("scene_duration") or 0)
        if out and out[-1][1] == track:
            out[-1] = (out[-1][0] + seconds, track)
        else:
            out.append((seconds, track))
    return out if changed else None


def bed(cues: list, out: Path) -> Optional[Path]:
    """One track that follows the cues, each faded at its edges. None if every part is silent."""
    if not any(track for _, track in cues):
        return None
    args: list = []
    chains = []
    for i, (seconds, track) in enumerate(cues):
        # cut by sample count: an MP3 starts a few milliseconds late, and a cut by time would lose that at every cue
        args += ["-stream_loop", "-1", "-i", str(track)] if track else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        fade = min(FADE_S, seconds / 3)
        chains.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=end_sample={round(seconds * 48000)},"
                      f"asetpts=PTS-STARTPTS,afade=t=in:d={fade:.3f},"
                      f"afade=t=out:st={max(0.0, seconds - fade):.3f}:d={fade:.3f}[a{i}]")
    chains.append("".join(f"[a{i}]" for i in range(len(cues))) + f"concat=n={len(cues)}:v=0:a=1[a]")
    media.run([*args, "-filter_complex", ";".join(chains), "-map", "[a]", str(out)])
    return out
