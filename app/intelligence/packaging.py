"""Packaging lab (T23): the three thumbnail concepts from the publishing kit, and what each title and thumbnail did.

project.json final.packaging: {"images": {"1": "publish/..."}, "history": [{at, title, thumbnail, views, ctr}]}. A concept
is drawn only when you click it (that picture is paid). The history notes what was in use and the figures YouTube showed
at that moment, so two versions can be compared; it does not change anything on YouTube.
"""
import hashlib
import time
from typing import List

from app.studio import storage, youtube

CONCEPTS = 3


def concepts(d: dict) -> List[dict]:
    kit = (d.get("final") or {}).get("youtube") or {}
    return [c for c in kit.get("thumbnail_concepts") or [] if c.get("prompt_en")][:CONCEPTS]


def _figures(d: dict) -> dict:
    vid = d.get("youtube_id")
    v = next((x for x in youtube.data().get("videos", []) if x.get("id") == vid), None) if vid else None
    a, reach = (v or {}).get("a") or {}, (v or {}).get("reach") or {}
    return {"views": a.get("views"), "ctr": round(100 * reach["ctr"], 2) if reach.get("ctr") is not None else None}


def _fingerprint(slug: str, rel) -> str:
    """Which picture this is: the file keeps its name when the thumbnail changes, so its content tells versions apart."""
    f = storage.project_dir(slug) / str(rel or "").split("?")[0]
    return hashlib.sha256(f.read_bytes()).hexdigest()[:16] if rel and f.is_file() else ""


def note(slug: str, why: str) -> None:
    """Keep what is in use now, with today's figures, before or after it changes."""
    d = storage.load(slug)
    final = d.get("final") or {}
    entry = {"at": time.time(), "why": why, "title": (final.get("youtube") or {}).get("title"),
             "thumbnail": _fingerprint(slug, final.get("thumbnail")), **_figures(d)}

    def fn(x):
        rows = x["final"].setdefault("packaging", {}).setdefault("history", [])
        if not rows or any(rows[-1].get(k) != entry[k] for k in ("title", "thumbnail", "views", "ctr")):
            rows.append(entry)
            del rows[:-30]
    if final:
        storage.update(slug, fn)


def view(d: dict) -> dict:
    final = d.get("final") or {}
    got = final.get("packaging") or {}
    images = got.get("images") or {}
    return {"concepts": [{**c, "n": i, "image": images.get(str(i))} for i, c in enumerate(concepts(d), 1)],
            "history": got.get("history") or [], "youtube": bool(d.get("youtube_id"))}
