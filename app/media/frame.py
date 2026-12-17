"""The shape of a video: horizontal (16:9) or vertical (9:16, Shorts and Reels).

A video keeps the shape it was created with (settings["orientation"]). One made before this setting existed has none
and is horizontal, so nothing already made ever changes. The job running a video's step sets the shape for the code
below it (`use`); code that already holds the project asks it directly (`of`)."""
import contextvars
from contextlib import contextmanager
from typing import Optional, Tuple

from app.core.config import HEIGHT, WIDTH

HORIZONTAL, VERTICAL = "horizontal", "vertical"
ORIENTATIONS = (HORIZONTAL, VERTICAL)
SHORTS_MAX_S = 180          # YouTube treats a vertical video as a Short up to 3 minutes

_current: contextvars.ContextVar = contextvars.ContextVar("video_orientation", default=HORIZONTAL)


def of(d: Optional[dict]) -> str:
    """The shape this video was created with."""
    return VERTICAL if ((d or {}).get("settings") or {}).get("orientation") == VERTICAL else HORIZONTAL


@contextmanager
def use(orientation: str):
    token = _current.set(VERTICAL if orientation == VERTICAL else HORIZONTAL)
    try:
        yield
    finally:
        _current.reset(token)


def vertical() -> bool:
    return _current.get() == VERTICAL


def of_upload(v: dict, project: Optional[dict] = None) -> str:
    """The shape of a video on YouTube: its pixels as synced; else the project it was made from; else a Short is tall."""
    if v.get("shape") in ORIENTATIONS:
        return v["shape"]
    if project is not None:
        return of(project)
    return VERTICAL if v.get("short") else HORIZONTAL


def aspect(d: Optional[dict] = None) -> str:
    """"9:16" or "16:9": of this video, else of the step that is running."""
    return "9:16" if (of(d) if d is not None else _current.get()) == VERTICAL else "16:9"


def size(ratio: str = "") -> Tuple[int, int]:
    """(width, height) in pixels for "9:16" / "16:9" (default: the step that is running)."""
    tall = ratio == "9:16" if ratio else vertical()
    return (HEIGHT, WIDTH) if tall else (WIDTH, HEIGHT)


# added to what every AI step is told about the video (never for horizontal: those prompts stay exactly as before)
SCRIPT_NOTE = ("THIS VIDEO IS VERTICAL 9:16 (1080x1920, watched on a phone held upright - YouTube Shorts / Reels). This "
               "overrides any mention of 16:9 or 1920x1080. Compose every picture for a tall frame: one clear subject, "
               "medium shots and close-ups over wide vistas, people stacked in depth rather than side by side; keep "
               "faces and key objects in the middle, clear of the top 15% and the bottom 25% where the app's buttons "
               "and the captions sit. Prefer tilt, push-in and pull-out to sideways pans.")
PICTURE_NOTE = ("Vertical 9:16 composition for a phone held upright: the main subject and faces in the central area, "
                "clear of the top 15% and the bottom 25%. Fill the tall frame from top to bottom with the scene itself (no "
                "bands, borders or empty halves). Unless the scene asks for an extreme close-up, frame it as a medium or "
                "waist-up shot with room around the head, so it never feels zoomed in. Use the "
                "scene's own light sources to separate the face and key object clearly from the background.")
