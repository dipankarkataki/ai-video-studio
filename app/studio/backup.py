"""Daily backups of everything that can't be regenerated cheaply - as small zip files.

Included: every project's record (project.json), scripts, research and YouTube kit; channel profiles; the spend
ledger; BHIM chats; everything the studio has learned (train-data/, playbook, BHIM's lessons, growth data, amended
guidelines) and the settings. Not included: images, audio and video (large, and remade from the scripts) and .env (secrets).
Set BACKUP_DIR in .env to a folder on another drive or a synced cloud folder so a disk failure can't take both.
"""
import threading
import time
import zipfile
from pathlib import Path
from typing import List

from app.core import config, logs
from app.studio import storage

SKIP_EXT = {".mp4", ".mov", ".wav", ".mp3", ".m4a", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ttf", ".zip", ".tmp"}
MAX_FILE = 5_000_000  # no single file above 5 MB (text files are far smaller)


def _dir() -> Path:
    d = Path(config.BACKUP_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sources() -> List[tuple]:
    ws = config.ROOT / "workspace"
    return [(storage.PROJECTS_DIR, "projects"), (ws / "channels", "workspace/channels"),
            (ws / "costs", "workspace/costs"), (ws / "bhim" / "sessions", "workspace/bhim/sessions"),
            (config.ROOT / "train-data", "train-data"), (ws / "playbook", "workspace/playbook"), (ws / "growth", "workspace/growth"),
            (ws / "evals", "workspace/evals"), (ws / "guidelines", "workspace/guidelines"),
            (ws / "storybooks", "workspace/storybooks"), (ws / "reservoir" / "items", "workspace/reservoir/items"),
            (ws / "reservoir" / "text", "workspace/reservoir/text")]


def make() -> dict:
    name = time.strftime("backup-%Y-%m-%d-%H%M%S.zip")
    out = _dir() / name
    n = 0
    with zipfile.ZipFile(out.with_suffix(".part"), "w", zipfile.ZIP_DEFLATED) as z:
        for root, arc in _sources():
            if not root.exists():
                continue
            for f in root.rglob("*"):
                if not f.is_file() or f.is_symlink() or f.suffix.lower() in SKIP_EXT or f.name.startswith(".studio"):
                    continue
                if ".trash" in f.parts or f.stat().st_size > MAX_FILE:
                    continue
                z.write(f, f"{arc}/{f.relative_to(root)}")
                n += 1
        ws = config.ROOT / "workspace"
        for rel in ("bhim/skillbook.json", "settings.json", "calibration.json"):     # no keys live in these
            if (ws / rel).is_file():
                z.write(ws / rel, f"workspace/{rel}")
                n += 1
    out.with_suffix(".part").replace(out)
    for old in sorted(_dir().glob("backup-*.zip"))[:-config.BACKUP_KEEP]:
        old.unlink()
    logs.get("backup").info("Backup %s: %d files, %.1f MB", name, n, out.stat().st_size / 1e6)
    return {"name": name, "files": n, "size_mb": round(out.stat().st_size / 1e6, 2)}


def items() -> List[dict]:
    return [{"name": p.name, "size_mb": round(p.stat().st_size / 1e6, 2), "at": p.stat().st_mtime}
            for p in sorted(_dir().glob("backup-*.zip"), reverse=True)]


def due() -> bool:
    last = items()
    return not last or time.time() - last[0]["at"] > 20 * 3600


def start_daily() -> None:
    """Back up now if the last one is older than ~a day, then check every hour."""
    def loop():
        while True:
            try:
                if config.BACKUP_KEEP > 0 and due():
                    make()
            except Exception as e:  # noqa: BLE001 - a failed backup must never stop the studio
                logs.record("backup", e)
            time.sleep(3600)
    threading.Thread(target=loop, name="daily-backup", daemon=True).start()
