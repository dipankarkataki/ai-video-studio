"""BHIM workspace: sessions (conversations), tasks, files and uploads - all saved as JSON on disk.

workspace/bhim/sessions/<id>/session.json   messages, tasks, file list, live status
workspace/bhim/sessions/<id>/files/         everything the agents produce or the user uploads
"""
import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional

from app.core.config import ROOT

WORKSPACE = ROOT / "workspace" / "bhim"
SESSIONS = WORKSPACE / "sessions"
SESSIONS.mkdir(parents=True, exist_ok=True)

# task states (spec §5)
PENDING, ASSIGNED, IN_PROGRESS, WAITING, AWAITING_USER, COMPLETED, FAILED, CANCELLED = (
    "Pending", "Assigned", "In Progress", "Waiting for Dependency", "Awaiting User Approval",
    "Completed", "Failed", "Cancelled")
FINAL_STATES = {COMPLETED, FAILED, CANCELLED, AWAITING_USER}

_locks: Dict[str, threading.RLock] = {}
_guard = threading.Lock()


def _lock(sid: str) -> threading.RLock:
    with _guard:
        return _locks.setdefault(sid, threading.RLock())


def sdir(sid: str) -> Path:
    if not re.fullmatch(r"[a-z0-9]{6,32}", sid or ""):
        raise FileNotFoundError(sid)
    return SESSIONS / sid


def fdir(sid: str) -> Path:
    d = sdir(sid) / "files"
    d.mkdir(parents=True, exist_ok=True)
    return d


def new_session(title: str = "") -> dict:
    sid = uuid.uuid4().hex[:12]
    d = {"id": sid, "title": title or "New chat", "created": time.time(), "updated": time.time(),
         "messages": [], "tasks": [], "files": [], "notes": [], "cancel": False,
         "turn": {"state": "idle"}}
    sdir(sid).mkdir(parents=True)
    fdir(sid)
    save(sid, d)
    return d


def load(sid: str) -> dict:
    p = sdir(sid) / "session.json"
    if not p.exists():
        raise FileNotFoundError(sid)
    return json.loads(p.read_text(encoding="utf-8"))


def save(sid: str, d: dict) -> None:
    d["updated"] = time.time()
    p = sdir(sid) / "session.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    from app.studio import tracking
    tracking.chat_changed(sid, d)             # a copy for search and restore; the file stays the working copy


def update(sid: str, fn: Callable[[dict], None]) -> dict:
    with _lock(sid):
        d = load(sid)
        fn(d)
        save(sid, d)
        return d


def list_sessions() -> List[dict]:
    out = []
    for p in SESSIONS.glob("*/session.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        out.append({"id": d["id"], "title": d["title"], "updated": d["updated"],
                    "state": d.get("turn", {}).get("state"), "files": len(d.get("files", [])),
                    "messages": len(d.get("messages", []))})
    return sorted(out, key=lambda x: -x["updated"])


# ---------------------------------------------------------------- tasks

def add_task(sid: str, task: dict) -> dict:
    task.setdefault("id", "t" + uuid.uuid4().hex[:6])
    task.setdefault("status", PENDING)
    task.setdefault("depends_on", [])
    task.setdefault("subtasks", [])
    task.setdefault("log", [])
    task.setdefault("created", time.time())
    update(sid, lambda d: d["tasks"].append(task))
    return task


def get_task(d: dict, tid: str) -> Optional[dict]:
    return next((t for t in d["tasks"] if t["id"] == tid), None)


_RUN_STATE = {PENDING: "queued", ASSIGNED: "queued", IN_PROGRESS: "running", WAITING: "queued", AWAITING_USER: "done",
              COMPLETED: "done", FAILED: "error", CANCELLED: "stopped"}


def _track_task(sid: str, t: dict) -> None:
    """A chat task is an agent run; a failed one is recorded with the instructions it was given and why it failed."""
    from app.studio import tracking
    status = t.get("status")
    res = t.get("result") or {}
    err = ""
    if status == FAILED:
        v = (res.get("validation") or {}).get("problems") or []
        err = res.get("errors") or "; ".join(map(str, v)) or res.get("summary") or "The agent could not finish this task"
    fp = None
    if status == FAILED:
        fp = tracking.failure("chat-task", err, agent=str(t.get("agent") or "agent"), step=str(t.get("agent_name") or ""), session=sid,
                              prompt=f"{t.get('objective', '')}\n\n{t.get('instructions', '')}\n\nExpected: {t.get('expected_output', '')}")
    tracking.run(f"{sid}:{t['id']}", _RUN_STATE.get(status, "running"), source="chat-task", kind=str(t.get("agent") or "agent"),
                 name=str(t.get("objective") or "")[:160], session=sid, message=str(res.get("summary") or "")[:300], error=err,
                 usd=res.get("usd"), fp=fp)


def set_task(sid: str, tid: str, **kw) -> None:
    snap: dict = {}

    def fn(d):
        t = get_task(d, tid)
        if t is None:
            return
        t.update(kw)
        snap.update(t)
        if kw.get("status") == IN_PROGRESS and not t.get("started"):
            t["started"] = time.time()
        if kw.get("status") in FINAL_STATES:
            t["finished"] = time.time()
    update(sid, fn)
    if snap and "status" in kw:
        _track_task(sid, snap)


def task_log(sid: str, tid: str, text: str) -> None:
    def fn(d):
        t = get_task(d, tid)
        if t is not None:
            t["log"].append({"at": time.time(), "text": text[:400]})
            t["log"] = t["log"][-60:]
    update(sid, fn)


# ---------------------------------------------------------------- files

KIND = {"image": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff"},
        "audio": {".mp3", ".wav", ".aac", ".m4a", ".ogg", ".flac"},
        "video": {".mp4", ".webm", ".mov", ".mkv"},
        "document": {".pdf", ".docx", ".epub", ".md", ".txt", ".html", ".rtf", ".pptx", ".odt"},
        "data": {".xlsx", ".csv", ".json", ".xml"},
        "vector": {".svg"}}


def kind_of(name: str) -> str:
    ext = Path(name).suffix.lower()
    return next((k for k, v in KIND.items() if ext in v), "other")


def safe_name(name: str, default: str = "file") -> str:
    name = Path(name or default).name
    stem = re.sub(r"[^\w\u0900-\u097F\-. ]+", "", Path(name).stem, flags=re.UNICODE).strip().replace(" ", "-")[:60] or default
    return stem + Path(name).suffix.lower()[:8]


def unique_path(sid: str, name: str) -> Path:
    base = fdir(sid) / safe_name(name)
    p, n = base, 2
    while p.exists():
        p = base.with_name(f"{base.stem}-{n}{base.suffix}")
        n += 1
    return p


def register_file(sid: str, path: Path, by: str, desc: str = "") -> dict:
    rel = path.relative_to(fdir(sid)).as_posix()
    item = {"path": rel, "name": path.name, "kind": kind_of(path.name), "size": path.stat().st_size,
            "by": by, "desc": desc[:200], "at": time.time()}

    def fn(d):
        d["files"] = [f for f in d["files"] if f["path"] != rel] + [item]
    update(sid, fn)
    return item
