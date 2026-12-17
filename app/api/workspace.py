"""Workspace pages: Projects overview, Runs & queue, Library, idea suggestions, reading an attached script,
Settings, editing the YouTube kit and a project's storage."""
import io
import time
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.media import frame
from app.ai import llm
from app.api.deps import _load, _require_idle
from app.bhim import store as bstore
from app.core import config, costs
from app.core.errors import QuotaExhausted
from app.studio import monitor
from app.studio import music
from app.studio import channels, growth, overview, prefs, storage, uploader

router = APIRouter()

KINDS = {".mp4": "video", ".mov": "video", ".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image",
         ".wav": "audio", ".mp3": "audio", ".m4a": "audio", ".srt": "text", ".md": "text", ".json": "text",
         ".txt": "text", ".pdf": "document", ".docx": "document"}


# ---------------------------------------------------------------- projects overview

@router.get("/api/overview")
def overview_all():
    cid = growth.active()                  # the profile switcher: only this channel's videos, queues and agents
    cards = overview.cards(cid)
    chats = bstore.list_sessions()
    runs = overview.runs(cards, chats, cid)
    spent = costs.month_total()
    return {"projects": cards, "runs": runs["count"],
            "attention": [{"slug": c["slug"], "title": c["title_hi"] or c["topic"], "part_of": c.get("part_of"),
                           "kind": c.get("kind"), **c["attention"]} for c in cards if c["attention"]],
            "chats": chats[:8], "usage": {"usd": round(spent, 2), "budget": prefs.budget() or None}}


@router.get("/api/runs")
def runs_page():
    cid = growth.active()
    return overview.runs(overview.cards(cid), bstore.list_sessions(), cid)


@router.get("/api/video-studio")
def video_studio_page():
    """Videos in progress, waiting for you or stopped, with the BHIM chat each came from."""
    sessions = bstore.list_sessions()
    whole = []
    for s in sessions:
        try:
            whole.append(bstore.load(s["id"]))
        except (OSError, ValueError, KeyError):
            continue                                  # one broken chat must not hide the page
    return {**overview.video_studio(overview.cards(growth.active()), sessions),
            "chat_videos": overview.chat_videos(whole, bstore.fdir)}


@router.get("/api/monitor")
def monitor_page():
    """Videos, parts, their queues and what they cost by the ledger. Reads only."""
    return monitor.overview(growth.active())


@router.get("/api/monitor/{slug}")
def monitor_video(slug: str):
    _load(slug)
    return monitor.detail(slug)


# ---------------------------------------------------------------- library

def _kind(p: Path) -> str:
    return KINDS.get(p.suffix.lower(), "other")


@router.get("/api/library")
def library():
    projects = []
    for c in overview.cards(growth.active()):
        root = storage.project_dir(c["slug"])
        files, total = [], 0
        for f in sorted(root.rglob("*")):
            rel = f.relative_to(root)
            if not f.is_file() or f.is_symlink() or rel.parts[0] in ("work",) or rel.parts[0].startswith(".") \
                    or f.name.endswith((".tmp", ".jsonl")) or ("lines" in rel.parts and rel.parts[0] != "takes") \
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
    changes: Optional[dict] = None          # {SETTING_KEY: value | None (= back to default)}


@router.get("/api/settings")
def get_settings():
    s = prefs.load()
    return {**s, "effective_budget": prefs.budget() or None,
            "keys": {"gemini": bool(config.GEMINI_API_KEY), "freesound": bool(config.FREESOUND_API_KEY)},
            "models": {"text": config.GEMINI_TEXT_MODEL, "fast": config.GEMINI_FAST_MODEL, "voice": config.GEMINI_TTS_MODEL,
                       "image": config.GEMINI_IMAGE_MODEL, "video": config.VEO_MODEL},
            "video": {"mode": "stills" if config.STILLS_MODE else "ai", "resolution": "x".join(map(str, frame.size("9:16" if prefs.value("VIDEO_ORIENTATION") == "vertical" else "16:9"))),
                      "burn_subtitles": config.CAN_BURN_SUBTITLES, "max_parallel": config.GEMINI_MAX_PARALLEL,
                      "veo_price": config.VEO_PRICE_PER_SECOND},
            "auto_review": config.AUTO_SCRIPT_REVIEW, "backup_dir": str(config.BACKUP_DIR),
            "groups": prefs.describe(), "history": prefs.history(), "database": _db_status(),
            "can_burn_subtitles": config.CAN_BURN_SUBTITLES}


