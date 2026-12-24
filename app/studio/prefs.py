"""Every studio setting in one place: defined here, edited on the Settings page, stored in the database.

Each setting has a group (one accordion on the Settings page), a label and help text, a type and limits, and says
when a change takes effect:
  live       - right away (no restart)
  new videos - videos created from now on; a video keeps the values it was created with (its settings snapshot),
               so changing a setting never changes a video that is already being made
  restart    - after ./run.sh is restarted
Where a value comes from: saved on the Settings page (database table app_settings, mirrored to
workspace/settings.json so it survives without the database) > .env > the built-in default.
API keys are NOT settings: they stay in .env and are only shown as connected / missing.
"""
import json
import sys
import threading
from typing import Any, Dict, List, Optional

from app.core import config, logs

FILE = config.SETTINGS_FILE
_lock = threading.Lock()
log = logs.get("settings")

GROUPS = [
    ("video", "🎬 Video defaults", "How new videos are made. Each video keeps the values it was created with."),
    ("cost", "💰 Cost & budget", "Spending, speed and how much the AI checks its own work."),
    ("models", "🤖 AI models & prices", "Which Gemini models do the work, and the prices used for the spend estimates."),
    ("engine", "🎞 Video engine", "Still pictures with camera moves, or AI video clips."),
    ("growth", "📈 Growth automation", "What the studio does by itself in the background."),
    ("storage", "🗄 Storage & backups", "Backups of scripts, records and spend (never media or keys)."),
]

