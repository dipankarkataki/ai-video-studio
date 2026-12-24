"""All settings come from .env so model names / prices can change without code edits."""
import re
import functools
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]  # the project folder
load_dotenv(ROOT / ".env")


def _env(name: str, default: str) -> str:
    return os.getenv(name, default).strip()


GEMINI_API_KEY = _env("GEMINI_API_KEY", "")
# optional, free (freesound.org → your profile → API credentials): unlocks Freesound's large CC0 sound-effect
# library. It is only ever sent to freesound.org.
# Length rules: a video aims at ≤ 15 minutes (attention); nothing is ever longer than 20. Longer stories are split
# at natural breaks into parts of ≤ 15 minutes (published as separate episodes, or joined into one long video).
VIDEO_TARGET_MIN = float(_env("VIDEO_TARGET_MIN", "15"))
# Economy picture batches. The billing protections (F1) are accepted; switching this on again needs the owner's
# authorization. A batch that is already outstanding is still collected.
ECONOMY_BATCHES = False
ECONOMY_OFF = ("Economy is switched off. The billing protections (F1) are in place and accepted; switching Economy on "
               "again waits for your authorization. Autopilot does not use it and the Doctor does not suggest it.")
MAX_VIDEO_MIN = float(_env("MAX_VIDEO_MIN", "20"))
FREESOUND_API_KEY = _env("FREESOUND_API_KEY", "")
os.environ.pop("FREESOUND_API_KEY", None)

# ---- key safety: the key lives only in this variable and only ever goes to Google over HTTPS ----
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/"
ALLOWED_KEY_HOSTS = ("generativelanguage.googleapis.com",)
# remove secrets from the environment so child programs (ffmpeg, pip, sandboxed code) never inherit them
for _k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY"):
    os.environ.pop(_k, None)
