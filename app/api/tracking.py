"""Tracking: what agents are running and failing, why prompts failed and what to do, and the searchable chat history."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.bhim import store as bstore
from app.studio import tracking

router = APIRouter()


def _need_db() -> None:
    if not tracking.available():
        raise HTTPException(503, "The studio database is not running, so history is not available right now. "
                                 "New runs and failures are kept in a file and are loaded when it is back (docker compose up -d).")


@router.get("/api/tracking/overview")
def overview():
    return tracking.overview()


@router.get("/api/tracking/failures")
def failures(status: str = "open"):
    _need_db()
    return {"items": tracking.failures("resolved" if status == "resolved" else "open")}


class Note(BaseModel):
    note: str = Field("", max_length=300)


@router.post("/api/tracking/failures/{fid}/resolve")
def resolve(fid: int, body: Note):
    _need_db()
    if not tracking.resolve(fid, body.note):
        raise HTTPException(404, "That problem is not open (it may already be marked fixed).")
    return {"ok": True}


@router.get("/api/tracking/chats/search")
def search(q: str = ""):
    _need_db()
    return {"items": tracking.search_chats(q)}


@router.get("/api/tracking/chats")
def chats():
    """Every chat the database has, and whether its file is still on disk (a missing one can be restored)."""
    _need_db()
    rows = tracking.chats_in_database()
    for r in rows:
        try:
            r["on_disk"] = (bstore.sdir(r["id"]) / "session.json").exists()
        except FileNotFoundError:
            r["on_disk"] = False
    return {"items": rows}


@router.post("/api/tracking/chats/{sid}/restore")
def restore(sid: str):
    _need_db()
    if not tracking.restore_chat(sid):
        raise HTTPException(409, "Nothing to restore: the chat is unknown to the database, or its file is still there.")
    return {"ok": True}
