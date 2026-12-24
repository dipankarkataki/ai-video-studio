"""FFmpeg / audio helpers: measure, normalize, fit clips to narration, join, music, subtitles."""
import functools
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from app.core import provider_health
from app.core.config import (BURN_SUBTITLES, FFMPEG, FFPROBE, FONTS_DIR, FPS, SUBTITLE_FONT_NAME,
                     TITLE_FONT_FILE, pillow_can_shape_devanagari, can_draw_text, text_layout)  # noqa: F401 (re-exported)
from app.media import frame

V_ENC = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS)]
# A file that is encoded again before anyone sees it (a shot's clip; a scene when subtitles are burned in later). Measured on
# real stills: half the time of V_ENC, and after the final V_ENC pass the picture is as good (SSIM 0.9801 vs 0.9800).
V_ENC_WORK = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p", "-r", str(FPS)]
A_ENC = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]


def _scale() -> str:
    """Fill the video's frame (centre crop, never stretched)."""
    w, h = frame.size()
    return f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps={FPS},format=yuv420p"


def _oversized() -> str:
    """A still at twice the frame, filling it: room for a smooth move, and no stretching whatever its shape."""
    w, h = frame.size()
    return f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2}"


RUN_TIMEOUT = 3 * 3600      # seconds: no single FFmpeg step of a video takes this long; one that does has hung


def run(cmd: List[str], cwd: Optional[Path] = None, timeout: float = RUN_TIMEOUT) -> None:
    """Run FFmpeg. Pressing Stop ends it within a moment (instead of after the step), and a step that hangs is ended
    after `timeout`. A job already stopped before the step began still runs it (clean-up after a stop keeps working)."""
    from app.core import cancel
    stopped_before = cancel.stale()
    try:
        p = subprocess.Popen([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *cmd], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd)
    except OSError:
        provider_health.failure("FFmpeg")
        raise
    end = time.monotonic() + timeout
    try:
        while True:
            try:
                _, err = p.communicate(timeout=0.25)        # also keeps reading its output, so it never blocks on a full pipe
                break
            except subprocess.TimeoutExpired:
                if not stopped_before:
                    cancel.check()
                if time.monotonic() > end:
                    provider_health.failure("FFmpeg")
                    raise RuntimeError(f"ffmpeg did not finish in {timeout / 60:.0f} minutes and was stopped "
                                       f"(command: {' '.join(str(c) for c in cmd)[:600]})")
    except BaseException:
        p.kill()
        p.communicate()
        raise
    if p.returncode != 0:
        if p.returncode < 0 or any(s in err.lower() for s in ("no space left", "cannot allocate memory", "resource temporarily unavailable")):
            provider_health.failure("FFmpeg")
        used = " ".join(str(c) for c in cmd)
        raise RuntimeError(f"ffmpeg failed: {err.strip()[-1500:]}\n(command: {used[:600]})")


def _render(cmd: List[str], dst: Path, inputs: Sequence[Path]) -> None:
    """Run FFmpeg to make `dst`, unless `dst` was already made by exactly this command from exactly these input files
    (same bytes on disk by size and time). Re-assembling after changing the music, the subtitles or one scene then
    re-renders only what changed. The key file is removed before rendering and written after, so a half-made file is
    never taken for a finished one."""
    key_file = dst.with_name(dst.name + ".key")
    stamps = []
    try:
        for f in inputs:
            st = Path(f).stat()
            stamps.append([str(Path(f).resolve()), st.st_size, st.st_mtime_ns])
    except OSError:                  # an input that can't be read: no reuse, and FFmpeg says what is wrong
        key_file.unlink(missing_ok=True)
        return run(cmd)
    key = hashlib.sha256(json.dumps([FFMPEG, [str(c) for c in cmd], stamps]).encode()).hexdigest()
    try:
        if dst.exists() and key_file.read_text(encoding="utf-8") == key:
            return
    except OSError:
        pass
    key_file.unlink(missing_ok=True)
    run(cmd)
    key_file.write_text(key, encoding="utf-8")


def duration(path: Path) -> float:
    p = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True)
    return float(json.loads(p.stdout)["format"]["duration"])


def apply_pronunciations(text: str, fixes: Dict[str, str]) -> str:
    # longest first so "AI tools" wins over "AI"
    for src in sorted(fixes, key=len, reverse=True):
        if src.strip():
            text = re.sub(rf"(?<![\w]){re.escape(src)}(?![\w])", fixes[src], text)
    return text


def is_wide(path: Path) -> bool:
    """Is this picture or clip wider than tall? (False when it can't be read: nothing is judged on a guess.)"""
    p = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "json", str(path)], capture_output=True, text=True)
    try:
        s = json.loads(p.stdout)["streams"][0]
        return int(s["width"]) > int(s["height"])
    except (ValueError, KeyError, IndexError, TypeError):
        return False


