"""Workspace pages: Projects overview, Runs & queue, Library, idea suggestions, reading an attached script,
Settings, editing the YouTube kit and a project's storage."""
import io
import time
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.ai import llm
from app.api.deps import _load, _require_idle
from app.bhim import store as bstore
from app.core import config, costs
from app.core.errors import QuotaExhausted
from app.studio import channels, overview, prefs, storage

router = APIRouter()

KINDS = {".mp4": "video", ".mov": "video", ".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image",
         ".wav": "audio", ".mp3": "audio", ".m4a": "audio", ".srt": "text", ".md": "text", ".json": "text",
         ".txt": "text", ".pdf": "document", ".docx": "document"}


# ---------------------------------------------------------------- projects overview

@router.get("/api/overview")
def overview_all():
    cards = overview.cards()
    chats = bstore.list_sessions()
    runs = overview.runs(cards, chats)
    spent = costs.month_total()
    return {"projects": cards, "runs": runs["count"],
            "attention": [{"slug": c["slug"], "title": c["title_hi"] or c["topic"], "part_of": c.get("part_of"),
                           "kind": c.get("kind"), **c["attention"]} for c in cards if c["attention"]],
            "chats": chats[:8], "usage": {"usd": round(spent, 2), "budget": prefs.budget() or None}}


@router.get("/api/runs")
def runs_page():
    cards = overview.cards()
    return overview.runs(cards, bstore.list_sessions())


# ---------------------------------------------------------------- library

def _kind(p: Path) -> str:
    return KINDS.get(p.suffix.lower(), "other")


@router.get("/api/library")
def library():
    projects = []
    for c in overview.cards():
        root = storage.project_dir(c["slug"])
        files, total = [], 0
        for f in sorted(root.rglob("*")):
            rel = f.relative_to(root)
            if not f.is_file() or f.is_symlink() or rel.parts[0] in ("work",) or rel.parts[0].startswith(".") \
                    or f.name.endswith((".tmp", ".jsonl")) or "lines" in rel.parts \
                    or f.name in ("project.json", "PROGRESS.md"):
                continue
            size = f.stat().st_size
            total += size
            files.append({"path": str(rel), "name": f.name, "size": size, "kind": _kind(f),
                          "url": f"/files/{c['slug']}/{rel}", "mtime": f.stat().st_mtime})
        projects.append({"slug": c["slug"], "title": c["title_hi"] or c["topic"], "kind": c.get("kind"),
                         "part_of": c.get("part_of"), "size": total, "files": files})
    chats = []
    for s in bstore.list_sessions():
        if not s["files"]:
            continue
        d = bstore.load(s["id"])
        chats.append({"id": s["id"], "title": s["title"], "size": sum(f.get("size", 0) for f in d["files"]),
                      "files": [{"path": f["path"], "name": f["name"], "size": f.get("size", 0), "kind": f.get("kind"),
                                 "by": f.get("by"), "url": f"/bhim-files/{s['id']}/files/{f['path']}"}
                                for f in d["files"]]})
    return {"projects": projects, "chats": chats}


# ---------------------------------------------------------------- new video helpers

class IdeasBody(BaseModel):
    genre: str = "educational"
    channel_id: Optional[str] = None
    hint: str = Field("", max_length=500)


@router.post("/api/ideas")
def ideas(body: IdeasBody):
    costs.project.set("other")
    costs.step.set("ideas")
    past = [c["title_hi"] or c["topic"] for c in overview.cards()][:20]
    try:
        return {"ideas": llm.suggest_ideas(body.genre, channels.brief(channels.get(body.channel_id)), body.hint, past)}
    except QuotaExhausted as e:
        raise HTTPException(429, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Couldn't get ideas right now: {str(e)[:150]}")


MAX_SCRIPT_FILE = 20 * 1024 * 1024


@router.post("/api/extract-text")
def extract_text(file: UploadFile = File(...)):
    """Read the text of an attached script (.txt, .md, .docx, .pdf) so it can be used as your own script."""
    name = (file.filename or "").lower()
    data = file.file.read(MAX_SCRIPT_FILE + 1)
    if len(data) > MAX_SCRIPT_FILE:
        raise HTTPException(400, "That file is larger than 20 MB")
    try:
        if name.endswith((".txt", ".md")):
            text = data.decode("utf-8-sig", errors="replace")
        elif name.endswith(".docx"):
            import docx
            text = "\n\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs if p.text.strip())
        elif name.endswith(".pdf"):
            from pypdf import PdfReader
            text = "\n\n".join((pg.extract_text() or "").strip() for pg in PdfReader(io.BytesIO(data)).pages)
        else:
            raise HTTPException(400, "Attach a .txt, .md, .docx or .pdf file")
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Couldn't read that file: {str(e)[:150]}")
    text = text.strip()
    if not text:
        raise HTTPException(400, "No text found in that file (a scanned PDF has no text layer)")
    return {"text": text, "words": len(text.split()), "name": file.filename}


# ---------------------------------------------------------------- settings

class SettingsBody(BaseModel):
    monthly_budget_usd: Optional[float] = Field(None, ge=0, le=100000)


@router.get("/api/settings")
def get_settings():
    s = prefs.load()
    return {**s, "effective_budget": prefs.budget() or None,
            "keys": {"gemini": bool(config.GEMINI_API_KEY), "freesound": bool(config.FREESOUND_API_KEY)},
            "models": {"text": config.GEMINI_TEXT_MODEL, "fast": config.GEMINI_FAST_MODEL, "voice": config.GEMINI_TTS_MODEL,
                       "image": config.GEMINI_IMAGE_MODEL, "video": config.VEO_MODEL},
            "video": {"mode": "stills" if config.STILLS_MODE else "ai", "resolution": f"{config.WIDTH}x{config.HEIGHT}",
                      "burn_subtitles": config.CAN_BURN_SUBTITLES, "max_parallel": config.GEMINI_MAX_PARALLEL,
                      "veo_price": config.VEO_PRICE_PER_SECOND},
            "auto_review": config.AUTO_SCRIPT_REVIEW, "backup_dir": str(config.BACKUP_DIR)}


@router.put("/api/settings")
def put_settings(body: SettingsBody):
    return prefs.save({"monthly_budget_usd": body.monthly_budget_usd})


# ---------------------------------------------------------------- YouTube kit edits

class YouTubeEdit(BaseModel):
    title: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=5000)
    tags: Optional[List[str]] = None
    pinned_comment: Optional[str] = Field(None, max_length=1000)


