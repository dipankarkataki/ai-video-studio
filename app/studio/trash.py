"""Trash: a deleted project is moved to projects/.trash/ and can be restored for TRASH_DAYS days.

Nothing is removed for good until it has been in the trash that long (or the creator empties it).
"""
import json
import shutil
import time
from pathlib import Path
from typing import List

from app.studio import storage

TRASH_DAYS = 30


def _dir() -> Path:
    d = storage.PROJECTS_DIR / ".trash"
    d.mkdir(parents=True, exist_ok=True)
    return d


def move(slug: str, reason: str = "deleted by you", parts: List[str] = ()) -> str:
    """Move a project folder (and, for a long video, its part projects) into the trash; returns the trash id."""
    part_ids = [move(p, f"part of {slug}") for p in parts if storage.project_dir(p).exists()]
    src = storage.project_dir(slug)
    tid = f"{slug}--{int(time.time() * 1000)}"
    dst = _dir() / tid
    shutil.move(str(src), str(dst))
    (dst / ".trashed.json").write_text(json.dumps({"slug": slug, "at": time.time(), "reason": reason,
                                                   "parts": part_ids}))
    return tid


def items() -> List[dict]:
    out = []
    for p in sorted(_dir().iterdir(), reverse=True):
        meta = p / ".trashed.json"
        if not meta.exists():
            continue
        m = json.loads(meta.read_text())
        if m.get("reason", "").startswith("part of "):
            continue  # shown and restored with its long video
        try:
            d = json.loads((p / "project.json").read_text())
        except (OSError, ValueError):
            d = {}
        size = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
        out.append({"id": p.name, "slug": m["slug"], "title": (d.get("script") or {}).get("title_hi") or d.get("topic"),
                    "kind": d.get("kind"), "deleted_at": m["at"], "reason": m.get("reason", ""),
                    "size_mb": round(size / 1e6, 1),
                    "purge_at": m["at"] + TRASH_DAYS * 86400})
    return out


def _item(tid: str) -> Path:
    p = _dir() / tid
    if "/" in tid or tid.startswith(".") or not (p / ".trashed.json").exists():
        raise FileNotFoundError(tid)
    return p


def restore(tid: str) -> str:
    """Put a project back; returns its slug (a new one if the old name is taken)."""
    p = _item(tid)
    m = json.loads((p / ".trashed.json").read_text())
    slug = m["slug"] if not storage.project_dir(m["slug"]).exists() else storage.unique_slug(m["slug"])
    (p / ".trashed.json").unlink()
    shutil.move(str(p), str(storage.project_dir(slug)))
    if slug != m["slug"]:
        storage.update(slug, lambda d: d.__setitem__("slug", slug))
    for pid in m.get("parts", []):  # a long video: its parts come back too
        try:
            restore(pid)
        except FileNotFoundError:
            pass
    storage.log(slug, "Restored from the trash")
    return slug


def purge(tid: str) -> None:
    p = _item(tid)
    for pid in json.loads((p / ".trashed.json").read_text()).get("parts", []):
        shutil.rmtree(_dir() / pid, ignore_errors=True)
    shutil.rmtree(p)


def purge_expired() -> int:
    n = 0
    cutoff = time.time() - TRASH_DAYS * 86400
    for it in items():
        if it["deleted_at"] < cutoff:
            purge(it["id"])
            n += 1
    for it in file_items():
        if it["at"] < cutoff:
            purge_file(it["id"])
            n += 1
    return n



# ---------------------------------------------------------------- single files (from the Library)

def _files_dir() -> Path:
    d = _dir() / "_files"
    d.mkdir(parents=True, exist_ok=True)
    return d


def move_file(src: Path, origin: dict) -> str:
    """Move one file to the trash. `origin` = {"type": "project"|"chat", "id": ..., "path": ...} for restoring."""
    import secrets
    tid = f"{int(time.time() * 1000)}-{secrets.token_hex(3)}"
    dst = _files_dir() / tid / src.name
    dst.parent.mkdir(parents=True)
    size = src.stat().st_size
    shutil.move(str(src), str(dst))
    (dst.parent / ".trashed.json").write_text(json.dumps({"origin": origin, "name": src.name, "size": size,
                                                         "at": time.time()}, ensure_ascii=False))
    return tid


def file_items() -> List[dict]:
    out = []
    for p in sorted(_files_dir().iterdir(), reverse=True):
        meta = p / ".trashed.json"
        if meta.exists():
            m = json.loads(meta.read_text())
            out.append({"id": p.name, **m, "purge_at": m["at"] + TRASH_DAYS * 86400})
    return out


def _file_item(tid: str) -> Path:
    p = _files_dir() / tid
    if "/" in tid or tid.startswith(".") or not (p / ".trashed.json").exists():
        raise FileNotFoundError(tid)
    return p


def restore_file(tid: str) -> dict:
    """Put a file back where it was (a new name if that place is taken). Returns its origin."""
    p = _file_item(tid)
    m = json.loads((p / ".trashed.json").read_text())
    o = m["origin"]
    if o["type"] == "project":
        base = storage.project_dir(o["id"])
    elif o["type"] == "asset":
        from app.media import sounds
        base = sounds.areas()[o["id"]]
    else:
        from app.bhim import store as bstore
        base = bstore.fdir(o["id"])
    if not base.exists():
        raise FileNotFoundError("Its project or chat no longer exists - restore that first")
    dst = base / o["path"]
    if dst.exists():
        dst = dst.with_name(f"{dst.stem}-restored{dst.suffix}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(p / m["name"]), str(dst))
    shutil.rmtree(p)
    if o["type"] == "chat":
        from app.bhim import store as bstore
        bstore.register_file(o["id"], dst, "user", "restored from the trash")
    return {**o, "path": dst.relative_to(base).as_posix()}


def purge_file(tid: str) -> None:
    shutil.rmtree(_file_item(tid))
