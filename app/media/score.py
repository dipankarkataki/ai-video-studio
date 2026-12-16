"""The studio's own soft background music, used only when you have no music file of your own. Made here from plain
tones, so there is nothing to license, download or credit. No AI call.

Each mood is a 32-second loop (workspace/studio-music/), made once. Every note that runs past the end wraps round to
the start, so it repeats without a join.
"""
import os
import uuid
import wave
from pathlib import Path

from app.core import config

DIR = config.ROOT / "workspace" / "studio-music"
RATE = 44100
CHORD_S = 8.0
TAIL_S = 2.5

# chords as MIDI note numbers; `every` = seconds between soft plucked notes; `pulse` = a slow low beat
MOODS = {
    "tense": {"chords": [[50, 53, 57], [46, 50, 53], [43, 46, 50], [45, 49, 52]], "every": 2.0, "pulse": 1.6},
    "sacred": {"chords": [[50, 57, 62], [50, 57, 62], [55, 59, 62], [50, 57, 62]], "every": 1.0, "pulse": 0},
    "calm": {"chords": [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]], "every": 1.0, "pulse": 0},
    "light": {"chords": [[60, 64, 67], [55, 59, 62], [57, 60, 64], [53, 57, 60]], "every": 0.5, "pulse": 0},
}
BY_GENRE = {"horror": "tense", "mystery": "tense", "devotional": "sacred", "kids": "light", "comedy": "light",
            "motivational": "light"}


def mood(genre: str) -> str:
    return BY_GENRE.get(genre, "calm")


def _make(name: str, path: Path) -> None:
    import numpy as np
    spec = MOODS[name]
    total = int(len(spec["chords"]) * CHORD_S * RATE)
    out = np.zeros(total)

    def put(at_s: float, wave_: "np.ndarray") -> None:
        np.add.at(out, (int(at_s * RATE) + np.arange(len(wave_))) % total, wave_)

    def time(seconds: float):
        return np.arange(int(seconds * RATE)) / RATE

    def hz(note: int) -> float:
        return 440.0 * 2 ** ((note - 69) / 12)

    for i, chord in enumerate(spec["chords"]):
        t = time(CHORD_S + TAIL_S)
        env = np.minimum(1.0, t / TAIL_S) * np.minimum(1.0, (t[-1] - t) / TAIL_S)
        for note in chord:
            f = hz(note - 12)
            tone = sum(a * np.sin(2 * np.pi * f * m * t) for m, a in ((1, 1.0), (1.003, 0.7), (2, 0.25), (3, 0.07)))
            put(i * CHORD_S, 0.11 * env * tone)
    for k in range(int(total / RATE / spec["every"])):
        at = k * spec["every"]
        chord = spec["chords"][int(at // CHORD_S) % len(spec["chords"])]
        t = time(1.6)
        f = hz(chord[(0, 2, 1, 2)[k % 4]])
        pluck = np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * 2 * f * t)
        put(at, 0.07 * np.exp(-t * 3.2) * np.minimum(1.0, t / 0.02) * pluck)
    if spec["pulse"]:
        t = time(0.7)
        beat = np.sin(2 * np.pi * 55 * t) * np.exp(-t * 7) * np.minimum(1.0, t / 0.02)
        for k in range(int(total / RATE / spec["pulse"])):
            put(k * spec["pulse"], 0.3 * beat)
    out *= 0.5 / max(1e-9, float(np.abs(out).max()))
    stereo = np.stack([out, np.roll(out, int(0.012 * RATE))], axis=1)     # a small delay on one side gives width
    part = path.with_name(f".{uuid.uuid4().hex}.wav")
    with wave.open(str(part), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((stereo * 32767).astype("<i2").tobytes())
    os.replace(part, path)


def track(genre: str) -> Path:
    """The loop for this genre, made the first time it is wanted."""
    name = mood(genre)
    path = DIR / f"studio-{name}-v1.wav"
    if not path.is_file():
        DIR.mkdir(parents=True, exist_ok=True)
        _make(name, path)
    return path
