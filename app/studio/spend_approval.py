"""The most you approve for one video (PE1.3). A ceiling, not a target.

The amount is the video's total: what is already counted plus what you still allow. It is kept in project.json under
approvals.spend, with every change in spend_approvals. The ledger's gate (app/core/costs.py) reads it before each paid
call while "Stop at the budget" is on; with the switch off it is only information.

Only you set, change or cancel it: from the video's page or when you create a video. Nothing the studio starts by
itself (Autopilot, automatic resume, agents) may call approve().
"""
import math
import time
from typing import Optional

from app.core import costs
from app.pipeline import jobs
from app.studio import preflight, storage

MOST = 100_000.0


def check_amount(max_usd: float) -> float:
    if costs.automatic.get() or costs.own_accord.get() or jobs.BY.get() == "autopilot":
        raise PermissionError("Only you can approve spending")
    if not (isinstance(max_usd, (int, float)) and math.isfinite(max_usd) and 0 <= max_usd <= MOST):
        raise ValueError(f"Enter an amount between 0 and {MOST:.0f} US$")
    return round(float(max_usd), 2)


def approve(slug: str, max_usd: Optional[float], confirm: bool = False) -> dict:
    """Set the video's ceiling, or cancel it (max_usd=None). confirm=True is your explicit yes."""
    if not confirm:
        raise ValueError("Confirm the change")
    if costs.automatic.get() or costs.own_accord.get() or jobs.BY.get() == "autopilot":
        raise PermissionError("Only you can approve spending")
    amount = None if max_usd is None else check_amount(max_usd)
    video = costs.video_of(slug)
    if not video:
        raise FileNotFoundError(slug)
    counted = round(costs.video_counted(video), 4)

    def fn(d):
        approvals = d.setdefault("approvals", {})
        before = (approvals.get("spend") or {}).get("max_usd")
        if amount is None:
            approvals.pop("spend", None)
        else:
            approvals["spend"] = {"max_usd": amount, "at": time.time(), "by": "creator", "counted_then": counted}
        d.setdefault("spend_approvals", []).append({"at": time.time(), "from": before, "to": amount, "counted": counted})
        d.setdefault("log", []).append({"at": time.time(), "event": "USER cancelled the spending approval" if amount is None
                                        else f"USER APPROVED spending up to ${amount:.2f} for this video "
                                             f"(${counted:.2f} already counted)"})
    storage.update(video, fn)
    return status(video)


def suggestion(counted: float, likely: float, maximum: float, largest_hold: float) -> dict:
    """A total between the likely and the maximum estimate. The gate holds the worst case of each call before sending
    it, so the amount must also leave room for the biggest single hold."""
    more = max(likely + largest_hold, likely + (maximum - likely) / 4) if maximum > 0 else 0.0
    return {"total": math.ceil((counted + more) * 2) / 2 if more else math.ceil(counted * 100) / 100,
            "likely_total": round(counted + likely, 2), "maximum_total": round(counted + maximum, 2),
            "largest_hold": round(largest_hold, 2), "above_maximum": more > maximum > 0}


def status(slug: str) -> dict:
    """Where a video stands against its approval, with a suggested amount. Reads only."""
    video = costs.video_of(slug)
    if not video:
        raise FileNotFoundError(slug)
    estimate = preflight.estimate(video)
    spent = preflight.spent(sorted(costs.family(video)))
    counted = costs.video_counted(video)
    cap = costs.video_ceiling(video)
    d = storage.load(video)
    return {"video": video, "enforced": costs.enforced(), "approved_usd": cap, "counted": round(counted, 4),
            "charged": spent["charged"], "uncertain": spent["uncertain"],
            "remaining": None if cap is None else round(max(0.0, cap - counted), 4),
            "likely": estimate["remaining"][1], "maximum": estimate["remaining"][2],
            "suggested": suggestion(counted, estimate["remaining"][1], estimate["remaining"][2], estimate["largest_hold"]),
            "history": d.get("spend_approvals", [])[-10:]}


def brief(slug: str) -> Optional[dict]:
    """For the video's page: cheap enough to send with every refresh, and only while the switch is on."""
    if not costs.enforced():
        return None
    video = costs.video_of(slug)
    cap = costs.video_ceiling(video) if video else None
    return {"approved_usd": cap, "blocked": costs.video_blocker(slug)} if video else None