def _db_status() -> dict:
    from app import db
    if not db.url():
        return {"configured": False}
    ok = db.enabled()
    out = {"configured": True, "connected": ok, "where": "127.0.0.1:5434 (Docker: hindi-video-studio-db)"}
    if ok:
        try:
            out["tables"] = {r["t"]: r["n"] for r in db.query(
                """SELECT relname AS t, n_live_tup AS n FROM pg_stat_user_tables ORDER BY relname""")}
        except Exception:  # noqa: BLE001
            pass
    return out


@router.put("/api/settings")
def put_settings(body: SettingsBody):
    try:
        if body.changes is not None:
            return prefs.save(body.changes)
        return prefs.save({"monthly_budget_usd": body.monthly_budget_usd})
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))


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
        size = uploader.tags_size(tags)
        if size > uploader.TAGS_MAX:
            raise HTTPException(400, f"These tags come to {size} of YouTube's {uploader.TAGS_MAX} characters (a tag with a "
                                     "space counts 2 extra, and commas count). Remove a few.")
        yt["tags"] = uploader.fit_tags(tags)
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
    final = working = takes_size = 0
    for f in root.rglob("*"):
        if f.is_file():
            parts = f.relative_to(root).parts
            if parts[0] == "takes" or (len(parts) > 2 and parts[1] == "kept"):
                takes_size += f.stat().st_size                 # earlier and rejected takes: you can remove them by hand
            elif parts[0] in ("publish", "script", "research", "production"):
                final += f.stat().st_size
            else:
                working += f.stat().st_size
    return {"final_mb": round(final / 1e6, 1), "working_mb": round(working / 1e6, 1), "takes_mb": round(takes_size / 1e6, 1)}


# ---------------------------------------------------------------- deleting files from the Library

class FileRef(BaseModel):
    type: str = Field(pattern="^(project|chat)$")
    id: str = Field(max_length=120)
    path: str = Field(max_length=500)


class DeleteFiles(BaseModel):
    items: List[FileRef] = Field(max_length=500)


PROTECTED = {"project.json", "PROGRESS.md", "asset-records.jsonl"}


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
            if f.resolve().relative_to(storage.project_dir(ref.id).resolve()).parts[0].lower() == "takes":          # this disk ignores case
                refused.append({"path": ref.path, "reason": "an earlier or rejected take - kept until the project is deleted"})
                continue
            if f.name.lower() in {p.lower() for p in PROTECTED}:
                refused.append({"path": ref.path, "reason": "the project's own record - move the whole project to the trash instead"})
                continue
            from app.studio import assets
            if assets.slot_of(ref.path) in assets.locks(ref.id):
                refused.append({"path": ref.path, "reason": "locked - unlock it in the video's Takes tab first"})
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


# ---------------------------------------------------------------- your own sounds and music

def _areas() -> dict:
    from app.media import sounds
    return sounds.areas()


SKIP_DIRS = {"_builtin", "_found"}
SOUND_EXT = {".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac"}
MAX_SOUND = 200 * 1024 * 1024


def _safe_part(s: str) -> str:
    import re
    s = re.sub(r"[^\w\- .]", "", s or "", flags=re.UNICODE).strip(" .")
    return s[:80]


