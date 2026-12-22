"""Project folders + project.json (the single source of truth for every step).

Every save also re-renders PROGRESS.md, the human-readable production log, until the
project has been cleaned up after final approval."""
import copy
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional

from app.core.config import PROJECTS_DIR
from app.core.security import valid_slug

_locks: Dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()

SUBDIRS = ["research", "script", "audio", "images", "video", "production", "publish", "work"]


def lock_for(slug: str) -> threading.RLock:
    with _locks_guard:
        return _locks.setdefault(slug, threading.RLock())


def slugify(text: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return text[:60].strip("-") or "video"


def project_dir(slug: str) -> Path:
    """The project's folder. The slug is checked so a crafted id can never point outside the projects folder."""
    if not valid_slug(slug):
        raise FileNotFoundError(f"Invalid project id: {slug[:40]!r}")
    return PROJECTS_DIR / slug


def unique_slug(base: str) -> str:
    slug, n = slugify(base), 2
    candidate = slug
    while project_dir(candidate).exists():
        candidate = f"{slug}-{n}"
        n += 1
    return candidate


def create_project(slug: str, data: dict) -> dict:
    d = project_dir(slug)
    d.mkdir(parents=True)
    for sub in SUBDIRS:
        (d / sub).mkdir()
    data.setdefault("created_at", time.strftime("%Y-%m-%d %H:%M:%S"))
    data["slug"] = slug
    from app.studio import guidelines
    data.setdefault("guidelines", guidelines.versions())    # which amended instructions this video was made under
    from app.core import config
    data.setdefault("made_with", {"text": config.GEMINI_TEXT_MODEL, "images": config.GEMINI_IMAGE_MODEL,
                                  "voice": config.GEMINI_TTS_MODEL})      # the tools and their versions, for later comparison
    data.setdefault("log", []).append({"at": time.time(), "event": f"Project folder created: projects/{slug}/"})
    save(slug, data)
    return data


def split_uploads(d: dict) -> dict:
    """Attached files (a list the Video Assistant kept under "uploads") move to "attachments"; "uploads" stays the dict of
    YouTube upload records. Safe to call on any project, new or old."""
    u = d.get("uploads")
    if isinstance(u, list):
        d["attachments"] = [*d.get("attachments", []), *u]
        d["uploads"] = {}
    return d


def load(slug: str) -> dict:
    path = project_dir(slug) / "project.json"
    if not path.exists():
        raise FileNotFoundError(slug)
    return split_uploads(json.loads(path.read_text(encoding="utf-8")))


LOG_KEEP = 300  # recent log entries kept in project.json; older ones move to log-archive.jsonl


def _temp_beside(path: Path) -> Path:
    """A temporary name next to `path` that no other writer uses (so two saves can never mix their halves)."""
    return path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")


def save(slug: str, data: dict) -> None:
    """Write project.json (and PROGRESS.md) atomically, under the project's lock: a save that does not go through
    update() still never interleaves with one that does."""
    path = project_dir(slug) / "project.json"
    with lock_for(slug):
        log = data.get("log") or []
        if len(log) > LOG_KEEP:  # keep project.json small and fast: archive the oldest entries
            with (project_dir(slug) / "log-archive.jsonl").open("a", encoding="utf-8") as f:
                for e in log[:-LOG_KEEP]:
                    f.write(json.dumps(e, ensure_ascii=False) + "\n")
            data["log"] = log[-LOG_KEEP:]
        tmp = _temp_beside(path)
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        with _summaries_guard:
            _summaries.pop(str(path), None)
        if not data.get("cleaned"):
            from app.studio.progress import render  # local import: progress imports storage helpers
            prog = project_dir(slug) / "PROGRESS.md"
            ptmp = _temp_beside(prog)
            try:
                ptmp.write_text(render(data), encoding="utf-8")
                ptmp.replace(prog)
            finally:
                ptmp.unlink(missing_ok=True)


def update(slug: str, fn: Callable[[dict], Optional[dict]]) -> dict:
    """Load → mutate → save under the project's lock. fn may mutate in place."""
    with lock_for(slug):
        data = load(slug)
        result = fn(data)
        if result is not None:
            data = result
        save(slug, data)
        return data


def log(slug: str, event: str) -> None:
    """Append a line to the production log (shown in PROGRESS.md)."""
    update(slug, lambda d: d.setdefault("log", []).append({"at": time.time(), "event": event}))


# project.json path -> ((mtime_ns, size, inode), its summary): the listing is asked for constantly (every page's
# overview, the queue, growth...) and most projects did not change since the last time.
_summaries: Dict[str, tuple] = {}
_summaries_guard = threading.Lock()


def _summary(d: dict) -> dict:
    return {
        "slug": d["slug"],
        "topic": d.get("topic"),
        "title_hi": (d.get("script") or {}).get("title_hi"),
        "stage": d.get("stage"),
        "created_at": d.get("created_at"),
        "job": d.get("job"),
        "queue": d.get("queue") or [],
        "kind": d.get("kind"),
        "channel_id": (d.get("settings") or {}).get("channel_id"),    # whose video this is (growth._mine)
        "part_of": d.get("part_of"),
        "parts": len((d.get("series") or {}).get("parts", [])) or None,
    }


def list_projects() -> List[dict]:
    """Every project's summary, newest first. A project.json is read again only when it changed."""
    out, found = [], []
    for p in PROJECTS_DIR.iterdir():
        try:
            found.append((p.stat().st_mtime, p))
        except FileNotFoundError:      # gone since it was listed (e.g. the temporary file of a save): nothing to show
            continue
    for _, p in sorted(found, key=lambda e: e[0], reverse=True):
        pj = p / "project.json"
        try:
            st = pj.stat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        stamp, key = (st.st_mtime_ns, st.st_size, st.st_ino), str(pj)
        with _summaries_guard:
            hit = _summaries.get(key)
        if hit and hit[0] == stamp:
            out.append(copy.deepcopy(hit[1]))
            continue
        try:
            summary = _summary(load(p.name))
        except Exception:
            continue
        with _summaries_guard:
            _summaries[key] = (stamp, summary)
        out.append(copy.deepcopy(summary))
    return out


# ---------------------------------------------------------------- shots

def all_shots(data: dict) -> List[dict]:
    """Shots across all scenes, in final playback order."""
    shots = []
    for scene in (data.get("script") or {}).get("scenes", []):
        shots.extend(scene.get("shots", []))
    return shots


def find_shot(data: dict, shot_id: str) -> dict:
    for s in all_shots(data):
        if s["id"] == shot_id:
            return s
    raise KeyError(shot_id)


def find_scene_of_shot(data: dict, shot_id: str) -> dict:
    for scene in data["script"]["scenes"]:
        if any(s["id"] == shot_id for s in scene.get("shots", [])):
            return scene
    raise KeyError(shot_id)


def shot_stem(shot: dict) -> str:
    """Ordered file name for a shot, e.g. scene-001-part-002."""
    return f"scene-{shot['scene']:03}-part-{shot['part']:03}"


def image_file(slug: str, shot: dict) -> Path:
    return project_dir(slug) / "images" / f"{shot_stem(shot)}.png"


def clip_file(slug: str, shot: dict) -> Path:
    return project_dir(slug) / "video" / f"{shot_stem(shot)}.mp4"


def rel(path: Path, slug: str, bust: bool = True) -> str:
    """Path relative to the project folder, with a cache-buster for the browser."""
    r = str(path.relative_to(project_dir(slug)))
    return f"{r}?v={int(time.time())}" if bust else r


def reconcile(data: dict, slug: str) -> List[str]:
    """Make the record match the files on disk (resume rule: files win). Returns what changed."""
    changed = []
    pdir = project_dir(slug)
    for s in all_shots(data):
        if s.get("image_status") == "done" and not (s.get("image") and (pdir / s["image"].split("?")[0]).exists()):
            s.update(image=None, image_status="pending")
            changed.append(f"shot {s['id']}: image file missing → marked pending")
        if s.get("clip_status") == "done" and not (s.get("clip") and (pdir / s["clip"].split("?")[0]).exists()):
            s.update(clip=None, clip_status="pending")
            changed.append(f"shot {s['id']}: clip file missing → marked pending")
    for sc in (data.get("script") or {}).get("scenes", []):
        if sc.get("audio") and not (pdir / sc["audio"]).exists():
            for k in ("audio", "audio_duration", "scene_duration", "spoken_text"):
                sc.pop(k, None)
            changed.append(f"scene {sc['id']}: voice file missing → needs re-recording")
    return changed
