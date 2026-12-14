"""Audio checks in code (PE5.2): missing lines, long silences, clipping, effects and music - scene by scene.

Reads the recorded voice and effect tracks with FFmpeg and compares them with the script. Nothing is changed and no AI is
asked. Each item has the shape of the other quality checks: {name, ok, detail}.
"""
import re
from pathlib import Path
from typing import List

from app.core import config
from app.media import ffmpeg as media
from app.studio import dialogue, music as cues, storage

GAP_S = 3.0             # silence between two sounds longer than this is listed
DEAD_S = 2.5            # silence inside one spoken line longer than this: words may be missing
CLIP_SAMPLES = 100      # samples at full scale before a track counts as clipped
MUSIC_LOUD = 0.5        # background music volume above this covers speech


def _levels(path: Path) -> tuple:
    """(peak dB, samples at full scale) of a track."""
    log = media._analyse(path, ["-af", "volumedetect", "-vn"])
    peak = re.search(r"max_volume: (-?[\d.]+) dB", log)
    full = re.search(r"histogram_0db: (\d+)", log)
    return (float(peak.group(1)) if peak else -91.0), int(full.group(1)) if full else 0


def _silences(path: Path, at_least: float) -> List[tuple]:
    log = media._analyse(path, ["-af", f"silencedetect=n=-50dB:d={at_least}", "-vn"])
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", log)]
    ends += [float("inf")] * (len(starts) - len(ends))
    return list(zip(starts, ends, strict=False))


def _scene(pdir: Path, sc: dict, found: dict) -> None:
    n = sc.get("id")
    beats = dialogue.beats_of(sc)
    spoken = {i: b for i, b in enumerate(beats) if b["kind"] == "line"}
    effects = [b for b in beats if b["kind"] == "sfx"]
    wav = pdir / str(sc.get("audio") or "").split("?")[0]
    if not sc.get("audio") or not wav.is_file():
        found["lines"].append(f"scene {n}: no voice recording")
        return
    length = media.duration(wav)
    timeline = sc.get("timeline")
    said = {e["i"]: e for e in timeline or [] if e["kind"] == "line"}
    if timeline is not None:
        for i, b in spoken.items():
            if i not in said:
                found["lines"].append(f"scene {n}: line {i + 1} is not in the recording")
            elif said[i].get("text_hi", b["text_hi"]) != b["text_hi"]:
                found["lines"].append(f"scene {n}: line {i + 1} changed after it was recorded")
        for i, e in said.items():
            if e["end"] > length + 0.2:
                found["lines"].append(f"scene {n}: line {i + 1} is cut off at the end of the recording")
    quiet = _silences(wav, DEAD_S)
    for i, e in said.items():
        if any(min(end, e["end"]) - max(start, e["start"]) >= DEAD_S for start, end in quiet):
            found["gaps"].append(f"scene {n}: line {i + 1} is mostly silent")
    if timeline is None and any(min(end, length) - start >= length - 0.2 for start, end in quiet):
        found["lines"].append(f"scene {n}: the recording is silent")
    ordered = sorted(timeline or [], key=lambda e: e["start"])
    covered = 0.0
    for e in ordered:
        if covered and e["start"] - covered > GAP_S:
            found["gaps"].append(f"scene {n}: {e['start'] - covered:.1f}s of silence before {e['start']:.1f}s")
        covered = max(covered, e["end"])
    if ordered and length - covered > GAP_S:
        found["gaps"].append(f"scene {n}: {length - covered:.1f}s of silence at the end")

    tracks = [("voice", wav)]
    fx = pdir / str(sc.get("sfx_audio") or "")
    for b in effects:
        got = b.get("resolved") or {}
        if not (got.get("path") and Path(got["path"]).exists()):
            found["effects"].append(f"scene {n}: the effect “{b['sound_en'][:40]}” was not found, so it is missing")
    placed = [e for e in timeline or [] if e["kind"] == "sfx"]
    for e in placed:
        if e["start"] >= length:
            found["effects"].append(f"scene {n}: an effect starts after the scene ends")
    if placed:
        if sc.get("sfx_audio") and fx.is_file():
            tracks.append(("effects", fx))
        else:
            found["effects"].append(f"scene {n}: the effects track is missing")
    for name, track in tracks:
        peak, full = _levels(track)
        if peak >= -0.05 and full > CLIP_SAMPLES:
            found["clipping"].append(f"scene {n}: the {name} track is clipped")


def run(slug: str, d: dict, music: Path = None, music_wanted: str = "", tracks: list = None) -> List[dict]:
    """music: the video's usual music (None: none). music_wanted: the name chosen, when one was chosen.
    tracks: every file mixed in, when scenes have their own music."""
    pdir = storage.project_dir(slug)
    found: dict = {"lines": [], "gaps": [], "clipping": [], "effects": []}
    for sc in (d.get("script") or {}).get("scenes", []):
        _scene(pdir, sc, found)
    tunes = []
    if music_wanted and music_wanted != "none" and (not music or music.name != music_wanted):
        tunes.append(f"the chosen music “{music_wanted}” was not found")
    tracks = ([music] if music else []) if tracks is None else tracks
    known = {r["file"]: r for r in cues.library()}
    for track in tracks:
        try:
            media.duration(track)
        except Exception:  # noqa: BLE001 - unreadable is what is being checked
            tunes.append(f"the music file “{track.name}” can't be read")
        if track.is_relative_to(config.MUSIC_DIR) and not known.get(track.relative_to(config.MUSIC_DIR).as_posix(), {}).get("licensed"):
            tunes.append(f"no source and licence are recorded for “{track.name}” (Library → Music & sounds)")
    if tracks:
        volume = float((d.get("settings") or {}).get("music_volume", 0.18))
        if volume > MUSIC_LOUD:
            tunes.append(f"music volume {volume:.0%} is likely to cover the voices")

    def item(name: str, rows: List[str], fine: str) -> dict:
        more = f" (and {len(rows) - 6} more)" if len(rows) > 6 else ""
        return {"name": name, "ok": not rows, "detail": "; ".join(rows[:6]) + more if rows else fine}
    return [item("Every line is recorded", found["lines"], "all lines are in the voice tracks"),
            item("No long silences", found["gaps"], "none found"),
            item("Voice and effect tracks not clipped", found["clipping"], "none found"),
            item("Sound effects in place", found["effects"], "all found and timed inside their scenes"),
            item("Music", tunes, ", ".join(t.name for t in tracks) or "no background music")]
