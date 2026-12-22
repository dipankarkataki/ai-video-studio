"""Thumbnails, file lists and downloads."""
from pathlib import Path
from typing import Dict, Optional

from fastapi import BackgroundTasks, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import pipeline
from app.intelligence import packaging
from app.studio import storage
from fastapi import APIRouter
from app.api.deps import _load, _require_idle

router = APIRouter()


class ThumbText(BaseModel):
    text: str = Field(min_length=1, max_length=120)


class ThumbPick(BaseModel):
    path: str = Field(min_length=1, max_length=200)


def _has_thumbnail(slug: str) -> bool:
    pub = storage.project_dir(slug) / "publish"
    return (pub / "thumbnail-title.jpg").exists() or (pub / "thumbnail.jpg").exists()


@router.get("/api/projects/{slug}/thumbnail-choices")
def thumbnail_choices(slug: str):
    _load(slug)
    return {"choices": pipeline.thumbnail_choices(slug)}


@router.post("/api/projects/{slug}/thumbnail")
def choose_thumbnail(slug: str, body: ThumbPick):
    """Use a picture already in the project as the thumbnail. Free: nothing is drawn."""
    d = _load(slug)
    _require_idle(d)
    if not (d.get("final") or {}).get("video"):
        raise HTTPException(409, "Make the video first")
    try:
        pipeline.choose_thumbnail(slug, body.path)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    return {"ok": True}


@router.post("/api/projects/{slug}/thumbnail-title")
def redo_thumbnail_title(slug: str, body: ThumbText):
    d = _load(slug)
    _require_idle(d)
    if not _has_thumbnail(slug):
        raise HTTPException(409, "Thumbnails are made when you approve the final video")
    pipeline.submit(slug, "thumbnail", pipeline.Call("redo_title_thumbnail", slug, body.text.strip()))
    return {"ok": True}


@router.post("/api/projects/{slug}/social-thumbnails")
def redo_social_thumbnails(slug: str):
    d = _load(slug)
    _require_idle(d)
    if not _has_thumbnail(slug):
        raise HTTPException(409, "Thumbnails are made when you approve the final video")
    pipeline.submit(slug, "thumbnail", pipeline.Call("redo_social", slug))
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
    import os
    import tempfile
    import zipfile
    _load(slug)
    fd, name = tempfile.mkstemp(suffix=".zip")
    os.close(fd)                      # only the name is needed: zipfile opens it itself
    tmp = Path(name)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for f, rel_ in _downloadable(slug):
                if folder and (rel_.parts[0] if len(rel_.parts) > 1 else "project") != folder:
                    continue
                # videos/images are already compressed - store them as-is (much faster)
                ctype = zipfile.ZIP_STORED if f.suffix.lower() in (".mp4", ".mov", ".png", ".jpg", ".wav", ".mp3") else zipfile.ZIP_DEFLATED
                z.write(f, f"{slug}/{rel_}", compress_type=ctype)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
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
    pipeline.submit(slug, "shorts", pipeline.Call("app.pipeline.shorts:make_shorts", slug))
    return {"ok": True}


@router.get("/api/projects/{slug}/packaging")
def packaging_lab(slug: str):
    return packaging.view(_load(slug))


def _concept(slug: str, n: int) -> dict:
    d = _load(slug)
    _require_idle(d)
    if not 1 <= n <= len(packaging.concepts(d)):
        raise HTTPException(404, "No such thumbnail concept")
    return d


@router.post("/api/projects/{slug}/packaging/{n}/draw")
def draw_concept(slug: str, n: int):
    """Draw one concept (one paid picture, only on your click)."""
    _concept(slug, n)
    pipeline.submit(slug, "thumbnail", pipeline.Call("draw_concept", slug, n))
    return {"ok": True}


@router.post("/api/projects/{slug}/packaging/{n}/use")
def use_concept(slug: str, n: int):
    _concept(slug, n)
    try:
        pipeline.use_concept(slug, n)
    except FileNotFoundError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}