def last_frame(clip: Path, out_png: Path) -> None:
    run(["-sseof", "-0.15", "-i", str(clip), "-frames:v", "1", "-update", "1", str(out_png)])


def normalize_clip(src: Path, dst: Path, seconds: float = 0.0) -> List[Path]:
    """Same size/fps/codec for every clip, Veo's own audio dropped (narration is the soundtrack). With `seconds` it
    is on screen exactly that long, while its own words are spoken: a longer clip is cut off at the end, and when the
    words outlast it its last frame carries on with a slow push in. Returns the file(s) in order."""
    frames = round(seconds * FPS)
    cut = ["-frames:v", str(frames)] if frames > 0 else []
    _render(["-i", str(src), "-an", "-vf", _scale(), *cut, *V_ENC_WORK, str(dst)], dst, [src])
    missing = frames - round(duration(dst) * FPS) if frames > 0 else 0
    if missing <= 0:
        return [dst]
    still, tail = dst.with_name(f"{dst.stem}-last.png"), dst.with_name(f"{dst.stem}-tail.mp4")
    _render(["-sseof", "-0.5", "-i", str(dst), "-update", "1", str(still)], still, [dst])   # ends holding the very last frame
    still_to_clip(still, (missing + 0.5) / FPS, tail, motion="in", amount=min(0.06, 0.02 * missing / FPS))
    return [dst, tail]


KEN_BURNS = ("in", "out", "right", "left")
KEN_BURNS_TALL = ("in", "up", "out", "down")       # a tall frame has room to tilt, very little to pan
# the planner's camera words (app/studio/assembly_guide.py CAMERAS) -> the move the editor performs
CAMERA_MOVE = {"push_in": "in", "pull_out": "out", "pan_left": "left", "pan_right": "right", "tilt_up": "up", "tilt_down": "down",
               "static": "static"}
# what a picture shows -> the move that serves it, when nobody named one (first match wins). Checked on the picture's own description.
_SCENE_MOVES = (
    ("up", ("temple", "tower", "statue", "palace", "fort ", "skyscraper", "minaret", "spire", "towering", "monument", "gopuram", "tall ")),
    ("in", ("close-up", "close up", "extreme close", "portrait", "face", "eyes", "tears", "document", "manuscript", "letter", "scroll",
            "map ", "clue", "symbol", "amulet", "gem", "stone", "talisman")),
    ("right", ("wide shot", "establishing", "landscape", "panorama", "aerial", "village", "street", "battlefield", "crowd", "skyline", "market")),
)


def kb_motion(motion_prompt: str, index: int, camera: Optional[str] = None, context: str = "", previous: Optional[str] = None) -> str:
    """The move for one still: the planner's `camera` when it set one, else the camera word in the motion text, else what the
    picture itself calls for (a temple tilts up, a face pushes in, a wide street pans), else a rotation that never repeats the
    previous move. Returns in | out | left | right | up | down | static."""
    if camera in CAMERA_MOVE:
        return CAMERA_MOVE[camera]
    m = (motion_prompt or "").lower()
    if any(k in m for k in ("tilt up", "tilts up", "crane up", "crane-up", "pans up", "rises to reveal")):
        return "up"
    if any(k in m for k in ("tilt down", "tilts down", "crane down", "crane-down", "pans down")):
        return "down"
    if any(k in m for k in ("static", "locked off", "locked-off", "holds still", "stays still", "no camera movement", "camera still")):
        return "static"
    if "pan left" in m or "pans left" in m:
        return "left"
    if "pan right" in m or "pans right" in m:
        return "right"
    if any(k in m for k in ("pull back", "pulls back", "zoom out", "zooms out", "pull out", "dolly out")):
        return "out"
    if any(k in m for k in ("push in", "push-in", "pushes in", "zoom in", "zooms in", "dolly in")):
        return "in"
    c = (context or "").lower()
    turns = KEN_BURNS_TALL if frame.vertical() else KEN_BURNS
    for move, words in _SCENE_MOVES:
        if c and any(w in c for w in words):
            if move == "right" and frame.vertical():
                move = "out"                                               # a wide place opens up; it is not panned
            if move == "right" and previous in ("right", "left"):
                return "left" if previous == "right" else "right"          # one clear direction at a time, alternating
            return move if move != previous else turns[index % len(turns)]
    pick = turns[index % len(turns)]
    return pick if pick != previous else turns[(index + 1) % len(turns)]


def _eased(frames: int) -> str:
    """Progress 0 -> 1 over the shot with ease-in and ease-out (smoothstep): a move starts gently and settles without a stop."""
    p = f"(on/{frames})"
    return f"({p}*{p}*(3-2*{p}))"


