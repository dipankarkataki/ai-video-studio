"""Settings → backups: copy videos, pictures, audio and books to another drive."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import tasks
from app.studio import media_backup

router = APIRouter()


class Where(BaseModel):
    folder: str = Field(min_length=1, max_length=500)


@router.get("/api/media-backup")
def status():
    return {"volumes": media_backup.volumes(), "last": media_backup.last()}


@router.post("/api/media-backup")
def start(body: Where):
    try:
        dest = str(media_backup.target(body.folder))
    except ValueError as e:
        raise HTTPException(422, str(e))
    tasks.submit("media_backup", "Media backup", lambda say: media_backup.run(dest, say), key="media_backup",
                 link="#settings/system")
    return {"ok": True}