SPEC: List[Dict[str, Any]] = [
    # ---------------- video defaults
    {"key": "VIDEO_ORIENTATION", "group": "video", "label": "Video orientation", "type": "select",
     "options": [["vertical", "Vertical 9:16 (Shorts, Reels)"], ["horizontal", "Horizontal 16:9 (normal YouTube)"]],
     "default": "vertical", "apply": "new videos",
     "help": "The shape of new videos. A channel profile can set its own, and New video can change it for one video. "
             "Videos already made keep their shape. YouTube treats a vertical video as a Short only up to 3 minutes."},
    {"key": "VIDEO_LOOK", "group": "video", "label": "How videos are shot", "type": "select",
     "options": [["cinematic", "Like a film (staged shots, film finish)"], ["classic", "As before"]], "default": "cinematic",
     "help": "Like a film: nobody poses into the camera, conversations are covered shot by shot, and one gentle grade and "
             "grain finish the whole video.", "apply": "new videos"},
    {"key": "TALKING_SHOTS", "group": "video", "label": "Talking shots (characters say their lines on camera)",
     "type": "bool", "default": False,
     "help": "Adds a button under shots where a character speaks. Each talking clip is paid AI video, bought only when "
             "you confirm its price - also in still-picture mode. The character keeps their studio voice.",
     "apply": "now"},
    {"key": "TITLE_STYLE", "group": "video", "label": "How titles should sound", "type": "text",
     "default": "No openings with a time or 'that night', and no question titles. Use a striking statement about a "
                "person, object or place from the story.",
     "help": "Told to the AI whenever it writes a title, and it outranks learned title lessons. Empty = no preference.",
     "apply": "new videos"},
    {"key": "VIDEO_TARGET_MIN", "group": "video", "label": "Target video length (minutes)", "type": "number", "min": 1, "max": 20, "step": 0.5,
     "help": "Videos aim at this length or less; longer stories are split into parts of this length.", "apply": "new videos"},
    {"key": "MAX_VIDEO_MIN", "group": "video", "label": "Never longer than (minutes)", "type": "number", "min": 5, "max": 30, "step": 1,
     "help": "Hard limit for any single video or part.", "apply": "new videos"},
    {"key": "LONG_VIDEO_MODE", "group": "video", "label": "Longer stories are published as", "type": "select",
     "options": [["episodes", "Separate episodes (each its own video)"], ["one", "One long video (parts joined)"]],
     "default": "episodes", "help": "The default on New video when a story is longer than the target.", "apply": "new videos"},
    {"key": "STILL_SECONDS", "group": "video", "label": "Seconds each picture stays on screen", "type": "number", "min": 6, "max": 20, "step": 1,
     "help": "Used when the attention model has nothing better (it learns this per genre from your retention).", "apply": "new videos"},
    {"key": "PLAY_INTRO", "group": "video", "label": "Play the intro clip on new videos", "type": "bool", "default": True,
     "help": "It plays after the story, so nobody has to sit through it to get there.", "apply": "new videos"},
    {"key": "STUDIO_MUSIC", "group": "video", "label": "Soft studio music when you have no music file", "type": "bool",
     "default": True, "help": "Your own files in assets/music are used first.", "apply": "new videos"},
    {"key": "NARRATION_SPEED", "group": "video", "label": "Narration speed", "type": "number", "min": 0.9, "max": 1.2,
     "step": 0.01, "default": 1.0, "help": "1.05 is a little faster. Applied to the recording: nothing is voiced again.",
     "apply": "new videos", "snapshot": True},
    {"key": "COLD_OPEN", "group": "video", "label": "Intro at the end (the story starts right after the disclaimer)",
     "type": "bool", "default": True, "help": "Off = the intro plays before the story.", "apply": "new videos", "snapshot": True},
    {"key": "OPENING_PICTURE_SECONDS", "group": "video", "label": "Seconds per picture in the first 30 seconds", "type": "number",
     "min": 3, "max": 14, "step": 0.5, "default": 4.5,
     "help": "A new picture every few seconds while viewers decide whether to stay (about 4-5 extra pictures per video). "
             "The rest of the video uses the normal picture time.", "apply": "new videos", "snapshot": True},
    {"key": "TRANSITIONS", "group": "video", "label": "Scene transitions by story moment", "type": "bool", "default": True,
     "help": "Scenes melt into each other; a jump in time fades through black and a flashback through white. "
             "Off = every scene fades through black.", "apply": "new videos", "snapshot": True},
    {"key": "ATMOSPHERE", "group": "video", "label": "Atmosphere layers (vignette, film grain)", "type": "bool", "default": True,
     "help": "Dark corners on horror and mystery scenes, fine film grain on history and flashback scenes. Free.",
     "apply": "new videos", "snapshot": True},
    {"key": "MUSIC_SWELL_DB", "group": "video", "label": "Music rises in the pauses of intense scenes (dB)", "type": "number",
     "min": 0, "max": 10, "step": 1, "default": 6,
     "help": "In a tense, frightening or climactic scene, the background music rises this much in every pause of at least "
             "0.8 s between lines, and is back under the voice before the next word. Calm scenes are unchanged. 0 = off. "
             "Free. Videos made before this setting keep their old mix.", "apply": "new videos", "snapshot": True},
    {"key": "USE_ATTENTION_MODEL", "group": "video", "label": "Use the learned attention timing", "type": "bool", "default": True,
     "help": "Scene length, picture time and framing cuts from the attention model (Grow → Attention timing).", "apply": "new videos"},
    {"key": "DEFAULT_VOICE", "group": "video", "label": "Fallback narrator voice", "type": "text",
     "help": "Used only when a genre or channel has no voice of its own.", "apply": "restart"},
    {"key": "BURN_SUBTITLES", "group": "video", "label": "Burn subtitles into the video", "type": "bool",
     "help": "Needs FFmpeg with libass; otherwise only the .srt file is made. Each video can still change it.", "apply": "new videos"},
    {"key": "DISCLAIMER_DEFAULT", "group": "video", "label": "Add a disclaimer clip after the intro", "type": "bool", "default": True,
     "help": "Chosen by the story type (scripture / inspired by true events / fiction / factual) and what the video contains. Each video can turn it off.",
     "apply": "new videos"},
    {"key": "DISCLAIMER_VOICE", "group": "video", "label": "Narrator reads the disclaimer", "type": "bool", "default": True,
     "help": "The voice is made once per wording and reused for every video.", "apply": "live"},
    {"key": "DEFAULT_UPLOAD_PRIVACY", "group": "video", "label": "Default YouTube privacy", "type": "select",
     "options": [["private", "Private"], ["unlisted", "Unlisted"], ["public", "Public"]], "default": "private",
     "help": "Pre-selected when you upload (you always confirm).", "apply": "live"},
    # ---------------- cost & budget
    {"key": "MONTHLY_BUDGET_USD", "group": "cost", "label": "Monthly budget (US$)", "type": "number", "min": 0, "max": 100000, "step": 1,
     "help": "A reminder when you pass it. Work is stopped only if 'Stop at the budget' is on. 0 = no budget.", "apply": "live"},
    {"key": "BUDGET_STOP", "group": "cost", "label": "Stop at the budget", "type": "bool", "default": False,
     "help": "Off: budgets only warn. On: every video needs a spending amount you approve on its page, and a paid call "
             "is not sent if it could pass that amount, the monthly budget, the job limit or an agent's budget. Spending "
             "is recorded either way. Limits are on the studio's estimate, not Google's bill.",
     "apply": "live"},
    {"key": "MAX_JOB_USD", "group": "cost", "label": "Most one job may spend (US$)", "type": "number", "min": 0, "max": 100000,
     "step": 1, "default": 25.0,
     "help": "One video step, one BHIM request or one background task. Used only when 'Stop at the budget' is on. 0 = no "
             "job limit.", "apply": "live"},
    {"key": "RESEARCH_MAX_SOURCES", "group": "cost", "label": "Stop researching after this many sources", "type": "number",
     "min": 5, "max": 100, "step": 1, "default": 15,
     "help": "Per request in a BHIM chat. Counts different sources that actually back a fact, not pages merely visited. "
             "Research also stops at 15 facts confirmed by two sources, or after 5 searches. The agents then write from "
             "what they found.", "apply": "live"},
    {"key": "AUTO_RESUME", "group": "cost", "label": "Resume interrupted work by itself", "type": "bool", "default": True,
     "help": "After the Mac sleeps, the network drops or the studio restarts, a video step or BHIM request that was cut "
             "off carries on (at most twice). Never a step you stopped, a quota pause or a spending limit. The call that "
             "was in progress is paid again, and only for a paid step you approved for that video.", "apply": "live"},
    {"key": "IMAGE_MODE_DEFAULT", "group": "cost", "label": "Default way to draw pictures", "type": "select",
     "options": [["economy", "💰 Economy - half price, ready within minutes to hours"], ["now", "⚡ Now - full price, right away"]],
     "default": "economy", "help": "Which button is highlighted when you approve the test picture. " + ("" if config.ECONOMY_BATCHES else config.ECONOMY_OFF + " Pictures are drawn now whatever is chosen here."), "apply": "live"},
    {"key": "AUTO_CALIBRATE", "group": "cost", "label": "The studio corrects the script length by itself", "type": "bool", "default": True,
     "help": "If the AI keeps writing scripts too long or too short, the next request asks for the corrected length (no extra AI call).",
     "apply": "live"},
    {"key": "AUTO_SCRIPT_REVIEW", "group": "cost", "label": "AI check + impact prediction of every script draft", "type": "bool",
     "help": "One fast-model call per draft.", "apply": "new videos", "snapshot": True},
    {"key": "INSPECT_PICTURES", "group": "cost", "label": "Picture inspector (auto-redraw bad pictures once)", "type": "bool", "default": True,
     "help": "A fraction of a cent per picture; saves paid rejection rounds.", "apply": "new videos", "snapshot": True},
    {"key": "REUSE_LIBRARY", "group": "cost", "label": "Reuse a fitting picture from your finished videos", "type": "bool", "default": True,
     "help": "Before drawing, a place or object shot (nobody in it) can take the picture of an earlier video with the same style "
             "and almost the same description, and the same setting. Anything less is drawn new. Free: no AI call. "
             "A reused picture says where it came from and can be redrawn with one click.", "apply": "new videos", "snapshot": True},
    {"key": "IMAGE_DETAIL", "group": "cost", "label": "Picture detail", "type": "select",
     "options": [["standard", "Standard (default size)"], ["opening", "Sharper for the opening scene only (+50% on those pictures)"],
                 ["all", "Sharper for every picture (+50% per picture)"]], "default": "standard",
     "help": "Pictures are drawn at the model's default size and then enlarged to the video's size and zoomed in by the editor, "
             "so they can look soft. A sharper (2K) picture is shrunk down instead, which keeps real detail. The opening scene "
             "is where viewers decide to stay. Not every picture model supports it: if one doesn't, the normal size is used.",
     "apply": "new videos", "snapshot": True},
    {"key": "EXPRESSION_SHEETS", "group": "cost", "label": "Expression sheet for each main character", "type": "bool", "default": True,
     "help": "One extra picture per character (about 4 cents), drawn once and reused in every part. Faces keep the same look whatever the emotion.", "apply": "new videos", "snapshot": True},
    {"key": "IMAGE_CONCURRENCY", "group": "cost", "label": "Pictures drawn at the same time", "type": "number", "min": 1, "max": 8, "step": 1,
     "help": "Higher is faster but hits Google's rate limits sooner.", "apply": "live"},
    {"key": "GEMINI_MAX_PARALLEL", "group": "cost", "label": "AI calls at the same time (whole studio)", "type": "number", "min": 1, "max": 32, "step": 1,
     "help": "A safety limit across all videos.", "apply": "restart"},
    # ---------------- models & prices
    {"key": "GEMINI_TEXT_MODEL", "group": "models", "label": "Main text model", "type": "text", "help": "Scripts, research, planning, analysis.", "apply": "live"},
    {"key": "GEMINI_FAST_MODEL", "group": "models", "label": "Fast model (light tasks)", "type": "text", "help": "Checks, sorting, inspector.", "apply": "live"},
    {"key": "GEMINI_IMAGE_MODEL", "group": "models", "label": "Picture model", "type": "text", "help": "", "apply": "live"},
    {"key": "GEMINI_TTS_MODEL", "group": "models", "label": "Voice model", "type": "text", "help": "", "apply": "live"},
    {"key": "VEO_MODEL", "group": "models", "label": "AI video model", "type": "text", "help": "Only in AI-video mode.", "apply": "live"},
    {"key": "PRICE_TEXT", "group": "models", "label": "Main text price (US$ per 1M tokens: in / out)", "type": "pair", "price": "text", "apply": "live", "help": "Estimates only - your Google bill is exact."},
    {"key": "PRICE_FAST", "group": "models", "label": "Fast model price (in / out)", "type": "pair", "price": "text_fast", "apply": "live", "help": ""},
    {"key": "PRICE_IMAGE", "group": "models", "label": "Picture price (in / out)", "type": "pair", "price": "image", "apply": "live", "help": "Economy pictures are recorded at half."},
    {"key": "PRICE_VOICE", "group": "models", "label": "Voice price (in / out)", "type": "pair", "price": "voice", "apply": "live", "help": ""},
    {"key": "VEO_PRICE_PER_SECOND", "group": "models", "label": "AI video price (US$ per second)", "type": "number", "min": 0, "max": 10, "step": 0.01, "help": "", "apply": "live"},
    # ---------------- engine
    {"key": "VIDEO_MODE", "group": "engine", "label": "Scene visuals", "type": "select",
     "options": [["stills", "Still pictures with camera moves (free)"], ["ai", "AI video clips (paid per second)"]],
     "help": "Switch only when no video is half-way through its pictures or clips.", "apply": "restart"},
    {"key": "VEO_RESOLUTION", "group": "engine", "label": "AI video resolution", "type": "select", "options": [["720p", "720p"], ["1080p", "1080p"]], "help": "", "apply": "live"},
    {"key": "VEO_CONCURRENCY", "group": "engine", "label": "AI clips made at the same time", "type": "number", "min": 1, "max": 6, "step": 1, "help": "", "apply": "live"},
    # ---------------- growth automation
    {"key": "AGENT_TASK_BUDGET_USD", "group": "cost", "label": "Most one agent task may spend (US$)", "type": "number",
     "min": 0.1, "max": 100, "step": 0.1, "default": 5.0,
     "help": "A hard cap per task for BHIM's standing agents (writer, media, creator…): the agent stops when it is "
             "reached and reports what it finished. Temporary agents have their own, smaller cap.", "apply": "live"},
    {"key": "TEMP_AGENT_MAX_USD", "group": "cost", "label": "Most a temporary agent may spend (US$)", "type": "number",
     "min": 0.05, "max": 20, "step": 0.05, "default": 0.5,
     "help": "BHIM creates a temporary specialist only when no standing agent fits; it gets the smallest budget "
             "that does the job, never more than this.", "apply": "live"},
    {"key": "DOCTOR_AUTOFIX", "group": "growth", "label": "Studio Doctor fixes safe problems by itself", "type": "bool", "default": True,
     "help": "Every 20 minutes the Doctor checks the studio (free - no AI calls). Safe, reversible fixes (a step left "
             "'running' by a crash, economy pictures as the default, clearing expired trash) are applied by itself and "
             "listed with Undo; anything else waits for you.", "apply": "live"},
    {"key": "AUTOPILOT", "group": "growth", "label": "Background growth sync (sync, analysis, demand map)", "type": "bool", "default": True,
     "help": "Needs a connected YouTube channel.", "apply": "live"},
    {"key": "YOUTUBE_CAPTIONS", "group": "growth", "label": "Publish YouTube captions", "type": "bool", "default": False,
     "help": "Reconnect YouTube after turning this on. Google requires an additional channel-management permission.",
     "apply": "live"},
    {"key": "YOUTUBE_COMMENT_MINING", "group": "growth", "label": "Learn from public YouTube comments", "type": "bool",
     "default": False, "help": "Samples recent public comments without author details. Reconnect YouTube if access is denied.",
     "apply": "live"},
    {"key": "YOUTUBE_PACKAGING_EDITS", "group": "growth", "label": "Allow remote YouTube packaging edits", "type": "bool",
     "default": False, "help": "Reconnect to grant channel-management permission.",
     "apply": "live"},
    {"key": "AUTONOMY_PACKAGING_ROTATION", "group": "growth", "label": "Rotate enrolled YouTube packaging",
     "type": "bool", "default": False, "help": "Allows configured title or thumbnail rotations on underperforming public videos.",
     "apply": "live"},
    {"key": "AUTONOMY_LEARNING", "group": "growth", "label": "Trial evidence-backed guidance",
     "type": "bool", "default": False, "help": "Applies checked Playbook and eligible guideline trials; rolls back on measured regression.",
     "apply": "live"},
    {"key": "AUTONOMY_REGRESSION_PCT", "group": "growth", "label": "Learning trial rollback threshold (%)",
     "type": "number", "min": 5, "max": 80, "step": 1, "default": 20, "help": "Relative decline vs. comparable baseline videos.",
     "apply": "live"},
    {"key": "AUTONOMY_INDEX_FEEDS", "group": "growth", "label": "Index fresh feed notes in Reservoir", "type": "bool",
     "default": False, "help": "Stores eligible configured feed summaries as unverified notes.", "apply": "live"},
    {"key": "AUTONOMY_ENABLED", "group": "growth", "label": "Commission and upload unattended drafts", "type": "bool",
     "default": False, "help": "Stills only. Uses completed story research and uploads privately to explicitly linked channels after QA.",
     "apply": "live"},
    {"key": "AUTONOMY_DAILY_USD", "group": "growth", "label": "Unattended work: daily spend ceiling (US$)", "type": "number",
     "min": 0, "max": 1000, "step": 0.1, "default": 5, "help": "Counts all studio AI spending. 0 blocks unattended work.", "apply": "live"},
    {"key": "AUTONOMY_MONTHLY_USD", "group": "growth", "label": "Unattended work: monthly spend ceiling (US$)", "type": "number",
     "min": 0, "max": 10000, "step": 1, "default": 25, "help": "Counts all studio AI spending. 0 blocks unattended work.", "apply": "live"},
    {"key": "AUTONOMY_MAX_CONCURRENT", "group": "growth", "label": "Unattended work: simultaneous commissions", "type": "number",
     "min": 1, "max": 4, "step": 1, "default": 1, "help": "", "apply": "live"},
    {"key": "SYNC_EVERY_HOURS", "group": "growth", "label": "Sync YouTube every (hours)", "type": "number", "min": 6, "max": 168, "step": 1, "default": 23, "help": "", "apply": "live"},
    {"key": "ANALYSE_EVERY_DAYS", "group": "growth", "label": "Re-analyse the channel every (days)", "type": "number", "min": 1, "max": 30, "step": 1, "default": 7,
     "help": "Also after every new upload. ≈ $0.13 per analysis.", "apply": "live"},
    {"key": "DEMAND_EVERY_DAYS", "group": "growth", "label": "Refresh the demand map every (days)", "type": "number", "min": 1, "max": 30, "step": 1, "default": 7,
     "help": "≈ 2,500 of 10,000 free daily YouTube quota units per refresh.", "apply": "live"},
    # ---------------- storage
    {"key": "BACKUP_KEEP", "group": "storage", "label": "Daily backups to keep", "type": "number", "min": 0, "max": 365, "step": 1, "help": "0 = no automatic backups.", "apply": "live"},
]
BY_KEY = {s["key"]: s for s in SPEC}
LEGACY = {"monthly_budget_usd": None, "music_file": None}   # older keys some code still reads