@router.patch("/api/projects/{slug}/youtube")
def edit_youtube(slug: str, body: YouTubeEdit):
    """Save your edits to the title, description, tags and pinned comment (and the files in publish/)."""
    from app.pipeline import publish
    d = _load(slug)
    _require_idle(d)
    yt = (d.get("final") or {}).get("youtube")
    if not yt:
        raise HTTPException(409, "The YouTube kit is made when you approve the final video")
    if body.title is not None:
        yt["title"] = body.title.strip()
    if body.description is not None:
        yt["full_description"] = body.description.strip()
    if body.tags is not None:
        tags = [t.strip() for t in body.tags if t.strip()]
        if sum(len(t) for t in tags) > 500:
            raise HTTPException(400, "YouTube allows at most 500 characters of tags")
        yt["tags"] = tags
    if body.pinned_comment is not None:
        yt["pinned_comment"] = body.pinned_comment.strip()
    yt["edited_at"] = time.time()
    storage.update(slug, lambda x: x["final"].__setitem__("youtube", yt))
    publish.write_youtube_files(slug, yt)
    storage.log(slug, "YouTube kit edited by you")
    return yt


# ---------------------------------------------------------------- storage

@router.get("/api/projects/{slug}/storage")
def project_storage(slug: str):
    _load(slug)
    root = storage.project_dir(slug)
    final = working = 0
    for f in root.rglob("*"):
        if f.is_file():
            if f.relative_to(root).parts[0] in ("publish", "script", "research", "production"):
                final += f.stat().st_size
            else:
                working += f.stat().st_size
    return {"final_mb": round(final / 1e6, 1), "working_mb": round(working / 1e6, 1)}


# ---------------------------------------------------------------- deleting files from the Library

class FileRef(BaseModel):
    type: str = Field(pattern="^(project|chat)$")
    id: str = Field(max_length=120)
    path: str = Field(max_length=500)


class DeleteFiles(BaseModel):
    items: List[FileRef] = Field(max_length=500)


PROTECTED = {"project.json", "PROGRESS.md"}


def _resolve(ref: FileRef) -> Path:
    """The file on disk - only ever inside that project's or chat's own folder."""
    base = storage.project_dir(ref.id) if ref.type == "project" else bstore.fdir(ref.id)
    f = (base / ref.path)
    if f.is_symlink() or not f.is_file() or not f.resolve().is_relative_to(base.resolve()):
        raise FileNotFoundError(ref.path)
    return f


@router.post("/api/library/delete")
def delete_files(body: DeleteFiles):
    """Move files to the trash (restorable for 30 days). Files a project still uses are refused with the way
    to change them instead, so a project can never be broken from the Library."""
    from app.studio import trash
    deleted, refused = [], []
    for ref in body.items:
        try:
            f = _resolve(ref)
        except (FileNotFoundError, ValueError):
            refused.append({"path": ref.path, "reason": "not found"})
            continue
        if ref.type == "project":
            if f.name in PROTECTED:
                refused.append({"path": ref.path, "reason": "the project's own record - move the whole project to the trash instead"})
                continue
            d = storage.load(ref.id)
            if (d.get("job") or {}).get("state") == "running":
                refused.append({"path": ref.path, "reason": "the project is working right now - try again when it's idle"})
                continue
            import json
            used = {k: v for k, v in d.items() if k not in ("log", "cleanup", "autofixes", "review", "advice")}
            if ref.path in json.dumps(used, ensure_ascii=False):
                refused.append({"path": ref.path, "reason": "used by the project - change it there (reject the image, "
                                                            "remove the scene, or move the whole project to the trash)"})
                continue
        tid = trash.move_file(f, ref.model_dump())
        if ref.type == "chat":
            bstore.update(ref.id, lambda x, p=ref.path: x.__setitem__("files", [y for y in x["files"] if y["path"] != p]))
        else:
            storage.log(ref.id, f"Moved to the trash from the Library: {ref.path}")
        deleted.append({"path": ref.path, "trash_id": tid})
    return {"deleted": deleted, "refused": refused}


@router.get("/api/library/trash")
def trashed_files():
    from app.studio import trash
    return {"items": trash.file_items(), "days": trash.TRASH_DAYS}


@router.post("/api/library/trash/{tid}/restore")
def restore_file(tid: str):
    from app.studio import trash
    try:
        return trash.restore_file(tid)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e) if "exists" in str(e) else "Not in the trash")


@router.delete("/api/library/trash/{tid}")
def purge_file(tid: str):
    from app.studio import trash
    try:
        trash.purge_file(tid)
    except FileNotFoundError:
        raise HTTPException(404, "Not in the trash")
    return {"ok": True}
