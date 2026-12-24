"""Fit a talking clip to the studio's own voice. The video model speaks the line while it animates the face; that
sound is used only to find which moment of the clip goes with which moment of our recording, and is then thrown away.
The PICTURE is retimed (held or skipped frames) - the voice is never stretched. Runs on this computer, free."""
import json
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np

from app.core.config import FFMPEG, FFPROBE, FPS
from app.media.ffmpeg import V_ENC

RATE = 16000
HOP = 160                       # one analysis step = 10 ms
SLOWEST, FASTEST = 0.55, 1.8    # how much the picture may be slowed or hurried at any moment
GOOD_SCORE = 0.7                # below this the lips should be checked by eye
PAUSE = 0.3                     # a silence this long in our recording: the mouth waits for the voice


def sound(path: Path, start: float = 0.0, seconds: Optional[float] = None) -> np.ndarray:
    """The audio of a file (or a piece of it) as mono samples."""
    cut = (["-ss", f"{start:.3f}"] if start > 0 else []) + (["-t", f"{seconds:.3f}"] if seconds is not None else [])
    p = subprocess.run([FFMPEG, "-v", "error", *cut, "-i", str(path), "-vn", "-ac", "1", "-ar", str(RATE),
                        "-f", "f32le", "-"], capture_output=True)
    if p.returncode != 0 or not p.stdout:
        raise RuntimeError(f"No sound could be read from {path.name}: {p.stderr.decode(errors='replace')[-300:]}")
    return np.frombuffer(p.stdout, dtype=np.float32)