# ------------------------------------------------------------------ storage (database + file mirror)

def _file() -> Dict[str, Any]:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_file(data: Dict[str, Any]) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(FILE)


def saved() -> Dict[str, Any]:
    """Values saved on the Settings page: the database when it is up, else the file mirror."""
    from app import db
    if db.enabled():
        try:
            rows = db.query("SELECT key, value FROM app_settings")
            if rows:
                return {r["key"]: r["value"] for r in rows}
        except Exception as e:  # noqa: BLE001
            log.info("settings table not readable (%s) - using the file", e)
    return {k: v for k, v in _file().items() if k in BY_KEY}


def default(key: str) -> Any:
    s = BY_KEY[key]
    if s["type"] == "pair":
        return list(_PRICE_DEFAULTS.get(s["price"], (0, 0)))
    if hasattr(config, key):
        return getattr(config, key) if key not in _ORIGINAL else _ORIGINAL[key]
    return s.get("default")


_ORIGINAL: Dict[str, Any] = dict(config.BEFORE_SAVED)   # .env / built-in values before any saved override
_PRICE_DEFAULTS = {k: tuple(v) for k, v in config.PRICES.items()}


def value(key: str) -> Any:
    v = saved().get(key)
    return v if v is not None else default(key)


def snapshot() -> Dict[str, Any]:
    """The settings a new video keeps for its whole life (so a later change never changes it)."""
    return {s["key"]: value(s["key"]) for s in SPEC if s.get("snapshot")}


