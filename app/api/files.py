"""Thumbnails, file lists and downloads."""
from pathlib import Path
from typing import Dict, Optional

from fastapi import BackgroundTasks, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import pipeline
from app.studio import storage
from fastapi import APIRouter
from app.api.deps import _load, _require_idle

router = APIRouter()


class ThumbText(BaseModel):
    text: str = Field(min_length=1, max_length=120)


@router.post("/api/projects/{slug}/thumbnail-title")
def redo_thumbnail_title(slug: str, body: ThumbText):
    d = _load(slug)
    _require_idle(d)
    if not (storage.project_dir(slug) / "publish" / "thumbnail.jpg").exists():
        raise HTTPException(409, "Thumbnails are made when you approve the final video")
    pipeline.submit(slug, "thumbnail", lambda: pipeline.redo_title_thumbnail(slug, body.text.strip()))
    return {"ok": True}


@router.post("/api/projects/{slug}/social-thumbnails")
def redo_social_thumbnails(slug: str):
    d = _load(slug)
    _require_idle(d)
    if not (storage.project_dir(slug) / "publish" / "thumbnail.jpg").exists():
        raise HTTPException(409, "Thumbnails are made when you approve the final video")
    pipeline.submit(slug, "thumbnail", lambda: pipeline.redo_social(slug))
    return {"ok": True}


def _downloadable(slug: str):
    root = storage.project_dir(slug)
    for f in sorted(root.rglob("*")):
        rel_ = f.relative_to(root)
        if f.is_file() and not f.is_symlink() and not any(part.startswith(".") for part in rel_.parts) \
                and rel_.parts[0] != "work" and not f.name.endswith(".tmp"):
            yield f, rel_


@router.get("/api/projects/{slug}/files")
def list_files(slug: str):
    _load(slug)
    groups: Dict[str, list] = {}
    for f, rel_ in _downloadable(slug):
        folder = rel_.parts[0] if len(rel_.parts) > 1 else "project"
        groups.setdefault(folder, []).append({"path": str(rel_), "name": f.name, "size": f.stat().st_size})
    return groups


@router.get("/api/projects/{slug}/download.zip")
def download_zip(slug: str, background: BackgroundTasks, folder: Optional[str] = None):
    import tempfile
    import zipfile
    _load(slug)
    tmp = Path(tempfile.mkstemp(suffix=".zip")[1])
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for f, rel_ in _downloadable(slug):
            if folder and (rel_.parts[0] if len(rel_.parts) > 1 else "project") != folder:
                continue
            # videos/images are already compressed - store them as-is (much faster)
            ctype = zipfile.ZIP_STORED if f.suffix.lower() in (".mp4", ".mov", ".png", ".jpg", ".wav", ".mp3") else zipfile.ZIP_DEFLATED
            z.write(f, f"{slug}/{rel_}", compress_type=ctype)
    background.add_task(tmp.unlink, missing_ok=True)
    return FileResponse(tmp, media_type="application/zip",
                        filename=f"{slug}{'-' + folder if folder else ''}.zip")


@router.post("/api/projects/{slug}/shorts")
def make_shorts(slug: str):
    """1-3 vertical Shorts cut from the finished video: no new pictures or voice."""
    d = _load(slug)
    _require_idle(d)
    if not (d.get("final") or {}).get("video"):
        raise HTTPException(409, "Make the video first - Shorts are cut from it")
    if d.get("kind") == "series":
        raise HTTPException(409, "Make Shorts from a part of the long video")
    from app.pipeline import shorts
    pipeline.submit(slug, "shorts", lambda: shorts.make_shorts(slug))
    return {"ok": True}
