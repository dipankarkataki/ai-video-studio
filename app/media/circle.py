"""A round picture-in-picture in the corner of a video (the narrator circle). Runs on this computer, free.

The circle is drawn as one small transparent track as long as the video - empty where it is hidden - and laid over the
video in one pass. Inside one appearance the clips sit on a still of the narrator; each melts in and out over that
still, so one clip passes into the next without a hard cut."""
from pathlib import Path
from typing import List, Tuple

from PIL import Image, ImageDraw

from app.core.config import FPS
from app.media import ffmpeg as media
from app.media.lipfit import _video_shape

ALPHA = ["-c:v", "ffv1", "-pix_fmt", "yuva420p", "-r", str(FPS)]


def place(width: int, height: int, share: float, margin: float, vertical: bool) -> Tuple[int, int, int]:
    """(diameter, x, y) of the circle in a video of this size: bottom right; on a tall video above the phone's buttons."""
    d = int(round(width * share / 2)) * 2
    m = int(round(width * margin))
    y = height - d - (int(round(height * 0.12)) if vertical else m)
    return d, width - d - m, y


def shapes(d: int, folder: Path) -> Tuple[Path, Path]:
    """The circle's mask and its thin light ring, drawn large and scaled down so the edge is smooth."""
    big, ring_w = d * 4, max(4, int(d * 4 * 0.03))
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, big - 1, big - 1), fill=255)
    ring = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse((ring_w // 2, ring_w // 2, big - 1 - ring_w // 2, big - 1 - ring_w // 2),
                                 outline=(255, 248, 235, 235), width=ring_w)
    folder.mkdir(parents=True, exist_ok=True)
    m, r = folder / f"circle-mask-{d}.png", folder / f"circle-ring-{d}.png"
    mask.resize((d, d), Image.LANCZOS).save(m)
    ring.resize((d, d), Image.LANCZOS).save(r)
    return m, r


def _square(d: int) -> str:
    return f"crop='min(iw,ih)':'min(iw,ih)',scale={d}:{d},setsar=1,fps={FPS}"


def _appearance(still: Path, clips: List[Tuple[Path, float]], frames: int, d: int, mask: Path, ring: Path,
                fade: float, cross: float, out: Path) -> None:
    """One appearance of the circle, `frames` long: the clips (file, start in seconds) over the still, round, ringed,
    fading in and out."""
    seconds = frames / FPS
    cmd = ["-loop", "1", "-framerate", str(FPS), "-t", f"{seconds + 0.5:.3f}", "-i", str(still)]
    for f, _ in clips:
        cmd += ["-i", str(f)]
    cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{seconds + 0.5:.3f}", "-i", str(mask),
            "-loop", "1", "-framerate", str(FPS), "-t", f"{seconds + 0.5:.3f}", "-i", str(ring)]
    n = len(clips)
    graph = [f"[0:v]{_square(d)},format=rgba[b0]"]
    for k, (f, at) in enumerate(clips, 1):
        length = media.duration(f)
        graph.append(f"[{k}:v]{_square(d)},format=rgba,fade=t=in:st=0:d={cross}:alpha=1,"
                     f"fade=t=out:st={max(0.0, length - cross):.3f}:d={cross}:alpha=1,"
                     f"setpts=PTS-STARTPTS+{at:.3f}/TB[c{k}]")
        graph.append(f"[b{k - 1}][c{k}]overlay=0:0:eof_action=pass:format=auto[b{k}]")
    graph.append(f"[{n + 1}:v]format=gray,scale={d}:{d}[m]")
    graph.append(f"[b{n}][m]alphamerge[r]")
    graph.append(f"[{n + 2}:v]format=rgba[ring]")
    graph.append(f"[r][ring]overlay=0:0:format=auto,fade=t=in:st=0:d={fade}:alpha=1,"
                 f"fade=t=out:st={max(0.0, seconds - fade):.3f}:d={fade}:alpha=1,format=yuva420p[v]")
    media.run([*cmd, "-filter_complex", ";".join(graph), "-map", "[v]", "-frames:v", str(frames), *ALPHA, str(out)])


def _empty(frames: int, d: int, out: Path) -> None:
    media.run(["-f", "lavfi", "-i", f"color=c=black@0.0:s={d}x{d}:r={FPS},format=yuva420p",
               "-frames:v", str(frames), *ALPHA, str(out)])


def apply(video: Path, appearances: List[dict], still: Path, out: Path, work: Path, share: float, margin: float,
          vertical: bool, fade: float = 0.25, cross: float = 0.2) -> int:
    """Write `out`: `video` with the circle laid over it. appearances = [{start, end, clips: [(file, start)]}] in the
    video's seconds (clip starts inside their appearance). The sound is copied untouched. Returns the diameter."""
    width, height, _ = _video_shape(video)
    d, x, y = place(width, height, share, margin, vertical)
    mask, ring = shapes(d, work)
    total = round(media.duration(video) * FPS)
    parts, at = [], 0
    for i, ap in enumerate(sorted(appearances, key=lambda a: a["start"])):
        a, b = max(at, round(ap["start"] * FPS)), min(total, round(ap["end"] * FPS))
        if b - a < FPS // 2:                      # under half a second: not worth showing
            continue
        if a > at:
            parts.append(work / f"circle-gap-{i:03}.mkv")
            _empty(a - at, d, parts[-1])
        parts.append(work / f"circle-{i:03}.mkv")
        _appearance(still, ap["clips"], b - a, d, mask, ring, fade, cross, parts[-1])
        at = b
    if not parts:
        raise RuntimeError("nothing to show in the circle")
    if total > at:
        parts.append(work / "circle-gap-end.mkv")
        _empty(total - at, d, parts[-1])
    listing = work / "circle-track.txt"
    listing.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
    track = work / "circle-track.mkv"
    media.run(["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(track)])
    media.run(["-i", str(video), "-i", str(track), "-filter_complex",
               f"[1:v]setpts=PTS-STARTPTS[o];[0:v][o]overlay={x}:{y}:eof_action=pass:format=auto[v]",
               "-map", "[v]", "-map", "0:a?", *media.V_ENC, "-c:a", "copy", "-movflags", "+faststart", str(out)])
    return d
