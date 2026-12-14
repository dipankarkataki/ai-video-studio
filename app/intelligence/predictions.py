"""The prediction ledger (T09): what the script review predicted, kept as it stood when the video was published.

project.json "prediction": {at, script_version, overall, hook, retention_30s, avg_view_percent, confidence, model,
reviewer_version, guidelines, frozen}. A later draft replaces it until the video is published (uploaded or linked to a
YouTube video); from then on it never changes, so it can be compared with what really happened.
"""
import time
from typing import Optional

from app.core import config
from app.studio import guidelines, storage

CHECKED_ENOUGH = 10          # until this many predictions have been compared with results, confidence is "uncalibrated"


def published(d: dict) -> bool:
    return bool(d.get("youtube_id") or (d.get("prediction") or {}).get("frozen")
                or any(isinstance(u, dict) and u.get("video_id") for u in (d.get("uploads") or {}).values()))


def _checked() -> int:
    """How many published videos have both a prediction and a measured result."""
    n = 0
    for row in storage.list_projects():
        try:
            pm = storage.load(row["slug"]).get("postmortem") or {}
        except (OSError, ValueError):
            continue
        n += pm.get("predicted_avg_pct") is not None and pm.get("real_avg_pct") is not None
    return n


def record(slug: str, impact: dict) -> Optional[dict]:
    """Store this draft's prediction, unless the video is already published."""
    if not impact or impact.get("avg_view_percent") is None:
        return None
    d = storage.load(slug)
    if published(d):
        return None
    got = {"at": time.time(), "script_version": d.get("script_version"),
           **{k: impact.get(k) for k in ("overall", "hook", "retention_30s", "avg_view_percent")},
           "confidence": "uncalibrated" if _checked() < CHECKED_ENOUGH else "measured",
           "model": config.GEMINI_TEXT_MODEL, "reviewer_version": guidelines.version("script.reviewer"),
           "guidelines": d.get("guidelines") or {}, "frozen": False}
    storage.update(slug, lambda x: x.__setitem__("prediction", got))
    return got


def freeze(slug: str) -> None:
    """Publication: the prediction stays as it is, also if the link is later removed."""
    def fn(d):
        if d.get("prediction"):
            d["prediction"]["frozen"] = True
    storage.update(slug, fn)


def of(d: dict) -> dict:
    """The prediction to compare a result with: the one kept at publication, else the last review's (older videos)."""
    return d.get("prediction") or (d.get("review") or {}).get("impact") or {}
