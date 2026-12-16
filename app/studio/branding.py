"""Intro and ending videos.

Defaults live in assets/branding/ (used by every project). A project can use the default, its own
uploaded video, or none, set separately for the intro and the ending (the ending can also be
"same as intro"). The generated video goes between them at assembly.
"""
import filecmp
import shutil
import time
import uuid
from pathlib import Path
from typing import BinaryIO, Optional

from app.media import ffmpeg as media
from app.studio import assets, storage
from app.core.config import ROOT

DEFAULT_DIR = ROOT / "assets" / "branding"
KINDS = ("intro", "outro")
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
MAX_MB = 500


def _find(folder: Path, kind: str) -> Optional[Path]:
    if not folder.exists():
        return None
    return next((p for p in sorted(folder.glob(f"{kind}.*")) if p.suffix.lower() in VIDEO_EXT), None)


def set_aside(f: Path) -> None:
    """A replaced or removed intro, ending or logo is kept in previous/ beside it (nothing purges it)."""
    if assets.locate(f):                    # inside a video: kept with the video's takes
        assets.discard(f)
        return
    keep = f.parent / "previous"
    keep.mkdir(exist_ok=True)
    f.rename(keep / f"{f.stem}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}{f.suffix}")


def default_file(kind: str) -> Optional[Path]:
    return _find(DEFAULT_DIR, kind)


def project_file(slug: str, kind: str) -> Optional[Path]:
    return _find(storage.project_dir(slug) / "branding", kind)


def info(path: Optional[Path]) -> Optional[dict]:
    if not path:
        return None
    try:
        dur = round(media.duration(path), 1)
    except Exception:  # noqa: BLE001
        dur = None
    return {"name": path.name, "seconds": dur, "size_mb": round(path.stat().st_size / 1e6, 1)}


def defaults() -> dict:
    out = {}
    for k in KINDS:
        f = default_file(k)
        out[k] = info(f)
        if f:
            out[k]["url"] = f"/assets/branding/{f.name}"
    return out


def save(stream: BinaryIO, filename: str, folder: Path, kind: str) -> Path:
    """Store an uploaded video as <folder>/<kind>.<ext> after checking it really is a playable video."""
    if kind not in KINDS:
        raise ValueError("kind must be intro or outro")
    ext = Path(filename).suffix.lower()
    if ext not in VIDEO_EXT:
        raise ValueError(f"Please upload a video file ({', '.join(sorted(VIDEO_EXT))})")
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".upload-{kind}{ext}"
    size = 0
    with tmp.open("wb") as f:
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_MB * 1024 * 1024:
                f.close()
                tmp.unlink()
                raise ValueError(f"Video is larger than {MAX_MB} MB")
            f.write(chunk)
    try:
        media.check_video(tmp)
    except Exception as e:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"Couldn't read that video: {str(e)[:150]}") from e
    for old in folder.glob(f"{kind}.*"):
        set_aside(old)                     # the earlier file is preserved
    dst = folder / f"{kind}{ext}"
    tmp.replace(dst)
    return dst


def copy_to_default(src: Path, kind: str) -> Path:
    DEFAULT_DIR.mkdir(parents=True, exist_ok=True)
    for old in list(DEFAULT_DIR.glob(f"{kind}.*")):
        set_aside(old)
    dst = DEFAULT_DIR / f"{kind}{src.suffix.lower()}"
    shutil.copyfile(src, dst)
    return dst


def remove_default(kind: str) -> None:
    for old in list(DEFAULT_DIR.glob(f"{kind}.*")):
        set_aside(old)


def same_clip(a: Optional[Path], b: Optional[Path]) -> bool:
    """The same video, even when it was uploaded twice under two names: it mustn't play twice in a row."""
    return bool(a and b) and (a == b or filecmp.cmp(a, b, shallow=False))


def resolve(d: dict, kind: str) -> Optional[Path]:
    """The file this project will actually use for the intro/ending (or None)."""
    s = d.get("settings") or {}
    mode = s.get(f"{kind}_mode", "default")
    if kind == "outro" and mode == "same_as_intro":
        return resolve(d, "intro")
    if mode == "none":
        return None
    if mode == "custom":
        return project_file(d["slug"], kind)
    if mode == "channel":
        from app.studio import channels
        cid = s.get("channel_id")
        return channels.media_file(cid, kind) if cid and channels.get(cid) else None
    return default_file(kind)


def project_status(d: dict) -> dict:
    out = {}
    for k in KINDS:
        s = d.get("settings") or {}
        f = project_file(d["slug"], k)
        used = resolve(d, k)
        ch = None
        if s.get("channel_id"):
            from app.studio import channels
            c = channels.get(s["channel_id"])
            cf = channels.media_file(s["channel_id"], k) if c else None
            ch = {"name": c["name"], **(info(cf) | {"url": c[k]["url"]} if cf else {})} if c else None
        out[k] = {"mode": s.get(f"{k}_mode", "default"),
                  "custom": info(f) | {"url": f"/files/{d['slug']}/branding/{f.name}"} if f else None,
                  "default": defaults()[k], "channel": ch,
                  "used": info(used)}
    return out
