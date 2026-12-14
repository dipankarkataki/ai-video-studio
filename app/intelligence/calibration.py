"""Prediction against outcome (T26): how far the script review's "share watched" was from what YouTube measured.

Counted in code from your own linked videos. Under ENOUGH videos nothing is corrected. A correction is the median miss
of your videos, and it is offered only if, tried on each video with that video left out, it lands closer than the raw
prediction did. The stored prediction is never changed: the corrected figure is shown beside it.
"""
import statistics
from typing import List, Optional

from app.intelligence import predictions
from app.studio import growth, guidelines, storage, youtube

ENOUGH = predictions.CHECKED_ENOUGH      # videos with both figures before a correction is offered
WORTH_RAISING = 5.0                      # a miss of this many points is raised as a concern about the reviewer


def pairs(cid: Optional[str] = None) -> List[dict]:
    """Videos of the channel (all channels if none) that have both a prediction and a measured result."""
    with growth.scope(cid):
        measured = {v.get("id"): v for v in youtube.data().get("videos", [])}
    out = []
    for row in storage.list_projects():
        try:
            d = storage.load(row["slug"])
        except (OSError, ValueError):
            continue
        if cid and (d.get("settings") or {}).get("channel_id") != cid:
            continue
        v = measured.get(d.get("youtube_id")) or {}
        real = (v.get("a") or {}).get("avg_pct")
        if real is None:
            real = (d.get("postmortem") or {}).get("real_avg_pct")
        predicted = predictions.of(d).get("avg_view_percent")
        if predicted is None or real is None:
            continue
        out.append({"slug": d["slug"], "title": (d.get("script") or {}).get("title_hi") or d.get("topic"),
                    "genre": (d.get("settings") or {}).get("genre"), "predicted": float(predicted), "real": float(real),
                    "published": v.get("published"), "minutes": float((d.get("final") or {}).get("duration") or 0) / 60})
    return sorted(out, key=lambda r: r["published"] or "")


def _mean_abs(misses: List[float]) -> Optional[float]:
    return round(sum(abs(x) for x in misses) / len(misses), 2) if misses else None


def report(cid: Optional[str] = None) -> dict:
    rows = pairs(cid)
    misses = [r["real"] - r["predicted"] for r in rows]          # negative: the review promised too much
    out = {"videos": len(rows), "needed": ENOUGH, "typical_miss": round(statistics.median(misses), 2) if misses else None,
           "error": _mean_abs(misses), "corrected_error": None, "shift": None, "rows": rows[-30:],
           "genres": [{"genre": g or "unknown", "videos": len(m), "typical_miss": round(statistics.median(m), 2)}
                      for g, m in sorted(_by_genre(rows).items(), key=lambda x: str(x[0]))]}
    if len(rows) < ENOUGH:
        return {**out, "state": "not enough videos"}
    left_out = [misses[i] - statistics.median(misses[:i] + misses[i + 1:]) for i in range(len(misses))]
    out["corrected_error"] = _mean_abs(left_out)
    if out["corrected_error"] >= out["error"]:
        return {**out, "state": "a correction would not help"}
    return {**out, "state": "corrected", "shift": out["typical_miss"]}


def _by_genre(rows: List[dict]) -> dict:
    got: dict = {}
    for r in rows:
        got.setdefault(r["genre"], []).append(r["real"] - r["predicted"])
    return got


def correct(predicted: Optional[float], got: dict) -> Optional[float]:
    """The prediction moved by the channel's usual miss; None if there is nothing sound to move it by."""
    if predicted is None or got.get("shift") is None:
        return None
    return round(min(100.0, max(0.0, predicted + got["shift"])), 1)


def raise_concern(got: dict) -> bool:
    """A large, steady miss is noted against the reviewer's instruction (free; nothing changes without you)."""
    if got.get("shift") is None or abs(got["shift"]) < WORTH_RAISING:
        return False
    way = "higher" if got["shift"] < 0 else "lower"
    guidelines.add_concern(
        "script.reviewer", f"Its predicted share watched is usually {way} than what YouTube then measures for this channel.",
        f"typical miss {got['shift']:+} points over {got['videos']} videos", by="studio", bump=False)
    return True
