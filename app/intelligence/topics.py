"""Topic opportunity score (T13): demand, crowding, channel fit and your own history, weighted in code.

An input that isn't there is shown as missing and left out of the score - never guessed. Confidence says how much of the
score's weight is actually backed. No AI call.
"""
from typing import List, Optional

from app.intelligence import evidence
from app.studio import channels, genres, trends

WEIGHTS = {"demand": 0.35, "crowding": 0.25, "fit": 0.20, "history": 0.20}
LABELS = {"demand": "Demand on YouTube", "crowding": "Room among similar videos", "fit": "Fits this channel",
          "history": "Your results in this genre"}
CROWDING = {"open": 1.0, "some": 0.5, "crowded": 0.1}


def _demand(genre: str, data: dict) -> Optional[tuple]:
    g = (data.get("genres") or {}).get(genre)
    if not g or g.get("opportunity") is None:
        return None
    return min(1.0, max(0.0, g["opportunity"] / 100)), f"demand map: opportunity {g['opportunity']}, {g.get('saturation') or 'unknown'}"


def _history(genre: str, by_genre: dict, overall: Optional[float]) -> Optional[tuple]:
    g = by_genre.get(genre)
    if not g or g.get("avg_pct") is None or not overall:
        return None
    value = min(1.0, max(0.0, 0.5 * g["avg_pct"] / overall))          # as good as your average = 0.5
    return value, (f"{g['videos_with_retention']} of your videos: {g['avg_pct']:.0f}% watched against {overall:.0f}% on average"
                   + (" (low confidence)" if g["videos_with_retention"] < evidence.ENOUGH else ""))


def score(idea: dict, cid: Optional[str], demand: dict, by_genre: dict, overall: Optional[float]) -> dict:
    genre = genres.main(idea.get("genre") or genres.DEFAULT_GENRE)
    channel = channels.get(cid) if cid else None
    got = {"demand": _demand(genre, demand),
           "crowding": ((CROWDING[idea["crowding"]["level"]], f"YouTube search: {idea['crowding']['level']}")
                        if (idea.get("crowding") or {}).get("level") in CROWDING else None),
           "fit": ((1.0 if genre == genres.main(channel.get("genre") or "") else 0.3,
                    "the channel's genre" if genre == genres.main(channel.get("genre") or "") else "not the channel's usual genre")
                   if channel and channel.get("genre") else None),
           "history": _history(genre, by_genre, overall)}
    backed = sum(WEIGHTS[k] for k, v in got.items() if v)
    value = round(100 * sum(WEIGHTS[k] * v[0] for k, v in got.items() if v) / backed) if backed else None
    return {"score": value, "confidence": "none" if not backed else "high" if backed >= 0.99 else "medium" if backed >= 0.6 else "low",
            "inputs": [{"key": k, "label": LABELS[k], "weight": WEIGHTS[k], "value": None if not got[k] else round(got[k][0], 2),
                        "source": got[k][1] if got[k] else "missing"} for k in WEIGHTS]}


def scored(ideas: List[dict], cid: Optional[str]) -> List[dict]:
    """The ideas with their scores, best first; ideas that can't be scored keep their order at the end."""
    demand = trends.demand()
    report = evidence.by_genre(cid)
    by = {g["genre"]: g for g in report["genres"]}
    out = [{**i, "opportunity": score(i, cid, demand, by, report["avg_pct"])} for i in ideas]
    return sorted(out, key=lambda i: -(i["opportunity"]["score"] if i["opportunity"]["score"] is not None else -1))
