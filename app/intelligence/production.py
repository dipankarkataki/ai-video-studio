"""Production learning (PE6): how each finished video was made and how it then did.

A video's facts are counted from what the studio already holds and kept on the video at final approval
(project.json "production"). Comparisons are only made with enough videos: under MINIMUM a figure reads "not enough
data", and a change is called better only when later videos beat the earlier ones by a clear margin. Nothing here calls
an AI, and none of it is advice on its own - a handful of videos proves little.
"""
import statistics
import time
from typing import List, Optional

from app.core import costs
from app.studio import assets, growth, storage, youtube

MINIMUM = 5             # videos with a figure before anything is concluded from it
CLEAR = 0.05            # a difference smaller than this share is "no clear change"
METRICS = [  # key, label, higher is better
    ("usd_per_minute", "Cost per finished minute", False),
    ("redraw_rate", "Pictures redrawn by the inspector", False),
    ("takes_per_shot", "Takes per picture", False),
    ("hours", "Hours from start to approval", False),
    ("avg_pct", "Average % watched", True),
]


def facts(d: dict) -> Optional[dict]:
    """How one video was made. None until it is finished."""
    final = d.get("final") or {}
    if d.get("stage") != "done" or not final.get("video"):
        return None
    slug = d["slug"]
    parts = [p["slug"] for p in (d.get("series") or {}).get("parts", []) if p.get("slug")]
    docs = [d] + [storage.load(p) for p in parts if (storage.project_dir(p) / "project.json").exists()]
    shots = [sh for x in docs for sc in (x.get("script") or {}).get("scenes", []) for sh in sc.get("shots") or []]
    checked = [sh for sh in shots if (sh.get("qa") or {}).get("checked", "ok" in (sh.get("qa") or {}))]
    takes = 0
    for x in docs:
        takes += sum(1 for a in assets.records(x["slug"]) if a.get("type") == "picture" and a.get("shot") and a.get("made"))
    minutes = sum(float(x.get("final", {}).get("duration") or 0) for x in [d]) / 60
    usd = costs.video_counted(slug)
    uncertain = sum(e.get("usd", 0.0) for e in costs.uncertain() if (e.get("video") or e.get("project")) in {slug, *parts})
    stamps = [e["at"] for x in docs for e in x.get("log") or [] if e.get("at")]
    approval = (d.get("approvals") or {}).get("final") or {}
    done_at = approval.get("at") or (max(stamps) if stamps else None)
    return {"slug": slug, "title": (d.get("script") or {}).get("title_hi") or d.get("topic"),
            "genre": (d.get("settings") or {}).get("genre"), "approved_at": done_at, "approved_by": approval.get("by") or "creator",
            "minutes": round(minutes, 2), "shots": len(shots),
            "redrawn": sum(bool((sh.get("qa") or {}).get("auto_fixed")) for sh in shots),
            "inspected": len(checked), "passed": sum(bool((sh.get("qa") or {}).get("ok")) for sh in checked),
            "takes": takes,
            "redraw_rate": round(sum(bool((sh.get("qa") or {}).get("auto_fixed")) for sh in shots) / len(shots), 3) if shots else None,
            "takes_per_shot": round(takes / len(shots), 2) if shots and takes else None,
            "hours": round((done_at - min(stamps)) / 3600, 2) if stamps and done_at else None,
            "usd": round(usd, 4), "usd_uncertain": round(uncertain, 4),
            "usd_per_minute": round(usd / minutes, 4) if minutes and usd else None}


def keep(slug: str) -> None:
    """At final approval: the facts stay with the video."""
    got = facts(storage.load(slug))
    if got:
        storage.update(slug, lambda d: d.__setitem__("production", got))


def _results(cid: Optional[str], rows: List[dict]) -> None:
    """Add what YouTube measured, for videos linked to it."""
    with growth.scope(cid):
        measured = {v.get("id"): v for v in youtube.data().get("videos", [])}
    for r in rows:
        v = measured.get(r.pop("youtube_id", None)) or {}
        a = v.get("a") or {}
        r["avg_pct"], r["views"], r["subs"] = a.get("avg_pct"), a.get("views", v.get("views")), a.get("subs")


def rows(cid: Optional[str] = None) -> List[dict]:
    """Finished videos of the channel (all channels if none), oldest approval first. Parts count with their video."""
    out = []
    for row in storage.list_projects():
        try:
            d = storage.load(row["slug"])
        except (OSError, ValueError):
            continue
        if d.get("part_of") or (cid and (d.get("settings") or {}).get("channel_id") != cid):
            continue
        got = d.get("production") or facts(d)
        if got:
            out.append({**got, "youtube_id": d.get("youtube_id")})
    _results(cid, out)
    return sorted(out, key=lambda r: r.get("approved_at") or 0)


def compare(videos: List[dict], key: str, higher_is_better: bool) -> dict:
    """The later videos against the earlier ones for one figure."""
    values = [r[key] for r in videos if r.get(key) is not None]
    if len(values) < MINIMUM:
        return {"state": "not enough data", "videos": len(values), "needed": MINIMUM}
    later = max(2, len(values) // 3)
    before, after = statistics.median(values[:-later]), statistics.median(values[-later:])
    change = (after - before) / before if before else (0.0 if after == before else 1.0)
    state = "no clear change" if abs(change) <= CLEAR else "better" if (change > 0) == higher_is_better else "worse"
    return {"state": state, "videos": len(values), "earlier": round(before, 4), "later": round(after, 4),
            "later_videos": later, "change_pct": round(change * 100, 1)}


def report(cid: Optional[str] = None) -> dict:
    videos = rows(cid)
    return {"at": time.time(), "videos": videos[-50:], "count": len(videos),
            "claims": [{"key": k, "label": label, **compare(videos, k, up)} for k, label, up in METRICS]}
