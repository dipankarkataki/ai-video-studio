"""The picture inspector: a fast, cheap look at every drawn picture before the creator sees it.

It checks what a professional editor would reject - the same person drawn twice, the wrong number of people,
props or light sources that don't belong in the place (a lantern inside a car), text in the picture, broken
anatomy, a picture that doesn't show what the narration says - and finds the focal points (faces, the key object)
that the editor punches in on when the still is animated.

One call to GEMINI_FAST_MODEL per picture (a fraction of a cent). A picture with a serious problem is redrawn once
automatically, so the creator doesn't pay for a rejection round later.
"""
import json
from pathlib import Path
from typing import List, Optional

from app.core import language

SERIOUS = {"duplicate_person", "wrong_people_count", "character_mismatch", "out_of_place", "text_in_image", "anatomy",
           "wrong_subject"}
# Background people and props only create the mood: if the picture fits the moment, it is kept - a redraw for
# them is never worth paying for. Only the MAIN characters and what the shot is about must be exact.

SCHEMA = {"type": "object", "properties": {
    "people_seen": {"type": "integer", "description": "How many distinct people are visible"},
    "problems": {"type": "array", "items": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": sorted(SERIOUS) + ["minor"]},
        "detail": {"type": "string"},
        "who": {"type": "string", "description": "The name of the main character concerned, if it is about one"}},
        "required": ["kind", "detail"]}},
    "focus": {"type": "array", "description": "Up to 3 focal points, most important first", "items": {
        "type": "object", "properties": {
            "label": {"type": "string"},
            "x": {"type": "number"}, "y": {"type": "number"}, "w": {"type": "number"}, "h": {"type": "number"}},
        "required": ["label", "x", "y", "w", "h"]}},
}, "required": ["people_seen", "problems", "focus"]}

PROMPT = """You are the picture editor of a professional YouTube studio. Inspect this picture made for one shot.

What the shot should show: {prompt}
Place and its real light sources: {setting}
Main characters who should be visible: {people}
{sheets}
The MAIN characters must be exact. Background people and background objects are only atmosphere: their number,
looks and details never matter - report them as minor at most.

Report only real problems a viewer would notice:
- duplicate_person: a MAIN character appears twice (two copies, a twin, a mirror double).
- wrong_people_count: a MAIN character is missing, or an extra person looks like a main character.
  Never for the number of background or unnamed people.
- character_mismatch: a MAIN character clearly doesn't look like their character sheet (another face, hair,
  build, age or wardrobe).
- out_of_place: a prominent prop, light source, clothing or action that makes no sense for the place, era or
  moment (e.g. a lantern or candle inside a car, fog indoors, modern objects in an old period). Small background
  details are minor.
- text_in_image: letters, words, captions, signs or logos.
- anatomy: broken hands, faces or bodies of the main characters or anyone in clear focus.
- wrong_subject: the picture doesn't show what the shot is about.
- minor: everything else - small things that don't need a redraw.
Then give up to 3 focal points (the faces and the key object), as boxes with x, y, w, h from 0 to 1 of the
picture width/height."""