def still_to_clip(image: Path, seconds: float, dst: Path, motion: str = "in", amount: float = 0.12) -> None:
    """Animate a still with a smooth Ken Burns move: zoom in/out or pan left/right."""
    frames = max(1, int(seconds * FPS))
    p = _eased(frames)  # 0 → 1 over the shot, easing in and out
    mid_y = "ih/2-(ih/zoom/2)"
    still = round(min(0.02, amount / 4), 4)         # a 'static' shot still breathes a little, so it is never a frozen frame
    z, x, y = {
        "in":     (f"1+{amount}*{p}", "iw/2-(iw/zoom/2)", mid_y),
        "out":    (f"{1 + amount}-{amount}*{p}", "iw/2-(iw/zoom/2)", mid_y),
        "right":  (f"{1 + amount}", f"(iw-iw/zoom)*{p}", mid_y),
        "left":   (f"{1 + amount}", f"(iw-iw/zoom)*(1-{p})", mid_y),
        "up":     (f"{1 + amount}", "iw/2-(iw/zoom/2)", f"(ih-ih/zoom)*(1-{p})"),     # the view rises: top of the picture last
        "down":   (f"{1 + amount}", "iw/2-(iw/zoom/2)", f"(ih-ih/zoom)*{p}"),
        "static": (f"1+{still}*{p}", "iw/2-(iw/zoom/2)", mid_y),
    }.get(motion, (f"1+{amount}*{p}", "iw/2-(iw/zoom/2)", mid_y))
    # upscale first so the slow move is smooth (no pixel jitter)
    w, h = frame.size()
    vf = (f"{_oversized()},zoompan=z='{z}':x='{x}':y='{y}':"
          f"d={frames}:s={w}x{h}:fps={FPS},format=yuv420p")
    _render(["-loop", "1", "-i", str(image), "-vf", vf, "-frames:v", str(frames), *V_ENC_WORK, str(dst)], dst, [image])


def _punch(box: dict, amount: float, frames: int) -> Tuple[str, str, str]:
    """zoompan z/x/y for a punch-in framing on a focal box (x, y, w, h as 0-1), with a slow drift in."""
    span = max(box["w"], box["h"] * 0.9)
    z0 = min(1.4, max(1.15, 0.55 / max(span, 0.05)))     # ≤1.4x keeps a 1920px picture sharp
    p = _eased(frames)
    z = f"{z0:.3f}+{amount * 0.5:.3f}*{p}"
    cx, cy = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
    x = f"max(0,min(iw-iw/zoom,{cx:.4f}*iw-iw/zoom/2))"
    y = f"max(0,min(ih-ih/zoom,{cy:.4f}*ih-ih/zoom/2))"
    return z, x, y


def still_edit(image: Path, seconds: float, dst: Path, motion: str = "in", amount: float = 0.12,
               focus: Optional[List[dict]] = None, beat: float = 4.5) -> List[Path]:
    """A still edited like a pro would: if it stays on screen long, cut between framings of the same picture every
    ~`beat` seconds - the wide shot with its move, then punch-ins on the focal points (faces, the key object).
    A fresh view every few seconds holds attention at no extra picture cost. Returns the clip(s) in order."""
    outs = []
    for job in still_edit_jobs(image, seconds, dst, motion, amount, focus, beat):
        outs += job()
    return outs


def still_edit_jobs(image: Path, seconds: float, dst: Path, motion: str = "in", amount: float = 0.12,
                    focus: Optional[List[dict]] = None, beat: float = 4.5) -> List[Callable[[], List[Path]]]:
    """still_edit as separate renders, in order (each returns its clip): they don't depend on each other, so they
    may run side by side."""
    boxes = [b for b in (focus or []) if b.get("w", 1) < 0.85]
    n = min(4, max(1, round(seconds / beat))) if boxes else 1
    if n == 1:
        return [functools.partial(still_clip, image, seconds, dst, motion, amount)]
    jobs, left = [], seconds
    for i in range(n):
        secs = left if i == n - 1 else round(seconds / n, 3)
        left -= secs
        out = dst.with_name(f"{dst.stem}-{i}{dst.suffix}")
        if i == 0:
            jobs.append(functools.partial(still_clip, image, secs, out, motion, amount))
        else:
            jobs.append(functools.partial(_punch_clip, image, secs, out, boxes[(i - 1) % len(boxes)], amount))
    return jobs


def still_clip(image: Path, seconds: float, dst: Path, motion: str = "in", amount: float = 0.12) -> List[Path]:
    """still_to_clip, returning the clip made (the shape of every render job)."""
    still_to_clip(image, seconds, dst, motion, amount)
    return [dst]


