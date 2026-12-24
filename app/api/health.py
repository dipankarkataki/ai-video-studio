"""Health check: is everything the studio needs available on this computer?"""
import shutil
import sys

from fastapi import APIRouter

from app.bhim import sandbox
from app.core import config
from app.studio import backup

router = APIRouter()

MIN_FREE_GB = 5  # below this, long jobs may fail part-way


def checks() -> list:
    free_gb = shutil.disk_usage(config.PROJECTS_DIR).free / 1e9
    env = config.ROOT / ".env"
    env_private = env.exists() and (env.stat().st_mode & 0o077) == 0
    backend = sandbox.sandbox_backend()
    return [
        {"name": "Gemini API key", "ok": bool(config.GEMINI_API_KEY),
         "fix": "Put GEMINI_API_KEY in .env (see .env.example) and restart."},
        {"name": ".env readable only by you", "ok": env_private, "fix": "Run: chmod 600 .env (run.sh does this)."},
        {"name": "FFmpeg", "ok": bool(shutil.which(config.FFMPEG)), "fix": "brew install ffmpeg"},
        {"name": "Burned-in Hindi subtitles (FFmpeg with libass)", "ok": config.CAN_BURN_SUBTITLES, "optional": True,
         "fix": "Subtitles are still exported as .srt. For burned-in subtitles run: brew install ffmpeg-full (it is installed beside your ffmpeg, never replaces it, and the studio finds it by itself)."},
        {"name": "Hindi text shaping (Pillow + raqm)", "ok": config.pillow_can_shape_devanagari(),
         "fix": "brew install fribidi harfbuzz, then reinstall Pillow."},
        {"name": f"Free disk space ≥ {MIN_FREE_GB} GB", "ok": free_gb >= MIN_FREE_GB, "value": f"{free_gb:.0f} GB free",
         "fix": "Empty the trash or delete old videos."},
        {"name": "BHIM code sandbox", "ok": backend != "unavailable", "optional": True,
         "value": backend,
         "fix": "BHIM can't run code on this system (no OS sandbox). Everything else works."},
        {"name": "Python 3.10+", "ok": sys.version_info >= (3, 10), "value": sys.version.split()[0]},
    ]


@router.get("/api/health")
def health():
    c = checks()
    return {"ok": all(x["ok"] for x in c if not x.get("optional")), "checks": c,
            "backups": backup.items()[:5], "backup_dir": str(config.BACKUP_DIR)}


@router.post("/api/backups")
def backup_now():
    return backup.make()