def check(image: Path, prompt: str, setting: str, people: List[str], extra: int, sheets: Optional[list] = None) -> dict:
    """{ok, problems, fix, focus, people_seen}. Never raises: if the check itself fails the picture is kept.
    sheets: [(name, path)] - the main characters' sheets, attached small so the look is compared in the same call."""
    from google.genai import types
    from PIL import Image

    from app.ai import gemini
    from app.core.config import GEMINI_FAST_MODEL
    who = ", ".join(people) if people else "none"
    if extra:
        who += " (plus some background people - any number is fine)"
    try:
        img = Image.open(image)
        img.thumbnail((1024, 1024))          # plenty to judge; keeps the check cheap
        contents: list = [img]
        for name, path in sheets or []:
            sh = Image.open(path)
            sh.thumbnail((512, 512))         # small: only the look is compared
            contents += [f"Character sheet of {name}:", sh]
        note = "The first image is the picture to inspect; the character sheets follow it." if sheets else ""
        from app.studio import guidelines
        contents.append(guidelines.get("picture.inspector").format(prompt=prompt[:1200], setting=setting or "as described", people=who, sheets=note))
        resp = gemini._retry(lambda: gemini.client().models.generate_content(
            model=GEMINI_FAST_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=SCHEMA)))
        r = json.loads(resp.text)
    except Exception as e:  # noqa: BLE001 - a failed check never blocks the picture
        return {"ok": True, "problems": [], "fix": "", "focus": [], "skipped": str(e)[:120]}
    probs = [p for p in r.get("problems", []) if p.get("kind") in SERIOUS]
    if not people:   # no main character in this shot: a people count is only about background → never a redraw
        probs = [p for p in probs if p["kind"] not in ("wrong_people_count", "duplicate_person", "character_mismatch")]
    focus = []
    for f in r.get("focus", [])[:3]:
        try:
            x, y, w, h = (min(1.0, max(0.0, float(f[k]))) for k in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError):
            continue
        if w > 0.02 and h > 0.02:
            focus.append({"label": str(f.get("label", ""))[:40], "x": x, "y": y, "w": w, "h": h})
    fix = "; ".join(f"{p['kind'].replace('_', ' ')}: {p['detail']}" for p in probs)
    return {"ok": not probs, "problems": probs, "fix": fix[:600], "focus": focus,
            "people_seen": r.get("people_seen")}


THUMB_SCHEMA = {"type": "object", "properties": {
    "score": {"type": "integer", "description": "0-10: how likely a viewer scrolling on a phone clicks it"},
    "readable_small": {"type": "boolean", "description": "Subject and emotion clear at 160x90 px"},
    "issues": {"type": "array", "items": {"type": "string"}},
    "fix_prompt": {"type": "string", "description": "How to redraw it better (English, for an image model)"},
    "titles": {"type": "array", "items": {"type": "object", "properties": {
        "i": {"type": "integer"}, "score": {"type": "integer", "description": "0-10 click appeal WITH this thumbnail"},
        "why": {"type": "string"}}, "required": ["i", "score", "why"]}}},
    "required": ["score", "readable_small", "issues", "fix_prompt", "titles"]}


def thumbnail_check(image: Path, titles: List[str], promise: str = "") -> dict:
    """The launch check: would people click? Thumbnail at phone size + every title option paired with it."""
    from google.genai import types
    from PIL import Image

    from app.ai import gemini
    from app.core.config import GEMINI_FAST_MODEL
    big = Image.open(image).convert("RGB")
    tall = big.height > big.width
    small = big.resize((180, 320) if tall else (320, 180))
    opts = "\n".join(f"{i}: {t}" for i, t in enumerate(titles))
    try:
        resp = gemini._retry(lambda: gemini.client().models.generate_content(
            model=GEMINI_FAST_MODEL,
            contents=["Thumbnail at full size:", big.resize((720, 1280) if tall else (1280, 720)), "Same thumbnail as seen on a phone feed:", small,
                      f"You are a YouTube packaging expert for {language.name()} channels. Judge the thumbnail like a viewer "
                      "scrolling on a phone: one clear subject, a strong readable emotion, high contrast, curiosity, "
                      "no clutter, nothing misleading. Then score each title option paired with this thumbnail "
                      "(curiosity, clarity, emotion, under ~60 characters, honest to the video's promise)."
                      f"\nThe video's promise: {promise or 'unknown'}\nTitle options:\n{opts}"],
            config=types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=language.localize(THUMB_SCHEMA))))
        import json as _json
        r = _json.loads(resp.text)
    except Exception as e:  # noqa: BLE001
        return {"skipped": str(e)[:120]}
    ranked = sorted((t for t in r.get("titles", []) if 0 <= int(t.get("i", -1)) < len(titles)), key=lambda t: -int(t["score"]))
    r["best_title"] = titles[ranked[0]["i"]] if ranked else (titles[0] if titles else "")
    r["titles"] = [{**t, "title": titles[t["i"]]} for t in ranked]
    return r