def _punch_clip(image: Path, secs: float, out: Path, box: dict, amount: float) -> List[Path]:
    frames = max(1, int(secs * FPS))
    z, x, y = _punch(box, amount, frames)
    w, h = frame.size()
    vf = (f"{_oversized()},zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps={FPS},"
          "format=yuv420p")
    _render(["-loop", "1", "-i", str(image), "-vf", vf, "-frames:v", str(frames), *V_ENC_WORK, str(out)], out, [image])
    return [out]


def _concat_list(paths: List[Path], list_file: Path) -> None:
    list_file.write_text("".join(f"file '{p.resolve()}'\n" for p in paths), encoding="utf-8")


def mix_at(items: List[Tuple[Path, float, float]], dst: Path, total: float) -> None:
    """Place audio clips at given start times (seconds) with a volume each: [(path, start, volume)]."""
    args, chains = [], []
    for i, (path, start, vol) in enumerate(items):
        args += ["-i", str(path)]
        ms = int(max(0.0, start) * 1000)
        chains.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={ms}:all=1,"
                      f"volume={vol:.3f}[m{i}]")
    n = len(items)
    mix = "".join(f"[m{i}]" for i in range(n)) + (f"amix=inputs={n}:duration=longest:normalize=0" if n > 1 else "anull")
    chains.append(f"{mix},apad,atrim=duration={total:.3f}[out]")
    run([*args, "-filter_complex", ";".join(chains), "-map", "[out]", "-c:a", "pcm_s16le", str(dst)])


# The mix, like a broadcast documentary: the narrator always clearly on top, the rest always audible.
VOICE_LUFS = -16.0      # narration, every scene the same loudness
BED_LUFS = -28.0        # background sounds: ~12 dB under the voice
MUSIC_LUFS = -26.0      # music: ~10 dB under the voice
MASTER_LUFS = -15.0     # the finished video (YouTube plays at about -14)
MASTER_FILTER = f"loudnorm=I={MASTER_LUFS}:TP=-1.5:LRA=11,aresample=48000"
DUCK = "sidechaincompress=threshold=0.06:ratio=2:attack=80:release=700"   # ~3 dB dip while someone speaks


# quiet atmosphere layers: dark corners, and a fine moving grain on brightness only
LOOK_FILTERS = {"vignette": "vignette=angle=PI/6", "grain": "noise=c0s=5:c0f=t+u"}
# the grade of a video shot like a film (not an atmosphere layer): lifted blacks, held highlights, less saturation
GRADES = {"film": "curves=master='0/0.03 0.25/0.24 0.75/0.76 1/0.96',eq=saturation=0.86"}


def build_scene(clips: List[Path], audio: Path, total: float, dst: Path, fade: float = 0.35,
                bed: Optional[Path] = None, bed_volume: float = 0.2, sfx: Optional[Path] = None,
                sfx_volume: float = 1.0, fade_in: Optional[float] = None, fade_out: Optional[float] = None,
                in_color: str = "black", out_color: str = "black", dissolve_from: Optional[Path] = None,
                dissolve: float = 0.0, look: Sequence[str] = (), encode_again: bool = False) -> None:
    """Join a scene's clips, then trim/extend the picture to exactly match its narration (+pad).
    `bed` (background sounds for this scene) is mixed under the narration and ducks while someone speaks.
    `sfx` (this scene's sound effects track) sits on top, not ducked.
    Joins (the scene's length never changes): fade_in/fade_out seconds through in_color/out_color (0 = none), or
    `dissolve_from` (a picture: the last frame of the scene before) melting away over the first `dissolve` seconds.
    `look`: atmosphere layers from LOOK_FILTERS, applied under the fades.
    encode_again=True: the scene is encoded once more later (subtitles burned in), so it is made with the faster
    V_ENC_WORK; otherwise this encode is what the viewer sees."""
    list_file = dst.with_suffix(".txt")
    _concat_list(clips, list_file)
    fin = fade if fade_in is None else fade_in
    fout = fade if fade_out is None else fade_out
    melt = min(dissolve, total / 3) if dissolve_from else 0.0
    if melt:
        fin = 0.0
    picture = [f"tpad=stop_mode=clone:stop_duration={total + 2:.2f}", f"trim=duration={total:.3f}", "setpts=PTS-STARTPTS",
               *[{**GRADES, **LOOK_FILTERS}[x] for x in look]]
    fades = ([f"fade=t=in:st=0:d={fin}:color={in_color}"] if fin > 0 else []) + (
        [f"fade=t=out:st={max(0.0, total - fout):.3f}:d={fout}:color={out_color}"] if fout > 0 else [])
    audio_chain = (f"[1:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I={VOICE_LUFS}:TP=-1.5:LRA=11,"
                   f"aresample=48000,apad,atrim=duration={total:.3f},asetpts=PTS-STARTPTS")
    vf = f"[0:v]{','.join(picture + ([] if melt else fades))}"
    inputs = ["-f", "concat", "-safe", "0", "-i", str(list_file), "-i", str(audio)]
    mixes, k = ["[voice]"], 2
    if melt:
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{melt:.3f}", "-i", str(dissolve_from)]
        vf += (f"[base];[{k}:v]{_scale()},format=yuva420p,fade=t=out:st=0:d={melt:.3f}:alpha=1[old];"
               f"[base][old]overlay=eof_action=pass,{','.join(['format=yuv420p', *fades])}")
        k += 1
    vf += f"[v];{audio_chain}"
    if bed and bed_volume > 0:
        inputs += ["-i", str(bed)]
        vf += (f",asplit=2[voice][sc];"
               f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I={BED_LUFS}:TP=-6:LRA=15,"
               f"aresample=48000,apad,atrim=duration={total:.3f},volume={bed_volume:.3f}[bed];"
               f"[bed][sc]{DUCK}[duck]")
        mixes.append("[duck]")
        k += 1
    else:
        vf += "[voice]"
    if sfx and sfx_volume > 0:
        inputs += ["-i", str(sfx)]
        vf += (f";[{k}:a]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=duration={total:.3f},"
               f"volume={sfx_volume:.3f}[fx]")
        mixes.append("[fx]")
    vf += (f";{''.join(mixes)}amix=inputs={len(mixes)}:duration=first:normalize=0,alimiter=limit=0.94:level=disabled[a]"
           if len(mixes) > 1 else ";[voice]anull[a]")
    run([*inputs, "-filter_complex", vf, "-map", "[v]", "-map", "[a]", *(V_ENC_WORK if encode_again else V_ENC), *A_ENC,
         str(dst)])


