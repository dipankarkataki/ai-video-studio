"""Channel profiles."""

from fastapi import File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.studio import channels
from app.studio import genres
from app.ai import voices
from fastapi import APIRouter

router = APIRouter()


class ChannelBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    handle: str = ""
    about: str = ""
    audience: str = ""
    tone: str = ""
    language_style: str = "conversational"
    genre: str = genres.DEFAULT_GENRE
    voice: str = ""
    duration_min: float = 3
    visual_style: str = ""
    cta: str = ""
    hashtags: str = ""
    avoid: str = ""


class ChannelDraft(BaseModel):
    name: str = Field(min_length=1)
    handle: str = ""
    notes: str = ""


def _ch(cid: str) -> dict:
    c = channels.get(cid)
    if not c:
        raise HTTPException(404, "Channel not found")
    return c


@router.get("/api/channels")
def list_channels():
    return channels.list_all()


@router.post("/api/channels")
def create_channel(body: ChannelBody):
    if body.voice and not voices.is_valid(body.voice):
        raise HTTPException(400, "Unknown voice")
    return channels.save(body.model_dump())


@router.get("/api/channels/{cid}")
def get_channel(cid: str):
    return _ch(cid)


@router.put("/api/channels/{cid}")
def update_channel(cid: str, body: ChannelBody):
    _ch(cid)
    if body.voice and not voices.is_valid(body.voice):
        raise HTTPException(400, "Unknown voice")
    return channels.save(body.model_dump(), cid)


@router.delete("/api/channels/{cid}")
def delete_channel(cid: str):
    _ch(cid)
    channels.delete(cid)
    return {"ok": True}


@router.post("/api/channels/{cid}/media/{kind}")
def channel_media(cid: str, kind: str, file: UploadFile = File(...)):
    _ch(cid)
    try:
        return channels.save_media(cid, kind, file.file, file.filename or "file")
    except (ValueError, OSError) as e:
        raise HTTPException(400, str(e)[:200])


@router.delete("/api/channels/{cid}/media/{kind}")
def channel_media_remove(cid: str, kind: str):
    _ch(cid)
    return channels.remove_media(cid, kind)


@router.post("/api/channels/draft")
def draft_channel(body: ChannelDraft):
    try:
        return channels.draft_with_ai(body.name, body.handle, body.notes)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Couldn't draft the profile: {str(e)[:200]}")
