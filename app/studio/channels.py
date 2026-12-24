"""Channels: a profile per YouTube channel (audience, tone, defaults, intro/ending videos, logo…).

workspace/channels/<id>/channel.json  + intro.<ext> / outro.<ext> / logo.<ext>
A video made for a channel uses its defaults, and every AI step gets the channel brief so it knows who
the video is for. Without a channel, content is written for a broad general audience.
"""
import json
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import BinaryIO, List, Optional

from app.core.config import MAX_VIDEO_MIN, ROOT
from app.media import frame
from app.studio import guidelines

DIR = ROOT / "workspace" / "channels"
DIR.mkdir(parents=True, exist_ok=True)

FIELDS = {  # field: (label, help)
    "name": ("Channel name", ""),
    "handle": ("YouTube handle or URL", "e.g. @GyaanYatra"),
    "about": ("What the channel is about", "mission, topics, what makes it different"),
    "audience": ("Target audience", "age, interests, region, knowledge level"),
    "tone": ("Tone & brand voice", "e.g. warm and respectful, never sensational; uses 'दोस्तों'"),
    "language": ("Language of the videos", "hi = Hindi, en = English (EN)"),
    "language_style": ("Language style", "Hindi: conversational / hinglish / shuddh · English: global_english / storyteller_english"),
    "genre": ("Default genre", ""),
    "voice": ("Default narrator voice", ""),
    "orientation": ("Video orientation", "empty = the studio's Settings"),
    "duration_min": ("Default video length (min)", ""),
    "visual_style": ("Visual brand", "look of images/thumbnails, colours, recurring mascot…"),
    "cta": ("Call to action", "how every video should end, e.g. subscribe line"),
    "hashtags": ("Default hashtags", "#GyaanYatra #Hindi"),
    "avoid": ("Always avoid", "topics or words the channel never uses"),
}
MEDIA = ("intro", "outro", "logo", "narrator")
IMAGES = ("logo", "narrator")    # the narrator face: the one portrait every narrator clip starts from
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}


def _dir(cid: str) -> Path:
    if not re.fullmatch(r"[a-z0-9]{6,20}", cid or ""):
        raise FileNotFoundError(cid)
    return DIR / cid


def media_file(cid: str, kind: str) -> Optional[Path]:
    d = _dir(cid)
    exts = IMAGE_EXT if kind in IMAGES else VIDEO_EXT
    return next((p for p in sorted(d.glob(f"{kind}.*")) if p.suffix.lower() in exts), None) if d.exists() else None


