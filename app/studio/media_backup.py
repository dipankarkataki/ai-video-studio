"""Copy your videos, pictures, audio and books to another drive. The daily zip keeps text and records only.

Only new and changed files are copied, and nothing is ever deleted or overwritten in place in the backup folder (a file
is written beside its target and then put there). Left out: the projects' temporary `work` folders, the word index
(both can be made again), and `.env` with your keys. Free; runs on this computer.
"""
import json
import shutil
import time
from pathlib import Path
from typing import Iterator, List, Tuple

from app.core import config, logs
from app.studio import storage

log = logs.get("media_backup")
NOTE = "studio-media-backup.json"
_SKIP_DIRS = {"work", "__pycache__", "inbox"}
_SKIP_NAMES = {".env", ".DS_Store"}
_SKIP_EXT = {".part", ".tmp", ".lock", ".db", ".db-wal", ".db-shm"}
_WORKSPACE = ("reservoir", "storybooks", "bhim", "channels", "branding", "references", "picture-memory", "voice-memory",
              "studio-music", "costs", "playbook", "growth", "guidelines", "evals", "tracking", "youtube", "disclaimers")


def _sources() -> List[tuple]:
    """[(folder here, name in the backup)]. YouTube sign-ins live under workspace/youtube and are left out below."""
    ws = config.ROOT / "workspace"
    return [(storage.PROJECTS_DIR, "projects"), (config.ROOT / "backups", "backups"),
            (config.ROOT / "train-data", "train-data"), (config.ROOT / "assets", "assets"),
            *[(ws / n, f"workspace/{n}") for n in _WORKSPACE]]


def files() -> Iterator[Tuple[Path, str]]:
    for folder, name in _sources():
        if not folder.is_dir():
            continue
        for f in folder.rglob("*"):
            rel = f.relative_to(folder)
            if (not f.is_file() or f.is_symlink() or set(rel.parts[:-1]) & _SKIP_DIRS or f.name in _SKIP_NAMES
                    or f.suffix.lower() in _SKIP_EXT or "token" in f.name.lower()):
                continue                              # a sign-in token is a key: it is not copied to a loose drive
            yield f, f"{name}/{rel.as_posix()}"


def volumes() -> List[str]:
    """Drives that are plugged in (not the Mac's own disk)."""
    root = Path("/Volumes")
    own = {"Macintosh HD", "Recovery"}
    return sorted(str(p) for p in root.iterdir() if p.name not in own and p.is_dir() and not p.is_symlink()) \
        if root.is_dir() else []


def target(folder: str) -> Path:
    """The folder to back up into, or ValueError saying why it won't do."""
    dest = Path(str(folder or "").strip()).expanduser()
    if not str(folder or "").strip() or not dest.is_absolute():
        raise ValueError("Give the full path of a folder, for example one on your external drive")
    if not dest.is_dir():
        raise ValueError("That folder does not exist. Plug the drive in and create the folder first")
    here, there = config.ROOT.resolve(), dest.resolve()
    if there == here or there.is_relative_to(here) or here.is_relative_to(there):
        raise ValueError("Choose a folder outside the studio's own folder")
    return there


def plan(dest: Path) -> List[Tuple[Path, Path, int]]:
    """[(file, its place in the backup, size)] for what is new or changed."""
    out = []
    for f, rel in files():
        to, s = dest / rel, f.stat()
        try:
            t = to.stat()
            if t.st_size == s.st_size and abs(t.st_mtime - s.st_mtime) < 2:
                continue
        except OSError:
            pass
        out.append((f, to, s.st_size))
    return out


def run(folder: str, say=lambda m: None) -> str:
    dest = target(folder)
    say("Looking for new and changed files…")
    todo = plan(dest)
    need, free = sum(n for _, _, n in todo), shutil.disk_usage(dest).free
    if need > free:
        raise RuntimeError(f"Not enough room: {need / 1e9:.1f} GB to copy, {free / 1e9:.1f} GB free on that drive")
    done, failed = 0, 0
    for i, (f, to, size) in enumerate(todo, 1):
        if i == 1 or i % 50 == 0:
            say(f"Copying {i} of {len(todo)} ({done / 1e9:.1f} of {need / 1e9:.1f} GB)…")
        try:
            to.parent.mkdir(parents=True, exist_ok=True)
            half = to.with_name(to.name + ".part")
            shutil.copy2(f, half)
            half.replace(to)
            done += size
        except OSError as e:
            failed += 1
            log.warning("not copied: %s (%s)", f.name, type(e).__name__)
    result = {"folder": str(dest), "at": time.time(), "copied": len(todo) - failed, "bytes": done, "failed": failed}
    (dest / NOTE).write_text(json.dumps(result, indent=1), encoding="utf-8")
    _last_file().parent.mkdir(parents=True, exist_ok=True)
    _last_file().write_text(json.dumps(result), encoding="utf-8")
    text = f"{result['copied']} file(s), {done / 1e9:.1f} GB copied"
    if failed:
        raise RuntimeError(f"{text}; {failed} could not be copied - run it again")
    return text


def _last_file() -> Path:
    return config.ROOT / "workspace" / "media-backup.json"


def last() -> dict:
    try:
        return json.loads(_last_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
