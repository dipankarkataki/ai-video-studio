"""Background sounds: the library and each scene's sound."""
from typing import List

from fastapi import HTTPException
from pydantic import BaseModel

from app import pipeline
from app.media import sounds
from app.studio import storage
from fastapi import APIRouter
from app.api.deps import _load, _require_idle

router = APIRouter()


class SceneSound(BaseModel):
    layers: List[dict]  # [{"id": "builtin:wind", "volume": 0.6}]
    mood: str = ""


@router.get("/api/sounds")
def list_sounds():
    return {"catalog": sounds.catalog(), "library_folder": str(sounds.LIB_DIR)}


@router.post("/api/projects/{slug}/sounds/redesign")
def redesign_sounds(slug: str):
    d = _load(slug)
    _require_idle(d)
    if not d.get("script") or d.get("cleaned"):
        raise HTTPException(409, "Not possible at this stage")
    if d.get("stage") == "done":
        raise HTTPException(409, "This video is approved - re-open it for editing first")

    def job():
        pipeline.design_sound(slug)
        storage.update(slug, lambda x: x["final"].__setitem__("stale", True) if x.get("final") else None)
    pipeline.submit(slug, "sounds", job)
    return {"ok": True}


@router.put("/api/projects/{slug}/scenes/{scene_id}/sound")
def set_scene_sound(slug: str, scene_id: int, body: SceneSound):
    _load(slug)
    try:
        pipeline.set_scene_sound(slug, scene_id, body.layers, body.mood)
    except (ValueError, StopIteration) as e:
        raise HTTPException(400, str(e) or "No such scene")
    return {"ok": True}