def get(cid: Optional[str]) -> Optional[dict]:
    if not cid:
        return None
    try:
        c = json.loads((_dir(cid) / "channel.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    for k in MEDIA:
        f = media_file(cid, k)
        c[k] = {"name": f.name, "url": f"/channel-files/{cid}/{f.name}?v={int(f.stat().st_mtime)}"} if f else None
    return c


def list_all() -> List[dict]:
    out = []
    for p in DIR.glob("*/channel.json"):
        c = get(p.parent.name)
        if c:
            out.append(c)
    return sorted(out, key=lambda c: c.get("name", "").lower())


def _clean(data: dict) -> dict:
    out = {k: str(data.get(k, "") or "").strip()[:2000] for k in FIELDS if k != "duration_min"}
    if out["orientation"] not in frame.ORIENTATIONS:
        out["orientation"] = ""          # "" = the studio's setting
    from app.core import language        # EN: the videos' language; an older profile without it follows its style
    if not language.valid(out["language"]):
        out["language"] = language.style_language(out["language_style"]) or language.DEFAULT
    try:
        out["duration_min"] = max(0.5, min(float(MAX_VIDEO_MIN), float(data.get("duration_min") or 3)))
    except (TypeError, ValueError):
        out["duration_min"] = 3.0
    return out


def orientation(cid: Optional[str]) -> str:
    """The shape a new video of this channel gets: the channel's own choice, else the Settings page."""
    from app.studio import prefs
    return (get(cid) or {}).get("orientation") or prefs.value("VIDEO_ORIENTATION")


def set_youtube(cid: str, youtube_channel_id: Optional[str]) -> dict:
    """Which connected YouTube channel this profile's videos upload to."""
    c = get(cid)
    if not c:
        raise FileNotFoundError(cid)
    data = json.loads((_dir(cid) / "channel.json").read_text(encoding="utf-8"))
    data["youtube_channel_id"] = youtube_channel_id or None
    (_dir(cid) / "channel.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return get(cid)


def save(data: dict, cid: Optional[str] = None) -> dict:
    c = _clean(data)
    if not c["name"]:
        raise ValueError("Channel name is required")
    if cid:
        old = get(cid)
        if not old:
            raise FileNotFoundError(cid)
        c["created"] = old.get("created", time.time())
        if data.get("orientation") is None:
            c["orientation"] = old.get("orientation", "")    # a caller that doesn't know the field keeps it
        if data.get("language") is None:
            from app.core import language
            c["language"] = language.of_channel(old)        # likewise the language (EN)
        if old.get("youtube_channel_id"):
            c["youtube_channel_id"] = old["youtube_channel_id"]   # set on its own (link to a YouTube channel)
    else:
        cid = uuid.uuid4().hex[:10]
        c["created"] = time.time()
    c["id"] = cid
    c["updated"] = time.time()
    d = _dir(cid)
    d.mkdir(parents=True, exist_ok=True)
    (d / "channel.json").write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
    return get(cid)


def delete(cid: str) -> None:
    shutil.rmtree(_dir(cid), ignore_errors=True)


def save_media(cid: str, kind: str, stream: BinaryIO, filename: str) -> dict:
    if kind not in MEDIA or not get(cid):
        raise ValueError("Unknown channel or media type")
    if kind in IMAGES:
        ext = Path(filename).suffix.lower()
        if ext not in IMAGE_EXT:
            raise ValueError(f"{'Logo' if kind == 'logo' else 'The narrator face'} must be PNG, JPG or WebP")
        d = _dir(cid)
        tmp = d / f".upload{ext}"
        tmp.write_bytes(stream.read(20 * 1024 * 1024 + 1)[:20 * 1024 * 1024])
        from PIL import Image
        try:
            Image.open(tmp).verify()  # raises if not an image
            if kind == "narrator" and min(Image.open(tmp).size) < 512:
                raise ValueError("The narrator face should be at least 512 pixels on its short side")
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        from app.studio import branding
        for old in list(d.glob(f"{kind}.*")):
            branding.set_aside(old)       # kept aside, never deleted: clips made from it stay explainable
        tmp.replace(d / f"{kind}{ext}")
    else:
        from app.studio import branding
        branding.save(stream, filename, _dir(cid), kind)  # checks it's a playable video
    return get(cid)


def remove_media(cid: str, kind: str) -> dict:
    f = media_file(cid, kind)
    if f:
        from app.studio import branding
        branding.set_aside(f)
    return get(cid)


def brief(c: Optional[dict]) -> str:
    """What every AI step is told about who the video is for."""
    if not c:
        from app.core import language
        return language.pick(
            "NO SPECIFIC CHANNEL: write for a broad, general Indian audience interested in this topic - "
            "accessible to newcomers, no assumptions about prior knowledge or a particular brand voice.",
            "NO SPECIFIC CHANNEL: write for a broad, general English-speaking audience around the world interested in "
            "this topic - accessible to newcomers, no assumptions about prior knowledge or a particular brand voice.")
    rows = [("Channel", c.get("name")), ("Handle", c.get("handle")), ("About", c.get("about")),
            ("Target audience", c.get("audience")), ("Tone & brand voice", c.get("tone")),
            ("Visual brand", c.get("visual_style")), ("Ending / call to action", c.get("cta")),
            ("Always avoid", c.get("avoid")), ("Default hashtags", c.get("hashtags"))]
    return "CHANNEL THIS VIDEO IS FOR (tailor everything to it):\n" + "\n".join(
        f"- {k}: {v}" for k, v in rows if v)


PROFILE_SYSTEM = (
    "You help a Hindi YouTube creator set up a channel profile. Use the creator's notes and the "
                    "search findings; where nothing is known, propose sensible defaults that fit the channel name. "
                    "Write fields in English (the CTA may be in Hindi). Never claim facts about the channel that "
                    "weren't found.")



def draft_with_ai(name: str, handle: str = "", notes: str = "") -> dict:
    """Suggest a profile from the channel name/handle (Google Search) + the creator's notes. Nothing is saved."""
    from google.genai import types
    from app.studio import genres
    from app.ai import llm
    from app.ai.gemini import _retry, client
    from app.core.config import GEMINI_TEXT_MODEL
    found = ""
    if handle or name:
        try:
            r = _retry(lambda: client().models.generate_content(
                model=GEMINI_TEXT_MODEL,
                contents=f"Find what the YouTube channel '{name}' {handle} publishes: topics, style, audience, "
                         f"language. If you can't find it, say NOT FOUND. Do not guess.",
                config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())])))
            found = (r.text or "")[:4000]
        except Exception:  # noqa: BLE001
            found = ""
    from app.core import language
    schema = {"type": "object", "properties": {k: {"type": "string"} for k in FIELDS
                                               if k not in ("name", "voice", "duration_min", "orientation", "language")},
              "required": ["about", "audience", "tone", "language_style", "genre", "visual_style", "cta", "hashtags"]}
    schema["properties"]["genre"] = {"type": "string", "enum": list(genres.GENRES)}
    schema["properties"]["language_style"] = {"type": "string", "enum": list(language.STYLES[language.current()])}
    out = llm._json(guidelines.get("channel.profile"),
                    f"Channel name: {name}\nHandle/URL: {handle}\nCreator's notes: {notes}\n\nSearch findings:\n{found or 'none'}",
                    schema, effort="low", max_tokens=4000)
    out["found_online"] = bool(found) and "NOT FOUND" not in found.upper()
    return out