def for_video(d: Optional[dict], key: str) -> Any:
    """A setting as this video was created with it (its snapshot), else the current value."""
    snap = ((d or {}).get("settings") or {}).get("studio") or {}
    return snap[key] if key in snap else value(key)


# ------------------------------------------------------------------ validate, save, apply

def _clean(key: str, v: Any) -> Any:
    s = BY_KEY.get(key)
    if not s:
        raise ValueError(f"Unknown setting {key}")
    t = s["type"]
    if t == "bool":
        return bool(v)
    if t == "number":
        x = float(v)
        if not s["min"] <= x <= s["max"]:
            raise ValueError(f"{s['label']}: between {s['min']} and {s['max']}")
        return int(x) if float(s.get("step", 1)).is_integer() and x.is_integer() else x
    if t == "pair":
        a, b = (float(x) for x in v)
        if a < 0 or b < 0:
            raise ValueError(f"{s['label']}: prices can't be negative")
        return [a, b]
    if t == "select":
        if v not in [o[0] for o in s["options"]]:
            raise ValueError(f"{s['label']}: unknown choice")
        return v
    v = str(v).strip()
    if not v or len(v) > 120:
        raise ValueError(f"{s['label']}: enter a value")
    return v


def save(changes: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and store changes (None = back to the default), record the history, apply the live ones."""
    from app import db
    changes = dict(changes)
    if "monthly_budget_usd" in changes:   # the older API name
        changes["MONTHLY_BUDGET_USD"] = changes.pop("monthly_budget_usd") or 0
    music = changes.pop("music_file", "__unset__")
    clean = {k: (None if v is None else _clean(k, v)) for k, v in changes.items()}
    with _lock:
        cur = saved()
        file = _file()
        for k, v in clean.items():
            old = cur.get(k)
            if v is None:
                file.pop(k, None)
            else:
                file[k] = v
            if db.enabled():
                try:
                    if v is None:
                        db.execute("DELETE FROM app_settings WHERE key = %s", (k,))
                    else:
                        db.execute("""INSERT INTO app_settings (key, value, updated_at) VALUES (%s, %s, now())
                                      ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()""",
                                   (k, json.dumps(v)))
                    db.execute("INSERT INTO app_settings_history (key, old_value, new_value) VALUES (%s, %s, %s)",
                               (k, json.dumps(old), json.dumps(v)))
                except Exception as e:  # noqa: BLE001 - the file mirror still has it
                    log.warning("setting %s not saved in the database: %s", k, e)
        if music != "__unset__":
            file["music_file"] = music
        _write_file(file)
    apply()
    return load()


def apply() -> None:
    """Push saved values into the running studio (every module that copied the value at import)."""
    vals = {s["key"]: value(s["key"]) for s in SPEC}
    for k, v in vals.items():
        s = BY_KEY[k]
        if s["type"] == "pair":
            config.PRICES[s["price"]] = tuple(v)
            continue
        if s.get("apply") == "restart" or not hasattr(config, k):
            continue
        _ORIGINAL.setdefault(k, getattr(config, k))
        for name, mod in list(sys.modules.items()):
            if (name == "app" or name.startswith("app.")) and mod is not None and hasattr(mod, k) and not callable(getattr(mod, k)):
                try:
                    setattr(mod, k, v)
                except (AttributeError, TypeError):
                    pass
    try:   # values derived from others
        from app.studio import series
        series.PART_TARGET_MIN = float(vals["VIDEO_TARGET_MIN"])
    except Exception:  # noqa: BLE001
        pass


def startup() -> None:
    """At start: remember the .env values, copy file-only values into the database once, apply everything."""
    from app import db
    for s in SPEC:
        if s["type"] != "pair" and hasattr(config, s["key"]):
            _ORIGINAL.setdefault(s["key"], getattr(config, s["key"]))
    f = _file()
    if f.get("monthly_budget_usd") is not None and "MONTHLY_BUDGET_USD" not in f:   # budget saved before this page
        f["MONTHLY_BUDGET_USD"] = f["monthly_budget_usd"]
        _write_file(f)
    if db.enabled():
        try:
            have = {r["key"] for r in db.query("SELECT key FROM app_settings")}
            for k, v in _file().items():
                if k in BY_KEY and k not in have:
                    db.execute("INSERT INTO app_settings (key, value) VALUES (%s, %s) ON CONFLICT DO NOTHING", (k, json.dumps(v)))
        except Exception as e:  # noqa: BLE001
            log.info("settings not copied to the database yet: %s", e)
    apply()


def describe() -> List[dict]:
    """The Settings page: groups with every setting, its value, its default and where it comes from."""
    sv = saved()
    out = []
    for gid, title, about in GROUPS:
        items = []
        for s in SPEC:
            if s["group"] != gid:
                continue
            d = default(s["key"])
            items.append({**{k: v for k, v in s.items() if k not in ("price",)}, "value": sv.get(s["key"], d), "default": d,
                          "source": "saved" if s["key"] in sv else "env/default"})
        out.append({"id": gid, "title": title, "about": about, "items": items})
    return out


def history(limit: int = 30) -> List[dict]:
    from app import db
    if not db.enabled():
        return []
    try:
        return db.query("SELECT at, key, old_value, new_value FROM app_settings_history ORDER BY at DESC LIMIT %s", (limit,))
    except Exception:  # noqa: BLE001
        return []


# ------------------------------------------------------------------ the older API (kept for existing callers)

def load() -> Dict[str, Any]:
    f = _file()
    return {"monthly_budget_usd": value("MONTHLY_BUDGET_USD") or None, "music_file": f.get("music_file"),
            **{s["key"]: value(s["key"]) for s in SPEC}}


def budget() -> float:
    return float(value("MONTHLY_BUDGET_USD") or 0)
