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
from typing import List

SERIOUS = {"duplicate_person", "wrong_people_count", "out_of_place", "text_in_image", "anatomy", "wrong_subject"}

SCHEMA = {"type": "object", "properties": {
    "people_seen": {"type": "integer", "description": "How many distinct people are visible"},
    "problems": {"type": "array", "items": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": sorted(SERIOUS) + ["minor"]},
        "detail": {"type": "string"}}, "required": ["kind", "detail"]}},
    "focus": {"type": "array", "description": "Up to 3 focal points, most important first", "items": {
        "type": "object", "properties": {
            "label": {"type": "string"},
            "x": {"type": "number"}, "y": {"type": "number"}, "w": {"type": "number"}, "h": {"type": "number"}},
        "required": ["label", "x", "y", "w", "h"]}},
}, "required": ["people_seen", "problems", "focus"]}

PROMPT = """You are the picture editor of a professional YouTube studio. Inspect this picture made for one shot.

What the shot should show: {prompt}
Place and its real light sources: {setting}
People who should be visible: {people}

Report only real problems a viewer would notice:
- duplicate_person: the same person appears twice (two copies, a twin, a mirror double).
- wrong_people_count: clearly more or fewer people than expected.
- out_of_place: a prop, light source, clothing or action that makes no sense for the place, era or moment
  (e.g. a lantern or candle inside a car, fog indoors, modern objects in an old period).
- text_in_image: letters, words, captions, signs or logos.
- anatomy: broken hands, faces or bodies.
- wrong_subject: the picture doesn't show what the shot is about.
- minor: small things that don't need a redraw.
Then give up to 3 focal points (the faces and the key object), as boxes with x, y, w, h from 0 to 1 of the
picture width/height."""


def check(image: Path, prompt: str, setting: str, people: List[str], extra: int) -> dict:
    """{ok, problems, fix, focus, people_seen}. Never raises: if the check itself fails the picture is kept."""
    from google.genai import types
    from PIL import Image

    from app.ai import gemini
    from app.core.config import GEMINI_FAST_MODEL
    who = ", ".join(people) if people else "no named characters"
    if extra:
        who += f" + {extra} other people"
    try:
        img = Image.open(image)
        img.thumbnail((1024, 1024))          # plenty to judge; keeps the check cheap
        resp = gemini._retry(lambda: gemini.client().models.generate_content(
            model=GEMINI_FAST_MODEL,
            contents=[img, PROMPT.format(prompt=prompt[:1200], setting=setting or "as described", people=who)],
            config=types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=SCHEMA)))
        r = json.loads(resp.text)
    except Exception as e:  # noqa: BLE001 - a failed check never blocks the picture
        return {"ok": True, "problems": [], "fix": "", "focus": [], "skipped": str(e)[:120]}
    probs = [p for p in r.get("problems", []) if p.get("kind") in SERIOUS]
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
