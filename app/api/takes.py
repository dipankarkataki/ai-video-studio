"""The Takes tab: compare, approve, lock and roll back (PE2.3). Only your own requests come here."""
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import _load, _require_idle
from app.studio import storage, takes

router = APIRouter()


class SlotRef(BaseModel):
    path: str = Field(max_length=200)


class TakeRef(SlotRef):
    sha256: str = Field(pattern="^[0-9a-f]{64}$")


class UseTake(TakeRef):
    current: Optional[str] = Field(None, pattern="^[0-9a-f]{64}$")     # what you saw in use


def _ready(slug: str) -> None:
    _require_idle(_load(slug))


def _do(fn):
    try:
        return fn()
    except takes.Refused as e:
        raise HTTPException(409, str(e))


@router.get("/api/projects/{slug}/takes")
def list_slots(slug: str):
    _load(slug)
    return {"slots": takes.overview(slug)}


@router.get("/api/projects/{slug}/takes/slot")
def slot_takes(slug: str, path: str):
    _load(slug)
    return _do(lambda: takes.takes(slug, path))


@router.post("/api/projects/{slug}/takes/approve")
def approve(slug: str, body: TakeRef):
    _ready(slug)
    _do(lambda: takes.decide(slug, body.path, body.sha256, "approved"))
    storage.log(slug, f"USER APPROVED a take: {body.path}")
    return {"ok": True}


@router.post("/api/projects/{slug}/takes/reject")
def reject(slug: str, body: TakeRef):
    _ready(slug)
    _do(lambda: takes.decide(slug, body.path, body.sha256, "rejected"))
    storage.log(slug, f"USER rejected a take: {body.path}")
    return {"ok": True}


@router.post("/api/projects/{slug}/takes/lock")
def lock(slug: str, body: SlotRef):
    _ready(slug)
    _do(lambda: takes.lock(slug, body.path))
    storage.log(slug, f"USER LOCKED {body.path}")
    return {"ok": True}


@router.post("/api/projects/{slug}/takes/unlock")
def unlock(slug: str, body: SlotRef):
    _ready(slug)
    _do(lambda: takes.unlock(slug, body.path))
    storage.log(slug, f"USER unlocked {body.path}")
    return {"ok": True}


@router.post("/api/projects/{slug}/takes/delete")
def delete_take(slug: str, body: TakeRef):
    _ready(slug)
    return _do(lambda: takes.delete_take(slug, body.path, body.sha256))


@router.post("/api/projects/{slug}/takes/use")
def use(slug: str, body: UseTake):
    _ready(slug)
    return _do(lambda: takes.use(slug, body.path, body.sha256, body.current))
