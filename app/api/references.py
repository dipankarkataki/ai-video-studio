"""Study a video: upload, read the study and plan, start a video from it."""
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.studio import growth, references

router = APIRouter()


def _get(rid: str) -> dict:
    try:
        return references.get(rid)
    except KeyError:
        raise HTTPException(404, "No such study")


@router.get("/api/references")
def studies():
    return {"items": references.listing(growth.active()), "max_minutes": references.MAX_MINUTES,
            "max_mb": references.MAX_BYTES // (1024 * 1024)}


@router.post("/api/references")
def upload(file: UploadFile = File(...), note: str = Form("", max_length=600)):
    try:
        return references.add(file.file, file.filename or "", note)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/references/{rid}")
def study(rid: str):
    return references.view(_get(rid))


@router.get("/api/references/{rid}/video")
def video(rid: str):
    rec = _get(rid)
    return FileResponse(references.DIR / rid / rec["file"])


@router.post("/api/references/{rid}/study")
def again(rid: str):
    _get(rid)
    return references.start(rid)


class Make(BaseModel):
    idea: int = Field(0, ge=0, le=9)
    minutes: Optional[float] = Field(None, ge=0.5, le=15)


@router.post("/api/references/{rid}/make")
def make(rid: str, body: Make):
    _get(rid)
    try:
        return {"slug": references.make(rid, body.idea, body.minutes)}
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.delete("/api/references/{rid}")
def delete(rid: str):
    _get(rid)
    try:
        references.delete(rid)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}
