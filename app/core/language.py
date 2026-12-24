"""The language a video is made in: Hindi (the default) or English (milestone EN, docs/ENGLISH_LANGUAGE_PLAN_2026-12-24.md).

A channel and a project carry `language` ("hi" or "en"). Everything that writes, voices, checks or shows a video's
words asks `current()`: the language of the project being worked on. It is set
- around every queued job of a project (app/pipeline/jobs.py),
- for every web request about a project (/api/projects/<slug>/..., app/core/asgi.py),
- explicitly with `using(code)` anywhere else.
Nothing set means Hindi, so every path that existed before EN behaves exactly as it did.

The stored fields keep their historical names (narration_hi, text_hi, title_hi ...): they hold the spoken text in
the project's language (decision EN-D1, no migration of saved projects).
"""
import contextlib
import contextvars
import copy
import re
from typing import Optional

HINDI, ENGLISH = "hi", "en"
CODES = (HINDI, ENGLISH)
DEFAULT = HINDI
NAMES = {HINDI: "Hindi", ENGLISH: "English"}

# script styles per language: llm.LANGUAGE_STYLES holds their wording
STYLES = {HINDI: ("conversational", "hinglish", "shuddh"), ENGLISH: ("global_english", "storyteller_english")}
DEFAULT_STYLE = {HINDI: "conversational", ENGLISH: "global_english"}
STYLE_LABELS = {"conversational": "Conversational Hindi", "hinglish": "Hinglish", "shuddh": "Shuddh / formal Hindi",
                "global_english": "Clear global English", "storyteller_english": "Storyteller English"}


def public_styles() -> list:
    """The script styles for the pages, grouped by language (one dropdown: choosing a style chooses the language)."""
    return [{"id": s, "label": STYLE_LABELS[s], "language": code, "language_label": NAMES[code]}
            for code in CODES for s in STYLES[code]]

# (code, level): level "video" is set for the work of one video and always wins; level "channel" is the language of the
# channel a page or a channel agent works for, and gives way to a video's language
_current: contextvars.ContextVar[Optional[tuple]] = contextvars.ContextVar("video_language", default=None)
VIDEO, CHANNEL = "video", "channel"


def valid(code) -> bool:
    return code in CODES


def current() -> str:
    """The language of the video being worked on now (Hindi when nothing says otherwise)."""
    cur = _current.get()
    return cur[0] if cur else DEFAULT


def is_english() -> bool:
    return current() == ENGLISH


@contextlib.contextmanager
def _set(code: Optional[str], level: str):
    if not valid(code):
        yield
        return
    token = _current.set((code, level))
    try:
        yield
    finally:
        _current.reset(token)


@contextlib.contextmanager
def using(code: Optional[str]):
    """Work in this language inside the block (the work of one video). None or an unknown code changes nothing."""
    with _set(code, VIDEO):
        yield


@contextlib.contextmanager
def for_channel(code: Optional[str]):
    """The language of the channel being worked for. It replaces another channel's language, never a video's: the work
    of one video keeps that video's language even when it runs inside a channel's scope."""
    cur = _current.get()
    if cur and cur[1] == VIDEO:
        yield
        return
    with _set(code, CHANNEL):
        yield


def style_language(style: str) -> Optional[str]:
    """The language a script style belongs to, or None for a style the studio doesn't know."""
    return next((code for code, styles in STYLES.items() if style in styles), None)


def of_settings(settings: Optional[dict]) -> str:
    """A project's language: its own `language`, else the language of its script style, else Hindi."""
    s = settings or {}
    if valid(s.get("language")):
        return s["language"]
    return style_language(str(s.get("language_style") or "")) or DEFAULT


def of_channel(ch: Optional[dict]) -> str:
    c = ch or {}
    if valid(c.get("language")):
        return c["language"]
    return style_language(str(c.get("language_style") or "")) or DEFAULT


def of_project(slug: str) -> str:
    """The language of a saved project; Hindi if it can't be read (a missing project changes nothing)."""
    try:
        from app.studio import storage
        return of_settings((storage.load(slug) or {}).get("settings"))
    except Exception:  # noqa: BLE001 - the default is the old behaviour
        return DEFAULT