@router.get("/api/library/sounds")
def my_sounds():
    out = {}
    for area, root in _areas().items():
        items = []
        if root.exists():
            for f in sorted(root.rglob("*")):
                rel = f.relative_to(root)
                if f.is_file() and not f.is_symlink() and f.suffix.lower() in SOUND_EXT and not (set(rel.parts) & SKIP_DIRS):
                    items.append({"path": rel.as_posix(), "name": f.name, "size": f.stat().st_size,
                                  "url": f"/sound-files/{area}/{rel.as_posix()}"})
        out[area] = items
    out["music_default"] = prefs.load().get("music_file")
    return out


@router.post("/api/library/sounds")
def upload_sound(area: str = Form(...), folder: str = Form(""), file: UploadFile = File(...)):
    """Add your own background sound, music or sound effect (checked with FFmpeg before it is kept)."""
    from app.media import ffmpeg as media
    roots = _areas()
    if area not in roots:
        raise HTTPException(400, "Choose background sound, music or sound effect")
    name = _safe_part(Path(file.filename or "sound").name)
    if Path(name).suffix.lower() not in SOUND_EXT:
        raise HTTPException(400, "Use an audio file: .mp3, .wav, .ogg, .m4a, .aac or .flac")
    sub = _safe_part(folder) if area != "music" else ""
    dst_dir = roots[area] / sub if sub else roots[area]
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / name
    n = 2
    while dst.exists():
        dst = dst_dir / f"{Path(name).stem}-{n}{Path(name).suffix}"
        n += 1
    tmp = dst.with_name(dst.name + ".part")
    size = 0
    with tmp.open("wb") as fh:
        while chunk := file.file.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_SOUND:
                fh.close()
                tmp.unlink(missing_ok=True)
                raise HTTPException(400, "That file is larger than 200 MB")
            fh.write(chunk)
    try:
        secs = media.duration(tmp)
        if not secs or secs <= 0:
            raise ValueError("no audio")
    except Exception:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise HTTPException(400, "That file isn't a playable audio file")
    tmp.replace(dst)
    rel = dst.relative_to(roots[area]).as_posix()
    return {"area": area, "path": rel, "name": dst.name, "seconds": round(secs, 1),
            "url": f"/sound-files/{area}/{rel}"}


class SoundRef(BaseModel):
    area: str = Field(pattern="^(ambience|music|sfx)$")
    path: str = Field(max_length=500)


@router.post("/api/library/sounds/delete")
def delete_sound(body: SoundRef):
    """Move one of your sounds to the trash (restorable for 30 days)."""
    from app.studio import trash
    root = _areas()[body.area]
    f = root / body.path
    if f.is_symlink() or not f.is_file() or not f.resolve().is_relative_to(root.resolve()) \
            or set(Path(body.path).parts) & SKIP_DIRS:
        raise HTTPException(404, "Not found")
    tid = trash.move_file(f, {"type": "asset", "id": body.area, "path": body.path})
    if body.area == "music" and prefs.load().get("music_file") == body.path:
        prefs.save({"music_file": None})
    return {"ok": True, "trash_id": tid}


class MusicDefault(BaseModel):
    file: Optional[str] = Field(None, max_length=300)   # a file in assets/music, "none", or null = first file


class MusicInfo(BaseModel):
    file: str = Field(max_length=300)
    source: str = Field("", max_length=300)
    licence: str = Field("", max_length=200)
    moods: str = Field("", max_length=200)


@router.get("/api/library/music")
def my_music():
    """Your music files with where each came from, its licence and the moods it suits."""
    return {"files": music.library()}


@router.put("/api/library/music-info")
def set_music_info(body: MusicInfo):
    try:
        return music.set_info(body.file, body.source, body.licence, body.moods)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))


@router.put("/api/library/music-default")
def set_music_default(body: MusicDefault):
    if body.file not in (None, "none") and not (config.MUSIC_DIR / body.file).is_file():
        raise HTTPException(404, "No such music file")
    prefs.save({"music_file": body.file})
    return {"music_file": body.file}
