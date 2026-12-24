"""System info, voice previews and the voice library."""
import time

from fastapi import HTTPException

from app.core import language
from app.core import config
from app.studio import art_styles, prefs
from app.studio import dialogue
from app.ai import gemini
from app.studio import genres
from app.studio import series
from app.ai import voices
from fastapi import APIRouter
from app.api.schemas import VoicePreview

router = APIRouter()


@router.post("/api/voices/refresh")
def refresh_voices():
    try:
        d = voices.refresh(force=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Couldn't load the voice library: {str(e)[:200]}")
    return {"voices": len(d["voices"])}


@router.get("/api/system")
def system():
    return {
        "gemini_key": bool(config.GEMINI_API_KEY),
        "models": {"text": config.GEMINI_TEXT_MODEL, "tts": config.GEMINI_TTS_MODEL,
                   "image": config.GEMINI_IMAGE_MODEL, "video": config.VEO_MODEL},
        "voices": voices.public(),
        "default_voice": config.DEFAULT_VOICE,
        "can_burn_subtitles": config.CAN_BURN_SUBTITLES,
        "veo_max_seconds": config.VEO_MAX_SECONDS,
        "veo_price_per_second": config.VEO_PRICE_PER_SECOND,
        "stills_mode": config.STILLS_MODE,
        "economy_batches": config.ECONOMY_BATCHES,
        "prefs": {k: prefs.value(k) for k in ("IMAGE_MODE_DEFAULT", "DEFAULT_UPLOAD_PRIVACY", "LONG_VIDEO_MODE", "VIDEO_ORIENTATION", "VIDEO_LOOK",
                                              "USE_ATTENTION_MODEL")},
        "still_seconds": config.STILL_SECONDS,
        "genres": genres.public(),
        "language_styles": language.public_styles(),     # EN: Hindi and English script styles
        "art_styles": art_styles.public(),
        "dialogue": dialogue.public(),
        "max_video_min": config.MAX_VIDEO_MIN, "video_target_min": config.VIDEO_TARGET_MIN, "max_total_min": series.MAX_TOTAL_MIN,
        "freesound": bool(config.FREESOUND_API_KEY),
    }


@router.post("/api/voice-preview")
def voice_preview(body: VoicePreview):
    if not voices.is_valid(body.voice):
        raise HTTPException(400, "Unknown voice")
    out = config.PROJECTS_DIR / "_voice_previews" / f"{body.voice}.wav"
    try:
        gemini.tts(body.text, body.voice, out)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"TTS failed: {e}")
    return {"url": f"/files/_voice_previews/{out.name}?v={int(time.time())}"}


# ---------------------------------------------------------------- is the running server up to date?

def _code_stamp() -> float:
    """Newest change to the server's Python code."""
    return max((p.stat().st_mtime for p in (config.ROOT / "app").rglob("*.py")), default=0.0)


LOADED_STAMP = _code_stamp()   # when this server process loaded its code


@router.get("/api/version")
def version():
    """The page asks this so it can say "restart to finish updating" instead of failing with "Not Found"."""
    return {"restart_needed": _code_stamp() > LOADED_STAMP + 1}