def style_for(code: str, style: str = "") -> str:
    """`style` if it belongs to this language, else the language's default style."""
    return style if style in STYLES.get(code, ()) else DEFAULT_STYLE.get(code, DEFAULT_STYLE[DEFAULT])


def pick(hi: str, en: str) -> str:
    """The wording for the current language. `hi` is the text as it was before EN, kept byte for byte."""
    return en if is_english() else hi


def name() -> str:
    return NAMES[current()]


def srt_suffix() -> str:
    """Subtitle files are named <video>.<code>.srt, as YouTube expects for captions."""
    return f".{current()}.srt"


# ------------------------------------------------------------------ schemas
# The JSON schemas sent with structured calls describe the *_hi fields as Hindi. For an English video the same fields
# are described in English; for Hindi the schema object is returned unchanged.

EN_DESCRIPTIONS = {
    # script
    "title_hi": "Catchy, accurate video title in natural English. No misleading clickbait.",
    "title_en": "The same title (English).",
    "text_hi": "line: English text exactly as spoken. sfx: ''",
    "narration_hi": "The narration in English, exactly as spoken.",
    "narration_part": "The part of the scene's narration this shot covers (copied exactly).",
    # publishing kit
    "title_options": "Exactly 3 accurate, compelling, search-friendly English titles. No clickbait.",
    "thumbnail_text_hi": "2-4 word punchy, correctly spelled English thumbnail text.",
    "call_to_action_hi": "One natural spoken-English line asking for one action that fits this video",
    "pinned_comment": "A short English pinned-comment suggestion that invites discussion.",
    # ideas, strategy, references
    "topic_hi": "The idea as a short topic line in English.",
    "summary_hi": "The same story in English - used for the video",
    "titles_hi": "Working titles in English (for the video)",
    "hook_hi": "The first line as spoken (English)",
    "hook_line_hi": "First spoken line for idea 1 (English)",
    "first_line_hi": "The opening line in English, as spoken.",
    "search_hi": "3-6 English words people would type on YouTube for it",
    # the Video Assistant's tools
    "pronunciations_add": 'written → spoken English, e.g. {"Raghuvamsha": "Ruh-ghoo-vum-sha"}',
    "title_card_text": "Text for the title card ('' = the script's title)",
    "voice": "Narrator voice id from voice_catalogue (voices that speak English, e.g. Charon, Kore)",
}

_GENERIC = [   # for any other description that names Hindi
    (re.compile(r"\bHindi \(Devanagari[^)]*\)"), "English"),
    (re.compile(r"\(Devanagari[^)]*\)"), "(English)"),
    (re.compile(r"\bHindi/Hinglish\b"), "English"),
    (re.compile(r"\(Hindi, Hinglish, English\)"), "(English)"),
    (re.compile(r",? quoting the Hindi words in Hinglish \(Roman letters\)"), ", quoting the words"),
    (re.compile(r"\bin Hinglish \(Roman letters\)"), "as written"),
    (re.compile(r"\bspoken-Hindi\b"), "spoken-English"),
    (re.compile(r"\bDevanagari\b"), "English"),
    (re.compile(r"\bHindi\b"), "English"),
]


def localize_description(key: str, text: str) -> str:
    if key in EN_DESCRIPTIONS and _names_hindi(text):
        return EN_DESCRIPTIONS[key]
    for pat, rep in _GENERIC:
        text = pat.sub(rep, text)
    return text


def _names_hindi(text: str) -> bool:
    return bool(re.search(r"Hindi|Devanagari|Hinglish", text or ""))


def localize(schema):
    """The schema for the current language: unchanged (the same object) for Hindi, English descriptions for English."""
    if not is_english() or not isinstance(schema, dict):
        return schema
    out = copy.deepcopy(schema)
    _walk(out)
    return out


def _walk(node, key: str = "") -> None:
    if isinstance(node, dict):
        if isinstance(node.get("description"), str) and _names_hindi(node["description"]):
            node["description"] = localize_description(key, node["description"])
        for k, v in node.items():
            if k == "properties" and isinstance(v, dict):
                for pk, pv in v.items():
                    _walk(pv, pk)
            elif isinstance(v, (dict, list)) and k != "description":
                _walk(v, key)
    elif isinstance(node, list):
        for v in node:
            _walk(v, key)
