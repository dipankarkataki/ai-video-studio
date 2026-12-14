"""Official YouTube guidance the studio relies on (T25): each point with its source page and the day it was read.

The points were read from the pages below on the date shown and paraphrased closely. They go stale: `due` says which
entries have not been checked for REVIEW_DAYS. Updating one means reading the page again and changing the date - the
studio never fetches or rewrites these by itself.
"""
import datetime
from typing import List, Optional

REVIEW_DAYS = 90
READ = "2026-12-14"
_HELP = "https://support.google.com/youtube/answer/"

ITEMS = [
    {"id": "ai_disclosure", "title": "Disclosing AI-generated or altered content", "url": _HELP + "14328491", "checked": READ,
     "points": ["Realistic-looking AI-generated or altered content must be disclosed at upload (the “AI use” option).",
                "That covers a real person shown saying or doing what they did not, altered footage of a real event or "
                "place, a realistic scene that did not happen, or music that is the main focus.",
                "Clearly unrealistic content and minor edits (filters, captions, AI help with script, outline, thumbnail "
                "or title) are listed as not needing it."]},
    {"id": "chapters", "title": "Video chapters", "url": _HELP + "9884579", "checked": READ,
     "points": ["Your own chapters need timestamps in the description starting at 00:00, at least three, in order, each "
                "at least 10 seconds long.", "They override automatic chapters."]},
    {"id": "thumbnails", "title": "Custom thumbnails", "url": _HELP + "72431", "checked": READ,
     "points": ["Uploading your own needs a verified account.",
                "Recommended 3840×2160 for videos and 2160×3840 for Shorts (at least 640 px), JPG or PNG.",
                "A thumbnail that breaks the Community Guidelines can be rejected and can cause a strike."]},
    {"id": "made_for_kids", "title": "Made for kids", "url": _HELP + "9527654", "checked": READ,
     "points": ["Every video must be set as made for kids or not.",
                "Made-for-kids videos lose personalised ads, comments, notifications, end screens and Save to playlist."]},
    {"id": "shorts", "title": "Shorts length", "url": _HELP + "15424877", "checked": READ,
     "points": ["Square or vertical videos up to three minutes count as Shorts.",
                "A Short over one minute with a copyright claim is blocked until the claim is resolved.",
                "Use a wider shape such as 16:9 for videos that should not be Shorts."]},
    {"id": "monetization", "title": "Original and authentic content", "url": _HELP + "1311392", "checked": READ,
     "points": ["Monetised content must be original, not mass-produced, repetitive or made from a template.",
                "Reused content can lose monetisation for the whole channel.",
                "AI personas posing as human experts giving health, legal, finance or political advice are not allowed to "
                "monetise."]},
]


def guidance(today: Optional[datetime.date] = None) -> List[dict]:
    today = today or datetime.date.today()
    return [{**i, "due": (today - datetime.date.fromisoformat(i["checked"])).days > REVIEW_DAYS} for i in ITEMS]
