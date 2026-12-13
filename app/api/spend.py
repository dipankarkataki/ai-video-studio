"""Spend: what the AI calls cost (estimated), per month and per project."""
import re
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.api.deps import _load
from app.core import costs
from app.studio import cost_review as cost_review_mod
from app.studio import prefs

router = APIRouter()


@router.get("/api/spend")
def spend(month: Optional[str] = None):
    if month and not re.fullmatch(r"\d{4}-\d{2}", month):
        raise HTTPException(400, "month must look like 2026-11")
    out = costs.summary(month, budget=prefs.budget())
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
