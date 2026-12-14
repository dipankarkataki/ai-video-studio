"""What your own videos show, per genre and length (T14, T17): videos counted, views, retention, subscribers per 1,000
views and cost. Counted in code from the linked YouTube figures and the ledger. A small sample is marked as such.
"""
from typing import List, Optional

from app.intelligence import production

ENOUGH = 5
LENGTHS = [(0, 3, "up to 3 min"), (3, 8, "3 to 8 min"), (8, 15, "8 to 15 min"), (15, 10_000, "over 15 min")]


def subs_per_1000(subs, views) -> Optional[float]:
    """Subscribers gained for every 1,000 views; None when either is unknown or there are no views."""
    if subs is None or not views:
        return None
    return round(1000 * subs / views, 2)


def _mean(rows: List[dict], key: str) -> Optional[float]:
    got = [r[key] for r in rows if r.get(key) is not None]
    return round(sum(got) / len(got), 2) if got else None


def _summary(rows: List[dict]) -> dict:
    with_views = [r for r in rows if r.get("views")]
    paired = [r for r in with_views if r.get("subs") is not None]
    return {"videos": len(rows), "videos_on_youtube": len(with_views), "views": sum(r["views"] for r in with_views),
            "videos_with_retention": sum(r.get("avg_pct") is not None for r in rows), "avg_pct": _mean(rows, "avg_pct"),
            # all subscribers over all views of the videos that have both - not an average of ratios
            "subs_per_1000": subs_per_1000(sum(r["subs"] for r in paired), sum(r["views"] for r in paired)) if paired else None,
            "usd": _mean(rows, "usd"), "confidence": "low" if len(with_views) < ENOUGH else "fair"}


def by_genre(cid: Optional[str] = None) -> dict:
    rows = production.rows(cid)
    for r in rows:
        r["subs_per_1000"] = subs_per_1000(r.get("subs"), r.get("views"))
    genres = sorted({r.get("genre") or "unknown" for r in rows})
    return {"genres": [{"genre": g, **_summary([r for r in rows if (r.get("genre") or "unknown") == g])} for g in genres],
            "lengths": [{"length": label, **_summary([r for r in rows if lo <= (r.get("minutes") or 0) < hi])}
                        for lo, hi, label in LENGTHS if any(lo <= (r.get("minutes") or 0) < hi for r in rows)],
            "videos": [{k: r.get(k) for k in ("slug", "title", "genre", "views", "subs", "subs_per_1000")} for r in rows if r.get("views")],
            "avg_pct": _mean(rows, "avg_pct"), "enough": ENOUGH}
