"""Episodes: separate videos that continue a story (part 1 released, then part 2, 3…).

A new episode names the video it continues (`project["episode"]["prev"]`). From it, the studio takes:
- the story so far (a running summary) and how the last episode ended → the script continues from there;
- the characters (ids, names, descriptions, voices) and the visual style → same faces and look;
- the style reference and character sheets → kept in publish/continuity/ when a video is approved,
  because the working images are deleted then. (Older videos without that kit fall back to their clean
  thumbnail as the style reference; their characters are redrawn from the same descriptions.)

Different from a long video made in parts: those parts are joined into ONE video. Episodes stay separate videos.
"""
import re
from pathlib import Path
from typing import Optional

from app.core import language
from app.studio import assets, storage

STORY_MAX = 6000     # characters of "story so far" passed on (the most recent episodes win)
EPISODE_MAX = 1400   # characters summarising one episode


def kit_dir(slug: str) -> Path:
    return storage.project_dir(slug) / "publish" / "continuity"


def previous(d: dict) -> Optional[dict]:
    prev = (d.get("episode") or {}).get("prev")
    if not prev:
        return None
    try:
        return storage.load(prev)
    except FileNotFoundError:
        return None


def series_title(d: dict) -> str:
    ep = d.get("episode") or {}
    return ep.get("series_title") or (d.get("script") or {}).get("title_hi") or d.get("topic") or ""


def _sentences(text: str, n: int) -> str:
    parts = re.split(r"(?<=[।!?.])\s+", (text or "").strip())
    return " ".join(parts[:n])


def episode_summary(d: dict) -> str:
    """A compact account of one episode: its title and the gist of every scene."""
    sc = d.get("script") or {}
    lines = [f"{sc.get('title_hi') or d.get('topic')}:"]
    for s in sc.get("scenes", []):
        lines.append(_sentences(s.get("narration_hi", ""), 1))
    return " ".join(lines)[:EPISODE_MAX]


def ending(d: dict) -> str:
    scenes = (d.get("script") or {}).get("scenes", [])
    return " ".join(s.get("narration_hi", "") for s in scenes[-2:])[-500:]


def story_so_far(prev: dict) -> str:
    """Everything up to and including `prev`, newest last, trimmed from the start if long."""
    before = (prev.get("episode") or {}).get("story", "")
    n = (prev.get("episode") or {}).get("n", 1)
    text = (before + "\n" if before else "") + f"Episode {n} - {episode_summary(prev)}"
    return text[-STORY_MAX:]


def info(prev: dict) -> dict:
    """What a new episode would take over (shown in New video before you create it)."""
    sc = prev.get("script") or {}
    s = prev.get("settings") or {}
    n = (prev.get("episode") or {}).get("n", 1) + 1
    has_look = any(kit_dir(prev["slug"]).glob("style.*")) or any((storage.project_dir(prev["slug"]) / "images").glob("style-ref.*")) \
        or bool((prev.get("final") or {}).get("thumbnail"))
    return {
        "slug": prev["slug"], "title": sc.get("title_hi") or prev.get("topic"), "series_title": series_title(prev),
        "next_n": n, "stage": prev.get("stage"),
        "characters": [{"id": c["id"], "name": c["name"], "voice": c.get("voice")} for c in sc.get("characters", [])],
        "voice": s.get("voice"), "genre": s.get("genre"), "language_style": s.get("language_style"),
        "language": language.of_settings(s),                                  # EN: the next episode keeps it
        "channel_id": s.get("channel_id"), "audience": s.get("audience", ""), "duration_min": s.get("duration_min"),
        "has_look": has_look, "story": story_so_far(prev), "ending": ending(prev),
        "thumb": f"/files/{prev['slug']}/{(prev.get('final') or {}).get('thumbnail', '').split('?')[0]}"
                 if (prev.get("final") or {}).get("thumbnail") else None,
    }


def start(prev: dict) -> dict:
    """The `episode` record and the extra script instructions for the episode after `prev`."""
    pe = prev.get("episode") or {}
    n = pe.get("n", 1) + 1
    title = series_title(prev)
    record = {"series": pe.get("series") or prev["slug"], "series_title": title, "n": n, "prev": prev["slug"],
              "story": story_so_far(prev)}
    sc = prev.get("script") or {}
    chars = "; ".join(f"{c['id']} = {c['name']}: {c.get('description_en', '')}" for c in sc.get("characters", []))
    notes = (f"THIS IS EPISODE {n} of the series «{title}» - a separate video that continues the story.\n"
             f"Story so far:\n{record['story']}\n\n"
             f"The previous episode ended with: «{ending(prev)}»\n\n"
             "Open with a short recap hook (1-2 sentences), then continue the story from there. Keep the same tone, "
             "world and narration style. Reuse these exact character ids, names and descriptions when they appear: "
             f"{chars or '(none)'}.\nVisual style (use exactly): {sc.get('style_bible', '')}\n"
             + (f"Title: the series name and 'Part {n}' (e.g. «{title} - Part {n}»)." if language.of_settings(prev.get("settings")) == language.ENGLISH
                else f"Title: the series name and 'भाग {n}' (e.g. «{title} - भाग {n}»)."))
    return {"record": record, "notes": notes}


def save_kit(slug: str) -> None:
    """Before a finished video's working images are deleted, keep what the next episode needs to look the same."""
    pdir = storage.project_dir(slug)
    kit = kit_dir(slug)
    found = {}
    ref = (storage.load(slug).get("style_ref") or "").split("?")[0]   # the approved test image (the look)
    if ref and (pdir / ref).is_file():
        found["style"] = pdir / ref
    for pat in ("images/style-ref.*", "assets/style.*"):
        for f in sorted(pdir.glob(pat)):
            found.setdefault("style", f)
    for folder in ("images", "assets"):
        for f in sorted((pdir / folder).glob("char-*.*")):
            found.setdefault(f.stem, f)
    if not found:
        return
    kit.mkdir(parents=True, exist_ok=True)
    for name, f in found.items():
        if f.is_file() and not f.is_symlink():
            assets.put(f, kit / f"{name}{f.suffix.lower()}")


def asset(d: dict, name: str) -> Optional[Path]:
    """The previous episode's style reference ('style') or character sheet ('char-<id>')."""
    prev = previous(d)
    if not prev:
        return None
    pdir = storage.project_dir(prev["slug"])
    for folder in (kit_dir(prev["slug"]), pdir / "images", pdir / "assets"):
        hit = next(iter(sorted(folder.glob(f"{'style-ref' if name == 'style' and folder.name == 'images' else name}.*"))), None)
        if hit:
            return hit
    if name == "style":   # an older video without a kit: its clean thumbnail carries the look
        thumb = (prev.get("final") or {}).get("thumbnail")
        if thumb and (pdir / thumb.split("?")[0]).exists():
            return pdir / thumb.split("?")[0]
    return None
