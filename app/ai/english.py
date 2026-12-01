"""The language the studio talks to the creator in: English. Hindi is for the videos.

RULE is added to every agent that writes for the creator (BHIM, the video assistant, strategist, analyst, story
scout, market analyst, coach, reviewer). Video content stays Hindi where it is made (scripts, narration, titles for
YouTube); wherever such content is SHOWN to the creator, the same AI call also returns it in Hinglish (Hindi in
Roman letters) - no extra calls are made for language.
"""
import re

RULE = """LANGUAGE FOR THE CREATOR: write every message, explanation, suggestion, insight, reasoning, description,
summary and label in clear, simple ENGLISH - even when the creator, the data or the video is Hindi. Never write
Devanagari in these. When you must quote Hindi video content (a title, a line of the script, a search phrase), write
it in Hinglish - Hindi in Roman letters, e.g. "Gaon ki us baoli ke paani mein kya tha?". Only fields that ARE the
video's Hindi content (named *_hi, text_hi, narration, Hindi titles for YouTube) are written in Devanagari."""

DEVANAGARI = re.compile(r"[ऀ-ॿ]")


def has_hindi(t) -> bool:
    return isinstance(t, str) and bool(DEVANAGARI.search(t))


def rule() -> str:
    """The language rule as it is now (the built-in text, or your amended version)."""
    from app.studio import guidelines
    return guidelines.get("language.rule")
