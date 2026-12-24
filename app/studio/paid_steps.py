"""Your yes for each paid step of unattended work.

Work the studio does by itself (a commissioned video, Autopilot, automatic resume, background loops) may only pay for a step you approved
for that video, up to the amount you approved for it. Without that, the step stops before the call is sent and waits
for you; everything free goes on by itself. This holds whether or not "Stop at the budget" is on, and on top of the
unattended daily and monthly ceilings. Work you start yourself is not affected.

Kept in project.json: approvals.paid_steps[step] = {max_usd, at, by}, and approvals.paid_wait = the step that waits.
Only you approve: nothing the studio starts by itself may call approve().
"""
import time
from typing import Optional

from app.core import costs
from app.core.errors import BudgetStop
from app.studio import spend_approval, storage

OTHER = "other"


def _video(project: Optional[str]) -> str:
    return costs.video_of(project) if project else ""


def approved(d: dict, step: str) -> Optional[float]:
    got = (((d.get("approvals") or {}).get("paid_steps") or {}).get(step) or {}).get("max_usd")
    return float(got) if isinstance(got, (int, float)) else None


def counted(video: str, step: str) -> float:
    """What the ledger counts for this step of the video: spent, held for calls in flight, and uncertain."""
    of = costs.family(video)
    return sum(e.get("usd", 0.0) for e in costs.lines()
               if (e.get("step") or OTHER) == step
               and (e.get("video") == video or (not e.get("video") and e.get("project") in of)))


def waiting(d: Optional[dict]) -> Optional[dict]:
    """The paid step of this video that waits for your yes, or None."""
    w = ((d or {}).get("approvals") or {}).get("paid_wait")
    if not w:
        return None
    cap = approved(d, w["step"])
    return None if cap is not None and cap > w.get("counted", 0.0) + w.get("need", 0.0) - costs.EPSILON else w


def check(need: float) -> None:
    """Called before every unattended paid call (app/studio/autonomy.py guard_spend). Raises BudgetStop, with nothing
    sent, unless you approved this step of this video and the call fits in what you approved."""
    step = costs.step.get() or OTHER
    video = _video(costs.project.get())
    if not video:
        raise BudgetStop("approval", f"Stopped before a paid call: unattended '{step}' work belongs to no video, so "
                                     "there is nothing you could have approved. Nothing was sent.")
    try:
        d = storage.load(video)
    except (OSError, ValueError):
        raise BudgetStop("approval", "Stopped before a paid call: the video's record can't be read. Nothing was sent.")
    cap, used = approved(d, step), counted(video, step)
    if cap is not None and used + need <= cap + costs.EPSILON:
        return
    wait = {"step": step, "need": round(need, 4), "counted": round(used, 4), "at": time.time()}
    storage.update(video, lambda x: x.setdefault("approvals", {}).__setitem__("paid_wait", wait))
    if cap is None:
        stop = BudgetStop("approval", f"Waiting for your approval: the paid step '{step}' has not been approved for this "
                          f"video (the next call could cost up to ${need:.2f}). Nothing was sent. Approve it "
                          "on the video's Overview tab.")
    else:
        stop = BudgetStop("approval", f"Waiting for your approval: the ${cap:.2f} you approved for the paid step '{step}' "
                          f"would be passed (counted ${used:.2f}; the next call could cost up to ${need:.2f}). "
                          "Nothing was sent. Approve more on the video's "
                          "Overview tab.")
    stop.wait = wait     # kept on the paused job: the video's record shows only the last one
    raise stop


def approve(slug: str, step: str, max_usd: Optional[float], confirm: bool = False) -> dict:
    """Approve one paid step of a video up to max_usd in total, or take the approval back (max_usd=None)."""
    if not confirm:
        raise ValueError("Confirm the change")
    amount = None if max_usd is None else spend_approval.check_amount(max_usd)     # refuses anything but your click
    if costs.automatic.get() or costs.autonomy_spend.get() or costs.own_accord.get():
        raise PermissionError("Only you can approve spending")
    step = (step or "").strip()
    if not step or len(step) > 120:
        raise ValueError("Name the step")
    video = _video(slug)
    if not video:
        raise FileNotFoundError(slug)
    used = round(counted(video, step), 4)

    def fn(d):
        approvals = d.setdefault("approvals", {})
        steps = approvals.setdefault("paid_steps", {})
        if amount is None:
            steps.pop(step, None)
        else:
            steps[step] = {"max_usd": amount, "at": time.time(), "by": "creator", "counted_then": used}
            if (approvals.get("paid_wait") or {}).get("step") == step:
                approvals.pop("paid_wait")
        d.setdefault("log", []).append({"at": time.time(), "event":
                                        f"USER took back the approval for the paid step '{step}'" if amount is None else
                                        f"USER APPROVED the paid step '{step}' up to ${amount:.2f} (${used:.2f} already counted)"})
    storage.update(video, fn)
    return status(video)


def status(slug: str) -> dict:
    """For the video's page. Reads only."""
    video = _video(slug)
    if not video:
        raise FileNotFoundError(slug)
    d = storage.load(video)
    steps = [{"step": k, "approved_usd": v.get("max_usd"), "counted": round(counted(video, k), 4)}
             for k, v in ((d.get("approvals") or {}).get("paid_steps") or {}).items()]
    w = waiting(d)
    if w:        # room for the call that was refused, and a little for the calls after it
        w = {**w, "suggested": round(max(w["counted"] + w["need"] * 2, 0.5) * 2 + 0.49) / 2}
    return {"video": video, "unattended": bool(d.get("autonomy_job")), "waiting": w, "steps": steps}


def brief(d: dict) -> Optional[dict]:
    """Cheap enough to send with every refresh: for videos the studio makes by itself, and any video on which its
    own work (a horizon post-mortem) waits."""
    part = d.get("part_of")     # a part's approvals are kept on its long video
    w = waiting(storage.load(_video(part["id"])) if part else d)
    if not w and not d.get("autonomy_job"):
        return None
    return {"waiting": w and {"step": w["step"], "need": w["need"]}}
