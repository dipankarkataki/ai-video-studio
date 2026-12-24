"""Channel profiles."""
from typing import Dict, List, Optional

from fastapi import File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core import language
from app.studio import channels, characters, world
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
    orientation: Optional[str] = None      # vertical | horizontal | "" (the studio's setting); None = leave as it is
    duration_min: float = 3
    visual_style: str = ""
    cta: str = ""
    hashtags: str = ""
    avoid: str = ""


class ChannelDraft(BaseModel):
    name: str = Field(min_length=1)
    handle: str = ""
    notes: str = ""
    language: Optional[str] = Field(None, pattern="^(hi|en)$")   # EN: the language chosen in the form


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
        with language.using(body.language):          # None: the browser channel's language, as for any page
            return channels.draft_with_ai(body.name, body.handle, body.notes)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Couldn't draft the profile: {str(e)[:200]}")


# ------------------------------------------------------------------ the channel's character library (PE3.1)

class Variant(BaseModel):
    name: str = Field("", max_length=60)
    description: str = Field("", max_length=300)


class CharacterBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description_en: str = Field("", max_length=2000)
    personality: str = Field("", max_length=300)
    avoid: str = Field("", max_length=600)
    gender: str = ""
    age: str = ""
    voice: str = ""
    appearance: Dict[str, str] = Field(default_factory=dict)
    outfits: Optional[List[Variant]] = None


class WorldBody(BaseModel):
    kind: str = ""
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=600)
    variants: Optional[List[Variant]] = None


class ImportCharacter(BaseModel):
    project: str = Field(max_length=200)
    character: str = Field(max_length=80)
    replace: bool = False


def _character(fn):
    try:
        return fn()
    except FileNotFoundError as e:
        raise HTTPException(404, str(e) or "Not found")
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.get("/api/channels/{cid}/characters")
def list_characters(cid: str):
    _ch(cid)
    return {"characters": characters.list_all(cid), "fields": characters.APPEARANCE}


@router.get("/api/channels/{cid}/character-sources")
def character_sources(cid: str):
    _ch(cid)
    return {"videos": characters.sources(cid)}


@router.post("/api/channels/{cid}/characters/import")
def import_character(cid: str, body: ImportCharacter):
    _ch(cid)
    return _character(lambda: characters.import_from(cid, body.project, body.character, body.replace))


@router.put("/api/channels/{cid}/characters/{eid}")
def edit_character(cid: str, eid: str, body: CharacterBody):
    _ch(cid)
    return _character(lambda: characters.edit(cid, eid, body.model_dump(exclude_none=True)))


@router.delete("/api/channels/{cid}/characters/{eid}")
def remove_character(cid: str, eid: str):
    _ch(cid)
    _character(lambda: characters.remove(cid, eid))
    return {"ok": True}


@router.get("/api/channels/{cid}/world")
def list_world(cid: str):
    _ch(cid)
    return {"entries": world.list_all(cid)}


@router.post("/api/channels/{cid}/world")
def add_world(cid: str, body: WorldBody):
    _ch(cid)
    return _character(lambda: world.save(cid, body.model_dump()))


@router.put("/api/channels/{cid}/world/{eid}")
def edit_world(cid: str, eid: str, body: WorldBody):
    _ch(cid)
    return _character(lambda: world.save(cid, body.model_dump(), eid))


@router.delete("/api/channels/{cid}/world/{eid}")
def remove_world(cid: str, eid: str):
    _ch(cid)
    _character(lambda: world.remove(cid, eid))
    return {"ok": True}
