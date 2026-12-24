"""Music that rises in the pauses of intense scenes (milestone MS, 24 Dec 2026). Free word rules, no AI call.

While someone speaks, the music stays where it always was: about 10 dB under the voice, dipping a little more under each
word. In an INTENSE scene (dread, a chase, a reveal, a battle) the silence between two lines is where the music should
take over: in every pause of at least MIN_GAP seconds it rises by the video's setting (MUSIC_SWELL_DB, 6 dB by
default) with smooth ramps, and is back at its usual level before the next word. Calm scenes are mixed as before.

A scene is intense from what the studio already knows about it: the mood the sound designer gave it, the delivery of
its lines (urgent, gasps, scared, menacing…) and a loud sound effect with a deliberate pause.
"""
import re
from typing import List, Optional, Sequence, Tuple

MIN_GAP = 0.8         # seconds of silence between two lines before the music may rise
LEAD = 0.15           # after the last word: a breath before the rise starts
TAIL = 0.3            # the music is back at its usual level this long before the next word
RAMP = 0.5            # seconds to rise, and to fall back
DEFAULT_DB = 6.0

_INTENSE = re.compile(
    r"\b(dread\w*|terror|terrif\w*|horror|horrif\w*|fear\w*|panic\w*|danger\w*|menac\w*|threat\w*|shock\w*|"
    r"suspense\w*|tense|tension|climax\w*|chill\w*|eerie|sinister|ominous|haunt\w*|curse\w*|doom\w*|spectral|"
    r"nightmare\w*|scream\w*|attack\w*|battle\w*|war|fury|rage|desperat\w*|frantic|chase\w*|reveal\w*|"
    r"revelation|confront\w*|violent|deadly|intense|epic)\b", re.I)
HEAVY_DELIVERY = {"urgent", "gasps", "scared", "menacing", "nervous", "crying"}
LOUD_SFX = 0.85       # a sound effect this loud with a pause of its own is a moment that should land


def intense(scene: dict) -> bool:
    """Is this scene a tense, frightening or climactic moment?"""
    mood = str((scene.get("sound") or {}).get("mood") or "")
    if _INTENSE.search(mood):
        return True
    beats = scene.get("beats") or []
    if any(b.get("kind") == "line" and b.get("emotion") in HEAVY_DELIVERY for b in beats):
        return True
    return any(b.get("kind") == "sfx" and float(b.get("volume") or 0) >= LOUD_SFX and float(b.get("pause") or 0) >= 0.5
               for b in beats)


def windows(lines: Sequence[Tuple[float, float]], spans: Sequence[Tuple[float, float, bool]],
            total: float) -> List[Tuple[float, float]]:
    """The stretches where the music rises: [(start, end)] in seconds of the story.
    lines: (start, end) of every spoken line, in story time. spans: (start, end, intense) of every scene.
    A pause counts when it lies in an intense scene (or leads into one), and is at least MIN_GAP long."""
    said = sorted((a, b) for a, b in lines if b > a)
    edges = [0.0] + [x for ab in said for x in ab] + [total]
    out = []
    for k in range(0, len(edges), 2):          # (end of one line, start of the next), from the story's start to its end
        a, b = edges[k], edges[k + 1] if k + 1 < len(edges) else total
        if b - a < MIN_GAP:
            continue
        mid = (a + b) / 2
        here = next((s for s in spans if s[0] <= mid < s[1]), None)
        after = next((s for s in spans if s[0] <= b < s[1]), None)
        if not ((here and here[2]) or (after and after[2] and b < total)):
            continue
        start, end = a + (LEAD if k else 0.0), b - (TAIL if b < total else 0.0)
        if end - start >= 2 * 0.1:
            out.append((round(start, 3), round(end, 3)))
    return out


def gain_expr(wins: Sequence[Tuple[float, float]], db: float) -> Optional[str]:
    """An FFmpeg `volume` expression (eval=frame) for the music: 1 outside the windows, rising smoothly to +db inside.
    None when there is nothing to raise."""
    if not wins or db <= 0:
        return None
    k = 10 ** (db / 20) - 1
    terms = []
    for a, b in wins:
        r = max(0.1, min(RAMP, (b - a) / 2))
        terms.append(f"clip((t-{a:.3f})/{r:.3f},0,1)*clip(({b:.3f}-t)/{r:.3f},0,1)")
    return f"1+{k:.4f}*({'+'.join(terms)})"


def setting(d: dict) -> float:
    """The video's swell in dB. A video made before this setting existed keeps its old mix (0); a new one keeps the
    value it was created with."""
    from app.studio import prefs
    snap = ((d or {}).get("settings") or {}).get("studio")
    if snap and "MUSIC_SWELL_DB" not in snap:
        return 0.0
    try:
        return max(0.0, float(prefs.for_video(d, "MUSIC_SWELL_DB") or 0))
    except (TypeError, ValueError):
        return 0.0