def make_bed(layers: List[Tuple[Path, float]], seconds: float, dst: Path, fade: float = 1.0) -> None:
    """Loop each background layer to the scene's length, set its level, mix, fade in/out."""
    args, chains = [], []
    for i, (path, vol) in enumerate(layers):
        args += ["-stream_loop", "-1", "-i", str(path)]
        chains.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=duration={seconds:.3f},"
                      f"asetpts=PTS-STARTPTS,volume={vol:.3f}[l{i}]")
    n = len(layers)
    mix = "".join(f"[l{i}]" for i in range(n)) + (f"amix=inputs={n}:duration=longest:normalize=0" if n > 1 else "anull")
    f_out = max(0.0, seconds - fade)
    chains.append(f"{mix},afade=t=in:d={fade},afade=t=out:st={f_out:.3f}:d={fade}[out]")
    run([*args, "-filter_complex", ";".join(chains), "-map", "[out]", "-t", f"{seconds:.3f}",
         "-c:a", "pcm_s16le", str(dst)])


def apply_filter(wav: Path, af: str) -> None:
    """Run an audio filter on a file in place (e.g. reverb on a character's line)."""
    tmp = wav.with_suffix(".fx.wav")
    run(["-i", str(wav), "-af", af, str(tmp)])
    tmp.replace(wav)


def change_tempo(wav: Path, factor: float) -> None:
    """Speed narration up/down without changing pitch (genre pacing). 1.0 = unchanged."""
    if abs(factor - 1.0) < 0.005:
        return
    tmp = wav.with_suffix(".tempo.wav")
    run(["-i", str(wav), "-af", f"atempo={factor:.3f}", str(tmp)])
    tmp.replace(wav)


def concat_scenes(scenes: List[Path], dst: Path) -> None:
    list_file = dst.with_suffix(".txt")
    _concat_list(scenes, list_file)
    run(["-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy", "-movflags", "+faststart", str(dst)])


def keep_ranges(src: Path, ranges: List[Tuple[float, float]], dst: Path) -> None:
    """A copy of `src` with only these (start, end) seconds, in order (to leave out a part's own intro or ending)."""
    chains = []
    for i, (a, b) in enumerate(ranges):
        chains.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,setsar=1,fps={FPS},format=yuv420p[v{i}]")
        chains.append(f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,aresample=48000,"
                      f"aformat=channel_layouts=stereo[a{i}]")
    chains.append("".join(f"[v{i}][a{i}]" for i in range(len(ranges))) + f"concat=n={len(ranges)}:v=1:a=1[v][a]")
    run(["-i", str(src), "-filter_complex", ";".join(chains), "-map", "[v]", "-map", "[a]",
         *V_ENC, *A_ENC, "-movflags", "+faststart", str(dst)])


