"""Background sounds: the library and each scene's sound."""
from pathlib import Path
from typing import List

from fastapi import File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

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


# ---------------------------------------------------------------- sound effects that weren't found

class FindSimilar(BaseModel):
    sounds: List[str] = Field(default_factory=list, max_length=200)   # empty = every missing sound


@router.get("/api/sounds/missing")
def missing_sounds():
    from app.studio import missing_sounds as ms
    return {"items": ms.listing()}


@router.post("/api/sounds/missing/similar")
def find_similar(body: FindSimilar):
    """Try similar sounds in the background (Runs & queue shows it); one task covers the whole list."""
    from app.core import tasks
    from app.studio import missing_sounds as ms
    sounds = [x.strip()[:200] for x in body.sounds if x.strip()]
    return tasks.submit("sounds", "Finding similar sound effects",
                        lambda say: ms.find_similar(sounds, say),
                        key="missing-sounds:" + ("|".join(sorted(sounds)) or "all"), joins=["missing-sounds:all"],
                        locks=["sfx-library"], link="#library/sounds",
                        retry={"type": "sounds", "sounds": sounds[:100]})


@router.post("/api/sounds/missing/upload")
def upload_for_missing(sound: str = Form(..., max_length=200), file: UploadFile = File(...)):
    """Your own recording for a missing effect: kept in the sound-effects library under the effect's name (so later
    videos find it too) and used everywhere it was missing."""
    from app.api import workspace
    from app.studio import missing_sounds as ms
    ext = Path(file.filename or "").suffix.lower()
    file.filename = f"{sound.strip()[:80]}{ext}"
    saved = workspace.upload_sound(area="sfx", folder="recorded", file=file)
    path = workspace._areas()["sfx"] / saved["path"]
    return {**saved, "used_in": ms.use_file(sound, path)}
