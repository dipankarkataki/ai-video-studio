"""Spend: what the AI calls cost (estimated), per month and per project."""
import re
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api.deps import _load
from app.core import costs
from app.studio import cost_review as cost_review_mod
from app.studio import preflight
from app.studio import paid_steps, series, spend_approval, storage
from app.studio import prefs

router = APIRouter()


@router.get("/api/spend")
def spend(month: Optional[str] = None):
    if month and not re.fullmatch(r"\d{4}-\d{2}", month):
        raise HTTPException(400, "month must look like 2026-11")
    out = costs.summary(month, budget=prefs.budget())
    out["enforced"] = costs.enforced()         # "Stop at the budget": the page must not call it a reminder then
    out["months"] = sorted((p.stem for p in costs.DIR.glob("*.jsonl")), reverse=True) if costs.DIR.exists() else []
    return out


@router.get("/api/projects/{slug}/cost-review")
def cost_review(slug: str):
    """Why this video cost what it did, what to keep and avoid, and the one-click fix."""
    _load(slug)
    return cost_review_mod.review(slug)


@router.post("/api/projects/{slug}/cost-review/fix")
def cost_fix(slug: str):
    """Teach the agents from this video's real numbers (permanent playbook rules; Undo removes them)."""
    _load(slug)
    try:
        cost_review_mod.apply(slug)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return cost_review_mod.review(slug)


@router.post("/api/projects/{slug}/cost-review/undo")
def cost_fix_undo(slug: str):
    _load(slug)
    try:
        cost_review_mod.undo(slug)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return cost_review_mod.review(slug)


@router.get("/api/projects/{slug}/estimate")
def project_estimate(slug: str):
    """What the video is likely to cost (minimum, expected, maximum). Reads only: nothing is sent, held or changed."""
    _load(slug)
    return preflight.estimate(slug)


@router.get("/api/projects/{slug}/spend")
def project_spend(slug: str):
    d = _load(slug)
    slugs = [slug] + [p["slug"] for p in (d.get("series") or {}).get("parts", []) if p.get("slug")]
    parts = [costs.summary(project_slug=s) for s in slugs]
    by_step = {}
    for p in parts:
        for k, v in p["by_step"].items():
            by_step[k] = round(by_step.get(k, 0) + v, 4)
    return {"usd": round(sum(p["usd"] for p in parts), 4), "calls": sum(p["calls"] for p in parts),
            "by_step": dict(sorted(by_step.items(), key=lambda x: -x[1]))}


class Approval(BaseModel):
    max_usd: Optional[float] = None      # the video's total ceiling; null = cancel the approval
    confirm: bool = False


class Billed(BaseModel):
    charged_usd: float                   # what Google's billing shows; 0 = not charged
    confirm: bool = False
    note: str = ""


def _only_you(fn):
    try:
        return fn()
    except PermissionError as e:
        raise HTTPException(403, str(e)) from e
    except (KeyError, FileNotFoundError) as e:
        raise HTTPException(404, "Not found") from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/api/projects/{slug}/budget")
def budget_status(slug: str):
    _load(slug)
    return spend_approval.status(slug)


@router.post("/api/projects/{slug}/budget")
def budget_approve(slug: str, body: Approval):
    """Approve, change or cancel the most a video may cost. Only the creator's own click comes here."""
    _load(slug)
    return _only_you(lambda: spend_approval.approve(slug, body.max_usd, body.confirm))


class StepApproval(BaseModel):
    step: str
    max_usd: Optional[float] = None      # the most this step may cost for this video; null = take the approval back
    confirm: bool = False
    resume: bool = False                 # go on from the checkpoint right away, still held to the approved amount


@router.get("/api/projects/{slug}/paid-steps")
def paid_steps_status(slug: str):
    _load(slug)
    return paid_steps.status(slug)


@router.post("/api/projects/{slug}/paid-steps")
def paid_steps_approve(slug: str, body: StepApproval):
    """Approve one paid step of unattended work on a video. Only the creator's own click comes here."""
    d = _load(slug)
    out = _only_you(lambda: paid_steps.approve(slug, body.step, body.max_usd, body.confirm))
    if body.resume and body.max_usd is not None:
        from app import pipeline
        step, others = body.step.strip(), []
        # a long video's parts share its approvals: each one that waits for this step goes on too
        for name in [slug] + sorted(costs.family(out["video"]) - {slug}):
            d = _load(name)
            job = d.get("job") or {}
            wait = job.get("waits")
            if job.get("state") != "paused" or name != slug and not wait:
                continue
            if wait and wait["step"] != step:
                others.append(wait)
                continue
            origin = costs.autonomy_spend if d.get("autonomy_job") else costs.own_accord
            token = origin.set(True)       # it stays the studio's own work: every paid call is still checked
            try:
                # Resume goes on from the checkpoint (a saved shot plan is drawn from, not bought again). Past an
                # approved research, where the stage has not moved yet, it would buy the research again, and Autopilot's
                # sound search is no checkpoint: there the step that waited is queued as it was.
                past = d.get("stage") == "research" and job.get("name") != "research" or job.get("name") == "sounds"
                resumed = (pipeline.retry_paused(name) if past else None) or pipeline.resume(name, paid=True)
                out.setdefault("resumed", resumed)
            finally:
                origin.reset(token)
        if others:      # keep a card up for a part that waits for a different step
            def keep(d):
                d["approvals"].setdefault("paid_wait", others[0])
            storage.update(out["video"], keep)
    return out


@router.get("/api/estimate/new")
def estimate_new(minutes: float = 3, genre: str = "", research: bool = False):
    if not 0.5 <= minutes <= series.MAX_TOTAL_MIN:
        raise HTTPException(400, f"A video is 0.5 to {series.MAX_TOTAL_MIN:g} minutes")
    out = preflight.new_video(minutes, genre, research)
    out["suggested"] = spend_approval.suggestion(0.0, out["remaining"][1], out["remaining"][2], out["largest_hold"])
    return out


@router.get("/api/uncertain")
def uncertain_charges():
    return costs.uncertain()


@router.post("/api/uncertain/{entry_id}/reconcile")
def reconcile_charge(entry_id: str, body: Billed):
    """Record what Google's billing showed for one uncertain charge. Sends nothing."""
    if not body.confirm:
        raise HTTPException(409, "Confirm that you checked Google's billing")
    return _only_you(lambda: costs.reconcile_charge(entry_id, body.charged_usd, body.note))


class Checked(BaseModel):
    charged: bool = True      # what the provider's billing shows; True keeps the estimate in the totals


@router.post("/api/video-requests/{request_id}/resolve")
def resolve_video_request(request_id: str, body: Checked):
    """Unlock a video request whose outcome was unknown, after the creator checked the billing. Sends nothing."""
    try:
        r = costs.reconcile(request_id, body.charged)
    except KeyError as e:
        raise HTTPException(404, "No such video request") from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    return {"ok": True, "request_id": request_id, "charged": body.charged, "shot": r.get("shot")}


@router.get("/api/projects/{slug}/ai-runs")
def ai_runs(slug: str):
    """Every AI call of a video: step, model, instructions and versions, tokens, cost. No prompt or answer text."""
    _load(slug)
    keys = ("at", "step", "model", "kind", "in", "out", "usd", "outcome", "run", "answer")
    return {"runs": [{k: e[k] for k in keys if e.get(k) is not None} for e in costs.entries(project_slug=slug)]}