def mix_music(video: Path, music: Path, dst: Path, music_volume: float = 0.18, mastered: bool = False,
              swell: Optional[str] = None) -> None:
    """Loop background music under the narration (about 10 dB under the voice at the default level) and dip it
    gently (~3 dB) while someone speaks - it stays audible, the narrator stays clearly on top.
    music_volume is relative: 0.18 (the default) = the reference level; 0.36 = 6 dB louder; 0 = off.
    mastered=True also levels the mix as master() does, in the same pass (one sound encode less, same result).
    swell: a volume expression over time (app/media/swell.py) that raises the music in the pauses of intense scenes."""
    total = duration(video)
    gain = max(0.0, music_volume / 0.18)
    fc = (f"[0:a]asplit=2[voice][sc];"
          f"[1:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I={MUSIC_LUFS}:TP=-4:LRA=15,aresample=48000,"
          f"volume={gain:.3f}," + (f"volume='{swell}':eval=frame," if swell else "")
          + f"afade=t=in:d=2,afade=t=out:st={max(0, total - 3):.2f}:d=3[m];"
          f"[m][sc]{DUCK}[duck];"
          f"[voice][duck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
          f"alimiter=limit=0.94:level=disabled{',' + MASTER_FILTER if mastered else ''}[a]")
    run(["-i", str(video), "-stream_loop", "-1", "-i", str(music), "-filter_complex", fc,
         "-map", "0:v", "-map", "[a]", "-c:v", "copy", *A_ENC, "-t", f"{total:.3f}",
         "-movflags", "+faststart", str(dst)])


def master(video: Path, dst: Path) -> None:
    """The finished mix levelled to YouTube's loudness (picture copied, sound only)."""
    run(["-i", str(video), "-map", "0:v", "-map", "0:a", "-c:v", "copy",
         "-af", MASTER_FILTER, *A_ENC, "-movflags", "+faststart", str(dst)])


def burn_subtitles(video: Path, srt: Path, dst: Path) -> bool:
    if not BURN_SUBTITLES:
        return False
    # sizes are in libass' 288-line space: on a tall frame the same number is much bigger on screen, and the captions
    # sit above the app's buttons
    font_size, margin_v = (11, 70) if frame.vertical() else (20, 40)
    style = (f"FontName={SUBTITLE_FONT_NAME},FontSize={font_size},PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
             f"BorderStyle=1,Outline={1 if frame.vertical() else 2},Shadow=1,MarginV={margin_v}")
    # run inside the video folder so filter paths need no escaping
    run(["-i", video.name, "-vf", f"subtitles={srt.resolve()}:fontsdir={FONTS_DIR.resolve()}:force_style='{style}'",
         *V_ENC, "-c:a", "copy", "-movflags", "+faststart", str(dst.resolve())], cwd=video.parent)
    return True


# ---------------------------------------------------------------- subtitles

def _split_chunks(text: str, max_chars: int = 70) -> List[str]:
    sentences = [s.strip() for s in re.split(r"(?<=[।?!.])\s+", text.strip()) if s.strip()]
    chunks: List[str] = []
    for s in sentences:
        while len(s) > max_chars:
            cut = s.rfind(",", 0, max_chars)
            if cut < max_chars // 3:
                cut = s.rfind(" ", 0, max_chars)
            if cut <= 0:
                cut = max_chars
            chunks.append(s[:cut + 1].strip())
            s = s[cut + 1:].strip()
        if s:
            chunks.append(s)
    return chunks


