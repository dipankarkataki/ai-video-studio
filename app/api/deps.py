"""Helpers shared by the routers: load a project, check that it is idle and at the right stage."""

from fastapi import HTTPException

from app.pipeline import jobs
from app.studio import storage


def _load(slug: str) -> dict:
    try:
        return storage.load(slug)
    except FileNotFoundError:
        raise HTTPException(404, "Project not found")


def _busy(d: dict) -> bool:
    """Running or queued, by the saved record or by the live queue (so a step about to start also counts)."""
    return ((d.get("job") or {}).get("state") == "running" or bool(d.get("queue"))
            or bool(d.get("slug") and jobs.busy(d["slug"])))


def _require_idle(d: dict) -> None:
    # Autopilot takes its step from inside the one that just finished, so only recorded work counts then
    if jobs.BY.get() == "autopilot" and not d.get("queue") and (d.get("job") or {}).get("state") != "running":
        return
    if _busy(d):
        raise HTTPException(409, "A step is already running for this project - wait for it to finish.")


def _require_stage(d: dict, *stages: str) -> None:
    if d.get("stage") not in stages:
        raise HTTPException(409, f"Not possible at this stage ({d.get('stage')}).")


def _shot(d: dict, shot_id: str) -> dict:
    try:
        return storage.find_shot(d, shot_id)
    except KeyError:
        raise HTTPException(404, "Shot not found")
