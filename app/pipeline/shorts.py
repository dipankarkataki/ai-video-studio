"""YouTube Shorts from a finished video - no new pictures or voice (almost free).

1. The fast model picks 1-3 self-contained moments (25-58 s, whole scenes) with the strongest hook.
2. Every picture in them is re-framed to vertical 9:16 around its focal point (the face / key object the picture
   inspector found) with a slow push-in, timed exactly like in the long video.
3. The sound is cut from the finished mix (voice, music, ambience, effects), big Hindi captions are burned in when
   this computer can, and the Short ends on a beat - publish/shorts/short-N.mp4.
Shorts bring new viewers to the channel; the long video is where they stay.
"""
import json
import time
from pathlib import Path
from typing import List

from app.ai import llm
from app.core.config import BURN_SUBTITLES, FPS
from app.media import ffmpeg as media
from app.pipeline.jobs import _log, _p, _progress
from app.studio import storage, guidelines

W, H = 1080, 1920
MAX_S, MIN_S = 58.0, 20.0

PICK_SCHEMA = {"type": "object", "properties": {"shorts": {"type": "array", "items": {"type": "object", "properties": {
    "scenes": {"type": "array", "items": {"type": "integer"}, "description": "Consecutive scene ids"},
    "title_hi": {"type": "string", "description": "Short title (Hindi) with #shorts-style punch, under 60 chars"},
    "why": {"type": "string"}}, "required": ["scenes", "title_hi", "why"]}}}, "required": ["shorts"]}


def _timeline(d: dict) -> List[dict]:
    from app.studio.growth import scene_timeline
    return scene_timeline(d)


SHORTS_SYSTEM = (
    "You are a YouTube Shorts editor. From this video's scenes pick up to N self-contained moments for vertical "
        "Shorts: consecutive whole scenes totalling 25-58 seconds, starting with a strong hook line (a question, a "
        "shock, a mystery), understandable without the rest, ending on a punch or cliffhanger that makes people want "
        "the full video. Never spoil the final twist of a story. Best first.")



def pick(d: dict, n: int = 3) -> List[dict]:
    """Choose the moments: consecutive whole scenes, 25-58 s, that hook on their own."""
    tl = _timeline(d)
    scenes = [{"id": s["id"], "seconds": round(s["end"] - s["start"], 1), "text": s["text"]} for s in tl]
    res = llm._json(
        guidelines.get("youtube.shorts"),
        json.dumps({"N": n, "plan": (d.get("brief") or {}).get("promise"), "scenes": scenes}, ensure_ascii=False),
        PICK_SCHEMA, effort="low", max_tokens=4000)
    by_id = {s["id"]: s for s in tl}
    out = []
    for s in res.get("shorts", [])[:n]:
        ids = [i for i in s.get("scenes", []) if i in by_id]
        ids = sorted(set(ids))
        if not ids or ids != list(range(ids[0], ids[0] + len(ids))):
            continue
        while ids and by_id[ids[-1]]["end"] - by_id[ids[0]]["start"] > MAX_S:   # trim to the Shorts limit
            ids.pop()
        if ids and by_id[ids[-1]]["end"] - by_id[ids[0]]["start"] >= MIN_S:
            out.append({**s, "scenes": ids})
    return out


def _vertical(image: Path, seconds: float, dst: Path, focus: dict, push: float = 0.06) -> None:
    """A 9:16 crop of a 16:9 picture centred on its focal point, with a slow push-in."""
    sw = int(round(H * 16 / 9))                       # the picture scaled to 1920 px high is 3413 px wide
    cx = (focus["x"] + focus["w"] / 2) if focus else 0.5
    x = int(min(max(0, cx * sw - W / 2), sw - W))
    frames = max(1, int(seconds * FPS))
    vf = (f"scale={sw}:{H},crop={W}:{H}:{x}:0,scale={W * 2}:{H * 2},"
          f"zoompan=z='1+{push}*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
          "format=yuv420p")
    media.run(["-loop", "1", "-i", str(image), "-vf", vf, "-frames:v", str(frames), *media.V_ENC, str(dst)])


