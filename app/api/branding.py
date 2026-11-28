"""Intro and ending videos (default and per project)."""

from fastapi import File, Form, HTTPException, UploadFile

from app.studio import branding
from app.studio import storage
from fastapi import APIRouter
from app.api.deps import _load

router = APIRouter()


def _kind(kind: str) -> str:
    if kind not in branding.KINDS:
        raise HTTPException(404, "Use intro or outro")
    return kind


@router.get("/api/branding")
def get_branding():
    return branding.defaults()


@router.post("/api/branding/{kind}")
def set_default_branding(kind: str, file: UploadFile = File(...)):
    try:
        branding.save(file.file, file.filename or "video.mp4", branding.DEFAULT_DIR, _kind(kind))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return branding.defaults()


@router.delete("/api/branding/{kind}")
def delete_default_branding(kind: str):
    branding.remove_default(_kind(kind))
    return branding.defaults()


@router.post("/api/projects/{slug}/branding/{kind}")
def set_project_branding(slug: str, kind: str, file: UploadFile = File(...), make_default: bool = Form(False)):
    d = _load(slug)
    if d.get("cleaned") or d.get("stage") == "done":
        raise HTTPException(409, "This video is approved - re-open it for editing first")
    try:
        f = branding.save(file.file, file.filename or "video.mp4", storage.project_dir(slug) / "branding", _kind(kind))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if make_default:
        branding.copy_to_default(f, kind)
    storage.update(slug, lambda x: x["settings"].__setitem__(f"{kind}_mode", "custom"))
    storage.log(slug, f"{'Intro' if kind == 'intro' else 'Ending'} video uploaded: {file.filename}"
                + (" (also saved as the default)" if make_default else ""))
    return branding.project_status(_load(slug))


@router.post("/api/projects/{slug}/branding/{kind}/make-default")
def make_project_branding_default(slug: str, kind: str):
    _load(slug)
    f = branding.project_file(slug, _kind(kind))
    if not f:
        raise HTTPException(404, "No uploaded video for this project")
    branding.copy_to_default(f, kind)
    return branding.defaults()
