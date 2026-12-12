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


_ENGLISH = {"the", "of", "and", "is", "are", "was", "that", "this", "with", "for", "from", "it", "not", "by", "an", "be"}
_HINGLISH = {"hai", "hain", "ka", "ki", "ke", "ko", "aur", "nahi", "kya", "mein", "se", "ye", "yeh", "toh", "tha", "kyun"}


def is_english_script(text: str) -> bool:
    """True for a script written in English. Hindi (Devanagari, even with English terms) and Hinglish are not."""
    if len(DEVANAGARI.findall(text)) > 0.2 * len(re.findall(r"[A-Za-z]|[ऀ-ॿ]", text)):
        return False
    words = re.findall(r"[a-z']+", text.lower())
    english = sum(w in _ENGLISH for w in words)
    return english >= 3 and english > 0.12 * len(words) and english > 2 * sum(w in _HINGLISH for w in words)