def _srt_slice(srt: Path, start: float, end: float, dst: Path) -> bool:
    def secs(t):
        h, m, rest = t.split(":")
        s, ms = rest.split(",")
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000

    def ts(x):
        x = max(0.0, x)
        return f"{int(x // 3600):02}:{int(x % 3600 // 60):02}:{int(x % 60):02},{int(round((x % 1) * 1000)):03}"
    if not srt.exists():
        return False
    cues = []
    for block in srt.read_text(encoding="utf-8").strip().split("\n\n"):
        lines = block.strip().splitlines()
        if len(lines) >= 3 and "-->" in lines[1]:
            a, b = (secs(x.strip()) for x in lines[1].split("-->"))
            if b > start and a < end:
                cues.append((max(a, start) - start, min(b, end) - start, " ".join(lines[2:])))
    if not cues:
        return False
    dst.write_text("\n".join(f"{i}\n{ts(a)} --> {ts(b)}\n{t}\n" for i, (a, b, t) in enumerate(cues, 1)), encoding="utf-8")
    return True


def make_shorts(slug: str, n: int = 3) -> None:
    from app.pipeline.assemble import shot_spans
    d = storage.load(slug)
    f = d.get("final") or {}
    if d.get("kind") == "series":
        raise RuntimeError("Make Shorts from a part of the long video (open a part → Publish)")
    if not f.get("video"):
        raise RuntimeError("Make the video first - Shorts are cut from it")
    pdir = _p(slug)
    final = pdir / f["video"].split("?")[0]
    _progress(slug, 0, 1, "Choosing the moments that work as Shorts…")
    picks = pick(d, n)
    if not picks:
        raise RuntimeError("No moment of 20-58 seconds works on its own - Shorts need shorter scenes")
    out_dir = pdir / "publish" / "shorts"
    work = pdir / "work" / "shorts"
    out_dir.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    tl = {s["id"]: s for s in _timeline(d)}
    scenes = {sc["id"]: sc for sc in d["script"]["scenes"]}
    made = []
    for k, p in enumerate(picks, 1):
        _progress(slug, k - 1, len(picks), f"Cutting Short {k}/{len(picks)} (vertical, captions)…")
        start, end = tl[p["scenes"][0]]["start"], tl[p["scenes"][-1]]["end"]
        clips = []
        for sid in p["scenes"]:
            sc = scenes[sid]
            for j, (sh, secs) in enumerate(zip(sc["shots"], shot_spans(sc), strict=False)):
                c = work / f"s{k}-{sid}-{j}.mp4"
                _vertical(storage.image_file(slug, sh), secs + 0.04, c, (sh.get("focus") or [None])[0])
                clips.append(c)
        silent = work / f"s{k}-video.mp4"
        media.concat_scenes(clips, silent)
        joined = work / f"s{k}-av.mp4"
        dur = end - start
        media.run(["-i", str(silent), "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(final),
                   "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                   "-af", f"afade=t=out:st={max(0, dur - 0.6):.2f}:d=0.6", "-t", f"{dur:.3f}", str(joined)])
        dst = out_dir / f"short-{k}.mp4"
        srt = work / f"s{k}.srt"
        burned = False
        if BURN_SUBTITLES and f.get("srt") and _srt_slice(pdir / f["srt"].split("?")[0], start, end, srt):
            style = (f"FontName={media.SUBTITLE_FONT_NAME},FontSize=15,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                     "BorderStyle=1,Outline=3,Shadow=0,Alignment=2,MarginV=330")
            media.run(["-i", joined.name, "-vf", f"subtitles={srt.resolve()}:fontsdir={media.FONTS_DIR.resolve()}:"
                       f"force_style='{style}'", *media.V_ENC, "-c:a", "copy", "-movflags", "+faststart",
                       str(dst.resolve())], cwd=joined.parent)
            burned = True
        else:
            joined.replace(dst)
        made.append({"file": f"publish/shorts/{dst.name}?v={int(time.time())}", "title_hi": p["title_hi"],
                     "why": p.get("why", ""), "scenes": p["scenes"], "seconds": round(dur, 1), "captions": burned})
    storage.update(slug, lambda x: x["final"].__setitem__("shorts", made))
    _log(slug, f"Shorts made: {len(made)} ({', '.join(str(m['seconds']) + ' s' for m in made)}) in publish/shorts/")

