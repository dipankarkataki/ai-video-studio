"""Guidelines: every instruction the studio gives to an AI - read, amend, undo, flag a concern, draft a change."""
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.studio import guidelines

router = APIRouter()


class Edit(BaseModel):
    text: str = Field(max_length=guidelines.MAX_TEXT + 1000)
    reason: str = Field("", max_length=400)
    expected: str = Field("", max_length=300)
    confirm: bool = False            # required for a hard rule


class Confirm(BaseModel):
    confirm: bool = False


class Concern(BaseModel):
    concern: str = Field(max_length=guidelines.MAX_CONCERN + 200)
    evidence: str = Field("", max_length=500)


class Draft(BaseModel):
    concern: str = Field(max_length=guidelines.MAX_CONCERN + 200)


def _entry(gid: str) -> guidelines.Entry:
    if gid not in guidelines.CATALOG:
        raise HTTPException(404, "No such instruction")
    return guidelines.CATALOG[gid]


@router.get("/api/guidelines")
def overview():
    return {"items": guidelines.overview(), "areas": list(guidelines.AREAS)}


@router.get("/api/guidelines/{gid}")
def one(gid: str):
    _entry(gid)
    return guidelines.detail(gid)


@router.put("/api/guidelines/{gid}")
def save(gid: str, body: Edit):
    _entry(gid)
    try:
        guidelines.set_text(gid, body.text, by="you", reason=body.reason, expected=body.expected, confirm=body.confirm)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))
    return guidelines.detail(gid)


@router.post("/api/guidelines/{gid}/undo")
def undo(gid: str, body: Optional[Confirm] = None):
    _entry(gid)
    try:
        guidelines.undo(gid, confirm=bool(body and body.confirm))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))
    return guidelines.detail(gid)


@router.post("/api/guidelines/{gid}/reset")
def reset(gid: str, body: Optional[Confirm] = None):
    _entry(gid)
    try:
        guidelines.reset(gid, confirm=bool(body and body.confirm))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))
    return guidelines.detail(gid)


@router.post("/api/guidelines/{gid}/concerns")
def concern(gid: str, body: Concern):
    _entry(gid)
    item = guidelines.add_concern(gid, body.concern, body.evidence, by="you")
    if not item:
        raise HTTPException(422, "A concern is a short statement of 15-600 characters, without links or code.")
    return guidelines.detail(gid)


@router.delete("/api/guidelines/{gid}/concerns/{cid}")
def close(gid: str, cid: str):
    _entry(gid)
    guidelines.close_concern(gid, cid)
    return guidelines.detail(gid)


@router.post("/api/guidelines/{gid}/draft")
def draft(gid: str, body: Draft):
    """One AI call, only when you ask for it: a suggested edit that answers the concern. Nothing is saved."""
    _entry(gid)
    try:
        return guidelines.draft(gid, body.concern)
    except PermissionError as e:
        raise HTTPException(403, str(e))