def _ts(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def make_srt(scenes: List[dict], dst: Path, offset: float = 0.0, offset_from: float = 0.0) -> None:
    """scenes: [{narration_hi, start, speech}] - timing is spread by character count within each scene.
    offset shifts the cues from `offset_from` on (e.g. by the intro's length; a cold open before it stays put)."""
    lines, idx = [], 1
    for sc in scenes:
        chunks = _split_chunks(sc["narration_hi"], 40 if frame.vertical() else 70)     # a narrow frame: short cues
        total_chars = sum(len(c) for c in chunks) or 1
        t = sc["start"] + (offset if sc["start"] >= offset_from - 0.01 else 0.0)
        for c in chunks:
            d = sc["speech"] * len(c) / total_chars
            lines.append(f"{idx}\n{_ts(t)} --> {_ts(t + d)}\n{c}\n")
            idx += 1
            t += d
    dst.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------- thumbnail text

def thumbnail_with_text(bg: Path, text: str, dst: Path, size=(1280, 720)) -> bool:
    """Draw the title on the thumbnail. Hindi needs Devanagari shaping (Pillow+raqm or ffmpeg+libass); English doesn't.
    Landscape: left side, vertically centred. Portrait (Instagram/Status): centred, in the lower-middle,
    clear of the app's top/bottom bars."""
    W, H = size
    portrait = H > W
    if can_draw_text(text):           # EN: English lettering needs no Devanagari shaping
        from PIL import Image, ImageDraw, ImageFont
        img = Image.open(bg).convert("RGB").resize(size)
        draw = ImageDraw.Draw(img)
        # as large as fits: a long title shrinks and wraps again until every word and every line is inside the picture
        fs = int(W * 0.105 if portrait else H * 0.167)
        maxw = W * (0.86 if portrait else 0.48)
        room = H * (0.60 if portrait else 0.88)
        while True:
            font = ImageFont.truetype(str(TITLE_FONT_FILE), fs, layout_engine=text_layout())
            words, lines, cur = text.split(), [], ""
            for w in words:
                trial = (cur + " " + w).strip()
                if draw.textlength(trial, font=font) > maxw and cur:
                    lines.append(cur)
                    cur = w
                else:
                    cur = trial
            lines.append(cur)
            step = int(fs * 1.17)
            if fs <= 24 or (len(lines) * step <= room and all(draw.textlength(x, font=font) <= maxw for x in lines)):
                break
            fs = int(fs * 0.92)
        tall = len(lines) * step
        # portrait: from the lower middle, moved up as needed to stay above the app's bottom bar
        y = min(int(H * 0.60), int(H * 0.80) - tall) if portrait else (H - tall) // 2
        for line in lines:
            x = (W - draw.textlength(line, font=font)) / 2 if portrait else W * 0.04
            draw.text((x, y), line, font=font, fill=(255, 230, 0), stroke_width=max(6, fs // 15), stroke_fill=(0, 0, 0))
            y += step
        img.save(dst, "JPEG", quality=92)
        return True
    if BURN_SUBTITLES:  # libass available
        ass = dst.with_suffix(".ass")
        ass.write_text(
            f"[Script Info]\nPlayResX: {W}\nPlayResY: {H}\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
            + (f"Style: T,Mukta Bold,{int(W * 0.1)},&H0000E6FF,&H00000000,1,7,2,2,60,60,{int(H * 0.25)}\n\n[Events]\n"
               if portrait else "Style: T,Mukta Bold,110,&H0000E6FF,&H00000000,1,7,2,4,50,600,0\n\n[Events]\n") +
            "Format: Layer, Start, End, Style, Text\n"
            f"Dialogue: 0,0:00:00.00,0:00:05.00,T,{text}\n", encoding="utf-8")
        run(["-i", str(bg), "-vf", f"scale={W}:{H},subtitles={ass.resolve()}:fontsdir={FONTS_DIR.resolve()}",
             "-frames:v", "1", "-q:v", "2", str(dst)])
        return True
    return False


# ---------------------------------------------------------------- quality checks

def probe(path: Path) -> dict:
    p = subprocess.run([FFPROBE, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"ffprobe could not read {path.name}: {p.stderr.strip()[-300:]}")
    return json.loads(p.stdout)


def _analyse(path: Path, filters: List[str]) -> str:
    """Run analysis filters and return ffmpeg's log (where those filters print their results)."""
    p = subprocess.run([FFMPEG, "-hide_banner", "-nostats", "-i", str(path), *filters, "-f", "null", "-"],
                       capture_output=True, text=True)
    return p.stderr


def quality_check(video: Path, expected_seconds: float, requested_seconds: float,
                  stills: bool = False) -> List[dict]:
    """Automated checks on the assembled video. Each item: {name, ok, detail}."""
    checks: List[dict] = []
    info = probe(video)
    vs = [s for s in info["streams"] if s["codec_type"] == "video"]
    aus = [s for s in info["streams"] if s["codec_type"] == "audio"]
    dur = float(info["format"]["duration"])

    checks.append({"name": "Plays / decodes", "ok": bool(vs and aus),
                   "detail": f"{len(vs)} video + {len(aus)} audio stream(s)"})
    if vs:
        w, h = vs[0].get("width"), vs[0].get("height")
        want_w, want_h = frame.size()
        checks.append({"name": "Resolution / aspect ratio", "ok": (w, h) == (want_w, want_h),
                       "detail": f"{w}x{h} (expected {want_w}x{want_h}, {frame.aspect()})"})
    if frame.vertical():
        checks.append({"name": "Short enough for YouTube Shorts", "ok": dur <= frame.SHORTS_MAX_S + 0.5,
                       "detail": f"{dur:.0f}s (a vertical video is treated as a Short up to {frame.SHORTS_MAX_S}s)"})
    checks.append({"name": "Audio/video sync (length matches narration plan)", "ok": abs(dur - expected_seconds) < 1.0,
                   "detail": f"{dur:.1f}s actual vs {expected_seconds:.1f}s planned"})
    diff = dur - requested_seconds
    checks.append({"name": "Runtime vs requested", "ok": abs(diff) <= max(15.0, 0.15 * requested_seconds),
                   "detail": f"{dur:.0f}s vs {requested_seconds:.0f}s requested ({diff:+.0f}s). "
                             "Runtime follows the natural length of the approved narration."})

    log = _analyse(video, ["-vf", "blackdetect=d=0.6:pix_th=0.08", "-an"])
    blacks = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log)
    checks.append({"name": "No black frames", "ok": not blacks,
                   "detail": ", ".join(f"{float(a):.1f}-{float(b):.1f}s" for a, b in blacks) or "none found"})
    # stills mode moves slowly on purpose; only flag truly frozen picture there
    log = _analyse(video, ["-vf", f"freezedetect=n={0.0001 if stills else 0.001}:d=4", "-an"])
    frozen = re.findall(r"freeze_start: ([\d.]+)", log)
    checks.append({"name": "No long frozen frames (>4s)", "ok": not frozen,
                   "detail": ("frozen from " + ", ".join(f"{float(a):.1f}s" for a in frozen)
                              + " (usually a still-image fallback or held last frame)") if frozen else "none found"})
    log = _analyse(video, ["-af", "volumedetect", "-vn"])
    mx = re.search(r"max_volume: (-?[\d.]+) dB", log)
    mean = re.search(r"mean_volume: (-?[\d.]+) dB", log)
    if mx and mean:
        checks.append({"name": "No audio clipping", "ok": float(mx.group(1)) < -0.1,
                       "detail": f"peak {mx.group(1)} dB"})
        checks.append({"name": "Narration loud enough", "ok": float(mean.group(1)) > -35,
                       "detail": f"mean {mean.group(1)} dB"})
    log = _analyse(video, ["-af", "ebur128=peak=true", "-vn"])           # YouTube plays at about -14 LUFS: far off = too quiet or squashed
    lufs = re.findall(r"I:\s+(-?[\d.]+) LUFS", log)
    peak = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", log)
    if lufs:
        v = float(lufs[-1])
        checks.append({"name": "Overall loudness suits YouTube", "ok": -20.0 <= v <= -10.0,
                       "detail": f"{v:.1f} LUFS (YouTube plays at about -14; between -20 and -10 is fine)"
                                 + (f", true peak {peak[-1]} dB" if peak else "")})
    log = _analyse(video, ["-t", "6", "-af", "silencedetect=n=-50dB:d=1.5", "-vn"])
    dead = any(float(x) < 0.2 for x in re.findall(r"silence_start: (-?[\d.]+)", log))
    checks.append({"name": "Starts without dead air", "ok": not dead,
                   "detail": "the first 1.5 seconds are silent - viewers may think it is broken" if dead
                   else "sound begins in the first 1.5 seconds"})
    return checks


# ---------------------------------------------------------------- intro / ending videos

def has_audio(path: Path) -> bool:
    return any(st["codec_type"] == "audio" for st in probe(path)["streams"])


def is_portrait(path: Path) -> bool:
    """A video that is taller than it is wide (a phone's rotation flag counts)."""
    st = next((s for s in probe(path)["streams"] if s["codec_type"] == "video"), {})
    w, h = st.get("width") or 0, st.get("height") or 0
    turned = any(abs(int(x.get("rotation") or 0)) % 180 == 90 for x in st.get("side_data_list") or [])
    return (w > h) if turned else (h > w)


def check_video(path: Path) -> float:
    """Raise if the file isn't a playable video; return its duration."""
    info = probe(path)
    if not any(st["codec_type"] == "video" for st in info["streams"]):
        raise ValueError("That file has no video track")
    dur = float(info["format"].get("duration") or 0)
    if dur < 0.3:
        raise ValueError("That video is too short")
    return dur


def join_with_bumpers(before: List[Optional[Path]], main: Path, after: List[Optional[Path]], dst: Path) -> None:
    """`before` + main + `after` (the empty ones left out) → one file of the video's size at 30fps. Any size/fps/aspect
    is letterboxed to it; a part without sound gets silence so the audio track stays continuous."""
    segs = [p for p in (*before, main, *after) if p]
    args, chains = [], []
    for p in segs:
        args += ["-i", str(p)]
    n = len(segs)
    w, h = frame.size()
    for i, p in enumerate(segs):
        chains.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                      f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS},format=yuv420p[v{i}]")
        if has_audio(p):
            chains.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
        else:
            dur = duration(p)
            chains.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={dur:.3f}[a{i}]")
    chains.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]")
    run([*args, "-filter_complex", ";".join(chains), "-map", "[v]", "-map", "[a]",
         *V_ENC, *A_ENC, "-movflags", "+faststart", str(dst)])