def loudness(y: np.ndarray, window: int = 640) -> np.ndarray:
    """RMS level every 10 ms."""
    pad = np.pad(y.astype(np.float64), (window // 2, window // 2))
    total = np.concatenate([[0.0], np.cumsum(pad * pad)])
    at = np.arange(0, len(y), HOP)
    return np.sqrt(np.maximum(total[at + window] - total[at], 0) / window)


def quiet_stretches(y: np.ndarray, least: float = 0.12) -> List[Tuple[float, float]]:
    """(start, end) seconds of every pause of at least `least` seconds."""
    level = loudness(y)
    low = level < max(1e-4, 0.02 * float(np.percentile(level, 98)))
    out, start = [], None
    for k, q in enumerate([*low, False]):
        if q and start is None:
            start = k
        elif not q and start is not None:
            if (k - start) * HOP / RATE >= least:
                out.append((start * HOP / RATE, k * HOP / RATE))
            start = None
    return out


def _features(y: np.ndarray) -> np.ndarray:
    """What is being said and how strongly, 10 ms at a time (mel cepstrum plus level), each row of unit length."""
    frame, size, mels = 400, 512, 40
    pad = np.pad(y.astype(np.float64), (frame // 2, frame))
    at = np.arange(0, len(y), HOP)
    spec = np.abs(np.fft.rfft(pad[at[:, None] + np.arange(frame)] * np.hanning(frame), size)) ** 2
    hz = 700 * (10 ** (np.linspace(0, 2595 * np.log10(1 + RATE / 2 / 700), mels + 2) / 2595) - 1)
    bins = np.linspace(0, RATE / 2, size // 2 + 1)
    bank = np.array([np.clip(np.minimum((bins - lo) / (mid - lo), (hi - bins) / (hi - mid)), 0, None)
                     for lo, mid, hi in zip(hz, hz[1:], hz[2:], strict=False)])
    logs = np.log(spec @ bank.T + 1e-8)
    cepstrum = logs @ np.cos(np.pi / mels * np.outer(np.arange(mels) + 0.5, np.arange(1, 20)))
    cepstrum = (cepstrum - cepstrum.mean(0)) / (cepstrum.std(0) + 1e-6)
    cepstrum /= np.linalg.norm(cepstrum, axis=1, keepdims=True) + 1e-9
    level = np.log(loudness(y)[:len(at)] + 1e-4)                  # so a pause matches a pause
    low, high = np.percentile(level, [10, 95])
    cepstrum = np.concatenate([cepstrum, np.clip((level - low) / (high - low + 1e-6), 0, 1.2)[:, None] - 0.5], 1)
    return cepstrum / (np.linalg.norm(cepstrum, axis=1, keepdims=True) + 1e-9)


def _align(ours: np.ndarray, theirs: np.ndarray) -> np.ndarray:
    """For every step of our recording, the step of the clip's sound that says the same thing (dynamic time warping,
    first word to first word and last to last)."""
    cost = (1.0 - ours @ theirs.T).tolist()
    n, m = len(cost), len(cost[0])
    total = [np.cumsum(cost[0]).tolist()]
    for i in range(1, n):
        above, row, line = total[-1], cost[i], [0.0] * m
        line[0] = above[0] + row[0]
        for j in range(1, m):
            line[j] = row[j] + min(above[j - 1], above[j], line[j - 1])
        total.append(line)
    i, j = n - 1, m - 1
    found = [[] for _ in range(n)]
    while True:
        found[i].append(j)
        if i == 0 and j == 0:
            break
        if i == 0:
            j -= 1
        elif j == 0:
            i -= 1
        else:
            i, j = min((total[i - 1][j - 1], i - 1, j - 1), (total[i - 1][j], i - 1, j), (total[i][j - 1], i, j - 1))[1:]
    return np.array([np.median(x) for x in found])


def _spoken(y: np.ndarray) -> Tuple[int, int]:
    """(first, end) step of the clip's sound that holds speech, without the silence before and after it."""
    level = loudness(y)
    loud = np.flatnonzero(level > 0.05 * float(np.percentile(level, 98)))
    if not len(loud):
        return 0, len(level)
    return max(0, int(loud[0]) - 3), min(len(level), int(loud[-1]) + 8)


def mapping(ours: np.ndarray, theirs: np.ndarray, speech: Tuple[float, float]) -> np.ndarray:
    """The clip's time (seconds) to show at every 10 ms of our recording. `speech` = where in our recording the
    character talks; before and after it the clip simply runs on at its own speed."""
    step = HOP / RATE
    count = int(np.ceil(len(ours) / HOP))
    a = min(max(0, int(speech[0] / step)), count - 2)
    b = max(a + 2, min(int(np.ceil(speech[1] / step)), count))
    mine = _features(ours[a * HOP:b * HOP])
    talking = np.ones(len(mine), dtype=bool)
    for start, end in quiet_stretches(ours[a * HOP:b * HOP], PAUSE):    # the model often speaks straight through these
        talking[int(start / step):int(end / step)] = False
    if talking.sum() < 2:
        talking[:] = True
    lo, hi = _spoken(theirs)
    want = _align(mine[talking], _features(theirs)[lo:hi]) + lo
    if len(want) > 17:
        want = np.convolve(np.pad(want, 8, mode="edge"), np.ones(17) / 17, mode="valid")
    path = [float(want[0])]
    for v in want[1:]:
        path.append(float(np.clip(v, path[-1] + SLOWEST, path[-1] + FASTEST)))
    # in a pause the picture holds; otherwise it follows the path
    inside = np.array(path)[np.maximum(np.cumsum(talking) - 1, 0)] * step
    before = inside[0] - step * np.arange(a, 0, -1)
    after = inside[-1] + step * np.arange(1, count - a - len(inside) + 1)
    return np.clip(np.concatenate([before, inside, after]), 0, len(theirs) / RATE)


def match(ours: np.ndarray, theirs: np.ndarray, times: np.ndarray, speech: Tuple[float, float]) -> float:
    """How well the clip's mouth follows our words, 0-1: the loudness of our recording against that of the clip's own
    sound at the moments now shown. A rough guide, not a verdict."""
    a, b = int(speech[0] * RATE / HOP), int(speech[1] * RATE / HOP)
    mine, other = loudness(ours)[a:b], loudness(theirs)
    shown = np.interp(times[a:b], np.arange(len(other)) * HOP / RATE, other)
    n = min(len(mine), len(shown))
    if n < 10 or mine[:n].std() == 0 or shown[:n].std() == 0:
        return 0.0
    return round(max(0.0, float(np.corrcoef(mine[:n], shown[:n])[0, 1])), 2)


def _video_shape(path: Path) -> Tuple[int, int, float]:
    p = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate", "-of", "json", str(path)], capture_output=True, text=True)
    s = json.loads(p.stdout)["streams"][0]
    top, _, bottom = s["r_frame_rate"].partition("/")
    return int(s["width"]), int(s["height"]), float(top) / float(bottom or 1)


def fit(clip: Path, voice: np.ndarray, out: Path, speech: Tuple[float, float]) -> float:
    """Write `out`: the clip's picture (no sound), exactly as long as `voice`, with its mouth moved in time with it.
    Returns the match score."""
    theirs = sound(clip)
    times = mapping(voice, theirs, speech)
    width, height, fps = _video_shape(clip)
    raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(clip), "-an", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    size = width * height * 3 // 2
    have = len(raw) // size
    frames = max(1, round(len(voice) / RATE * FPS))
    shown = np.interp(np.arange(frames) / FPS, np.arange(len(times)) * HOP / RATE, times)
    picks = np.clip(np.round(shown * fps).astype(int), 0, have - 1)
    out.parent.mkdir(parents=True, exist_ok=True)
    p = subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s",
                        f"{width}x{height}", "-r", str(FPS), "-i", "-", *V_ENC, str(out)],
                       input=b"".join(raw[k * size:(k + 1) * size] for k in picks), capture_output=True)
    if p.returncode != 0:
        raise RuntimeError(f"The talking clip could not be written: {p.stderr.decode(errors='replace')[-500:]}")
    return match(voice, theirs, times, speech)
