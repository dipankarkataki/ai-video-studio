"""Video autopsy (T21): one published video against your others. Every claim carries the number it rests on and what it
was compared with; a figure YouTube did not give is listed as not available. Counted in code - no AI, no guessing.
"""
import statistics
from typing import List, Optional

from app.media import frame
from app.intelligence import evidence, predictions
from app.studio import growth, storage, youtube

ENOUGH = 3              # other videos needed before a figure is compared with "your usual"
NEAR = 0.1              # within a tenth of the usual is "about the same"


def _usual(others: List[Optional[float]]) -> Optional[float]:
    got = [x for x in others if x is not None]
    return statistics.median(got) if len(got) >= ENOUGH else None


def _claim(key: str, label: str, value: Optional[float], others: list, unit: str = "") -> dict:
    """value against the median of the other videos."""
    out = {"key": key, "label": label, "value": value, "unit": unit, "usual": None, "compared_with": 0, "verdict": "not available"}
    if value is None:
        return out
    usual = _usual(others)
    out["compared_with"] = len([x for x in others if x is not None])
    if usual is None:
        return {**out, "verdict": "too few videos to compare"}
    gap = (value - usual) / usual if usual else (0.0 if value == usual else 1.0)
    return {**out, "usual": round(usual, 2), "verdict": "about your usual" if abs(gap) <= NEAR else "above your usual" if gap > 0
            else "below your usual"}


def _figures(v: dict) -> dict:
    a, story = v.get("a") or {}, growth.retention_story(v, None)
    reach = v.get("reach") or {}
    lost = a.get("subs_lost")
    status = v.get("subscribed") or {}
    total = sum(status.values())
    net = a.get("subs") - (lost or 0) if a.get("subs") is not None else None
    return {"avg_pct": a.get("avg_pct"), "at_30s": story.get("at_30s"),
            "ctr": round(100 * reach["ctr"], 2) if reach.get("ctr") is not None else None,
            "subs_per_1000": evidence.subs_per_1000(net, a.get("views")),
            "new_viewers": round(100 * status.get("UNSUBSCRIBED", 0) / total, 1) if total else None,
            "views": a.get("views", v.get("views"))}


LABELS = [("views", "Views", ""), ("ctr", "Thumbnail click-through", "%"), ("at_30s", "Still watching at 30 s", "%"),
          ("avg_pct", "Average watched", "%"), ("subs_per_1000", "Subscribers per 1,000 views (net)", ""),
          ("new_viewers", "Views from people not subscribed", "%")]


def build(video_id: str) -> dict:
    """The autopsy of one video of the channel in scope. KeyError if YouTube data has no such video."""
    videos = youtube.data().get("videos", [])
    v = next((x for x in videos if x.get("id") == video_id), None)
    if not v:
        raise KeyError(video_id)
    kind = bool(v.get("short"))
    shape = frame.of_upload(v)
    others = [_figures(x) for x in videos if x.get("id") != video_id and bool(x.get("short")) == kind
              and frame.of_upload(x) == shape]                                              # like with like
    mine = _figures(v)
    claims = [_claim(k, label, mine[k], [o[k] for o in others], unit) for k, label, unit in LABELS]
    d = None
    for row in storage.list_projects():
        p = storage.load(row["slug"])
        if p.get("youtube_id") == video_id:
            d = p
            break
    drops = sorted(growth.scene_drops(v, d), key=lambda x: -x["lost_pct"])[:3] if d else []
    predicted = predictions.of(d or {}).get("avg_view_percent")
    traffic = v.get("traffic")
    total = sum(n for _, n in traffic or [])
    return {
        "id": video_id, "title": v.get("title"), "published": v.get("published"), "short": kind,
        "slug": d["slug"] if d else None, "claims": claims,
        "drops": [{"scene": x["scene"], "at_s": x["start_s"], "lost_points": x["lost_pct"], "text": x["text"][:160]} for x in drops],
        "traffic": [{"source": s, "views": n, "share": round(100 * n / total, 1)} for s, n in (traffic or [])[:5]] if total else None,
        "prediction": {"predicted": predicted, "real": mine["avg_pct"],
                       "gap": round(mine["avg_pct"] - predicted, 1) if predicted is not None and mine["avg_pct"] is not None else None},
        "definitions": youtube.DEFINITIONS, "synced_at": youtube.data().get("synced_at"),
    }