# ignore settings that could send requests (with the key) elsewhere or record them to disk
for _k in ("GOOGLE_GEMINI_BASE_URL", "GOOGLE_VERTEX_BASE_URL", "GOOGLE_GENAI_CLIENT_MODE",
           "GOOGLE_GENAI_REPLAYS_DIRECTORY", "GOOGLE_GENAI_REPLAY_ID", "GOOGLE_GENAI_USE_VERTEXAI",
           "GOOGLE_GENAI_USE_ENTERPRISE", "GOOGLE_GENAI_HTTP_CLIENT", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION"):
    os.environ.pop(_k, None)

# text model for research, script, shot planning, prompt revisions and YouTube metadata.
# Run .venv/bin/python -m app.ai.check_models to see which text models your key has.
GEMINI_TEXT_MODEL = _env("GEMINI_TEXT_MODEL", "gemini-4-carbon")
# optional cheaper model for light tasks (sound design, prompt fixes, script review). Empty = GEMINI_TEXT_MODEL.
GEMINI_FAST_MODEL = _env("GEMINI_FAST_MODEL", "") or GEMINI_TEXT_MODEL
GEMINI_TTS_MODEL = _env("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts")
GEMINI_IMAGE_MODEL = _env("GEMINI_IMAGE_MODEL", "gemini-nano-banana-2.1")
# Settings marked "after a restart" are read here, at start: the choice saved on the Settings page beats .env.
SETTINGS_FILE = Path(os.environ.get("STUDIO_SETTINGS_FILE") or ROOT / "workspace" / "settings.json")
BEFORE_SAVED: dict = {}          # their .env / built-in values, shown on the Settings page as the default


_SAVED_AT_START: Optional[dict] = None     # settings.json as it was at start (read once, however many settings ask)


def _saved_at_start() -> dict:
    global _SAVED_AT_START
    if _SAVED_AT_START is None:
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        _SAVED_AT_START = data if isinstance(data, dict) else {}
    return _SAVED_AT_START


def _after_restart(key: str, from_env):
    BEFORE_SAVED[key] = from_env
    saved = _saved_at_start().get(key)
    return from_env if saved is None else saved


# "stills" (free): each approved image gets a smooth zoom/pan - no AI video, no cost.
# "ai": each image is animated by VEO_MODEL (Veo or Gemini Omni) - paid per second.
VIDEO_MODE = _after_restart("VIDEO_MODE", _env("VIDEO_MODE", "stills").lower())
STILLS_MODE = VIDEO_MODE != "ai"
VEO_MODEL = _env("VEO_MODEL", "veo-3.1-generate-preview")

DEFAULT_VOICE = _after_restart("DEFAULT_VOICE", _env("DEFAULT_VOICE", "Kore"))

# Veo clip lengths it accepts (seconds). The longest is used as the max shot length.
VEO_DURATIONS = sorted(int(x) for x in _env("VEO_DURATIONS", "4,6,8").split(","))
VEO_MAX_SECONDS = VEO_DURATIONS[-1]
# stills mode: how long one picture stays on screen (zoom/pan keeps it alive). Fewer pictures = lower image cost.
STILL_SECONDS = float(_env("STILL_SECONDS", "14"))
STILL_RANGE = (6.0, 20.0)        # allowed per-video choices; no picture is held longer than the maximum
VEO_RESOLUTION = _env("VEO_RESOLUTION", "720p")
VEO_CONCURRENCY = int(_env("VEO_CONCURRENCY", "2"))
VEO_USE_LAST_FRAME = _env("VEO_USE_LAST_FRAME", "false").lower() == "true"
VEO_PRICE_PER_SECOND = float(_env("VEO_PRICE_PER_SECOND", "0.07"))
IMAGE_CONCURRENCY = int(_env("IMAGE_CONCURRENCY", "3"))
GEMINI_MAX_PARALLEL = int(_after_restart("GEMINI_MAX_PARALLEL", int(_env("GEMINI_MAX_PARALLEL", "8"))))  # Gemini calls at once across the whole app

# ---- spend tracking (estimates; your Google bill is the truth). US$ per 1M tokens: (input, output) ----
PRICES = {
    "text": (float(_env("PRICE_TEXT_INPUT", "4.00")), float(_env("PRICE_TEXT_OUTPUT", "20.00"))),
    "image": (float(_env("PRICE_IMAGE_INPUT", "1.50")), float(_env("PRICE_IMAGE_OUTPUT", "30.00"))),
    "voice": (float(_env("PRICE_TTS_INPUT", "0.50")), float(_env("PRICE_TTS_OUTPUT", "9.00"))),
    "video": (0.0, 0.0),  # charged per second: VEO_PRICE_PER_SECOND
    # GEMINI_FAST_MODEL (light tasks) - a flash-class model; set your real price here
    "text_fast": (float(_env("PRICE_FAST_INPUT", "0.75")), float(_env("PRICE_FAST_OUTPUT", "3.75"))),
}
# daily backups of scripts, research, project records, channels, spend and chats (no media, no .env)
BACKUP_DIR = _env("BACKUP_DIR", "") or str(ROOT / "backups")
BACKUP_KEEP = int(_env("BACKUP_KEEP", "14"))  # 0 = no automatic backups

# after each script draft, one light AI call checks it (facts, safety, hook, pronunciation) - suggestions only
AUTO_SCRIPT_REVIEW = _env("AUTO_SCRIPT_REVIEW", "true").lower() == "true"
# soft monthly budget in US$ (0 = none). Going over shows a warning; it never stops your work.
MONTHLY_BUDGET_USD = float(_env("MONTHLY_BUDGET_USD", "0") or 0)

WIDTH, HEIGHT, FPS = 1920, 1080, 30
SCENE_TAIL_PAD = 0.5  # seconds of breathing room after each scene's narration

PROJECTS_DIR = Path(_env("PROJECTS_DIR", "") or ROOT / "projects")  # override for a second, separate studio
FONTS_DIR = ROOT / "fonts"
MUSIC_DIR = ROOT / "assets" / "music"
SUBTITLE_FONT_NAME = "Mukta SemiBold"
TITLE_FONT_FILE = FONTS_DIR / "Mukta-Bold.ttf"

PROJECTS_DIR.mkdir(exist_ok=True)

def _works(binary: str) -> bool:
    try:
        return subprocess.run([binary, "-version"], capture_output=True, timeout=20).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return False


@functools.lru_cache(maxsize=8)
def _filters(binary: str) -> frozenset:
    """The filters this FFmpeg has (asked once per binary: choosing the binary and the subtitle check share it)."""
    try:
        out = subprocess.run([binary, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20).stdout
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return frozenset()
    return frozenset(line.split()[1] for line in out.splitlines() if len(line.split()) > 1)


def _has_filter(binary: str, name: str) -> bool:
    return name in _filters(binary)


def _pick_ffmpeg() -> str:
    """The FFmpeg to use: FFMPEG_BIN if set, else the first one that can burn subtitles (libass) - the normal one on
    the path, or Homebrew's ffmpeg-full (which is installed beside it and never replaces it) - else the normal one."""
    chosen = _env("FFMPEG_BIN", "")
    if chosen:
        return chosen
    normal = shutil.which("ffmpeg") or "ffmpeg"
    cands = [c for c in (normal, "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg", "/usr/local/opt/ffmpeg-full/bin/ffmpeg")
             if (c == normal or Path(c).exists()) and _works(c)]
    for cand in cands:
        if _has_filter(cand, "subtitles"):
            return cand
    return cands[0] if cands else normal


FFMPEG = _pick_ffmpeg()
# FFmpeg renders of one video run side by side (shot clips, independent scenes). Each mostly keeps one core busy.
RENDER_WORKERS = max(1, int(_env("RENDER_WORKERS", str(min(4, os.cpu_count() or 2)))))
_ff_dir = Path(FFMPEG).parent if "/" in FFMPEG else None
FFPROBE = (str(_ff_dir / "ffprobe") if _ff_dir and (_ff_dir / "ffprobe").exists() else None) or shutil.which("ffprobe") or "ffprobe"


def _ffmpeg_has_filter(name: str) -> bool:
    return _has_filter(FFMPEG, name)


# libass (the "subtitles" filter) shapes Devanagari correctly; without it we only export .srt
CAN_BURN_SUBTITLES = _ffmpeg_has_filter("subtitles")
BURN_SUBTITLES = _env("BURN_SUBTITLES", "true").lower() == "true" and CAN_BURN_SUBTITLES


def pillow_can_shape_devanagari() -> bool:
    try:
        from PIL import features
        return bool(features.check("raqm"))
    except Exception:
        return False


def can_draw_text(text: str) -> bool:
    """Pillow can letter this text here: Devanagari needs raqm's shaping; English (Latin) text draws without it (EN)."""
    return pillow_can_shape_devanagari() or not re.search(r"[\u0900-\u097F]", text or "")


def text_layout():
    """The layout engine to letter with: raqm where it is installed (as before), else Pillow's basic one (Latin only)."""
    from PIL import ImageFont
    return ImageFont.Layout.RAQM if pillow_can_shape_devanagari() else ImageFont.Layout.BASIC


GEMINI_VOICES = [
    "Kore", "Puck", "Charon", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr",
    "Callirrhoe", "Autonoe", "Enceladus", "Iapetus", "Umbriel", "Algieba",
    "Despina", "Erinome", "Algenib", "Rasalgethi", "Laomedeia", "Achernar",
    "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
    "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
]
