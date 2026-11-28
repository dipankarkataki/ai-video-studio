"""Spend: what the AI calls cost (estimated), per month and per project."""
import re
from typing import Optional

from fastapi import APIRouter, HTTPException

from app.api.deps import _load
from app.core import costs
from app.studio import prefs

router = APIRouter()


@router.get("/api/spend")
def spend(month: Optional[str] = None):
    if month and not re.fullmatch(r"\d{4}-\d{2}", month):
        raise HTTPException(400, "month must look like 2026-11")
    out = costs.summary(month, budget=prefs.budget())
    out["months"] = sorted((p.stem for p in costs.DIR.glob("*.jsonl")), reverse=True) if costs.DIR.exists() else []
    return out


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
