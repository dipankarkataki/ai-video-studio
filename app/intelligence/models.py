"""Statistical models for ranking genres and lengths (T29). Inactive until there is enough of your own data.

Needs MINIMUM linked videos. A small ridge regression (genre, length, the review's prediction) is fitted on the older
videos and tried on the newest fifth; it is used only if it misses clearly less than the plain baseline of "the usual
share watched". Otherwise it stays off and says why. Counted in code; no AI.
"""
from typing import List, Optional

import numpy as np

from app.intelligence import calibration

MINIMUM = 100          # linked videos before anything is fitted
TEST_SHARE = 0.2       # the newest videos, never seen while fitting
MUST_BEAT = 0.9        # the model's miss must be at most this share of the baseline's
RIDGE = 1.0


def _features(rows: List[dict], genres: List[str], mean_predicted: float) -> np.ndarray:
    return np.array([[1.0, r["minutes"] / 10, float(np.log1p(r["minutes"])),
                      (r.get("predicted", mean_predicted) - mean_predicted) / 10,
                      *[float(r["genre"] == g) for g in genres]] for r in rows])


def _fit(rows: List[dict]) -> dict:
    genres = sorted({r["genre"] or "unknown" for r in rows})
    mean_predicted = float(np.mean([r["predicted"] for r in rows]))
    x = _features(rows, genres, mean_predicted)
    y = np.array([r["real"] for r in rows])
    penalty = RIDGE * np.eye(x.shape[1])
    penalty[0, 0] = 0.0                                    # the constant term is not shrunk
    return {"genres": genres, "mean_predicted": mean_predicted, "w": np.linalg.solve(x.T @ x + penalty, x.T @ y)}


def _predict(model: dict, rows: List[dict]) -> np.ndarray:
    return np.clip(_features(rows, model["genres"], model["mean_predicted"]) @ model["w"], 0, 100)


def build(rows: List[dict]) -> dict:
    """Fit and test on `rows` (calibration.pairs, oldest first)."""
    rows = [{**r, "genre": r.get("genre") or "unknown"} for r in rows if r.get("minutes")]
    out = {"active": False, "videos": len(rows), "needed": MINIMUM}
    if len(rows) < MINIMUM:
        return {**out, "reason": f"needs {MINIMUM} linked videos, has {len(rows)}"}
    cut = len(rows) - int(len(rows) * TEST_SHARE)
    old, new = rows[:cut], rows[cut:]
    real = np.array([r["real"] for r in new])
    base = float(np.mean(np.abs(real - np.median([r["real"] for r in old]))))
    miss = float(np.mean(np.abs(real - _predict(_fit(old), new))))
    out.update(tested_on=len(new), error=round(miss, 2), baseline_error=round(base, 2))
    if not miss <= base * MUST_BEAT:
        return {**out, "reason": "it does not beat the usual figure on your newest videos"}
    model = _fit(rows)
    usual_predicted = model["mean_predicted"]
    genres, lengths = [], sorted({round(r["minutes"]) or 1 for r in rows})
    for g in model["genres"]:
        own = [r for r in rows if r["genre"] == g]
        minutes = float(np.median([r["minutes"] for r in own]))
        share = float(_predict(model, [{"minutes": minutes, "genre": g, "predicted": usual_predicted}])[0])
        # lengths are offered only inside what this genre has been made at
        low, high = min(r["minutes"] for r in own), max(r["minutes"] for r in own)
        tried = [n for n in lengths if low <= n <= high]
        shares = _predict(model, [{"minutes": n, "genre": g, "predicted": usual_predicted} for n in tried]) if tried else []
        genres.append({"genre": g, "videos": len(own), "avg_pct": round(share, 1),
                       "lengths": [{"minutes": n, "avg_pct": round(float(s), 1), "watched_minutes": round(n * float(s) / 100, 2)}
                                   for n, s in zip(tried, shares, strict=True)]})
    return {**out, "active": True, "genres": sorted(genres, key=lambda x: -x["avg_pct"])}


def report(cid: Optional[str] = None, shape: Optional[str] = None) -> dict:
    return build([r for r in calibration.pairs(cid) if not shape or r.get("shape") == shape])
