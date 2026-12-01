"""The Strategist: BHIM studies the request BEFORE anything is produced, like a channel's head of content would.

From a topic (or the creator's own script) it works out what the viewer actually wants, the promise of the video,
the best angle, genre and length, three hook options, a retention structure (where to re-hook, where the payoff
lands), title ideas built for clicks without being misleading, a thumbnail concept and the narrator's style.
Everything later (research, script, pictures, title, thumbnail) follows this plan. One main-model call per video.
"""
import json
from typing import Optional

from app.ai import english
from app.studio import genres, policy, guidelines

HOOK_TYPES = ["question", "shocking_fact", "mystery", "cold_open", "stakes", "contradiction", "promise"]

SCHEMA = {"type": "object", "properties": {
    "viewer_intent": {"type": "string", "description": "What the person who clicks really wants to feel or learn."},
    "promise": {"type": "string", "description": "The one promise the video makes in its first seconds and keeps."},
    "angle": {"type": "string", "description": "The fresh angle that makes this video different from the rest."},
    "audience": {"type": "string"},
    "genre": {"type": "string", "description": "Main genre id from the list."},
    "genre_mix": {"type": "array", "items": {"type": "string"}, "description": "0-2 extra genre ids to blend in."},
    "genre_why": {"type": "string"},
    "minutes": {"type": "number", "description": "Best length for this topic and audience."},
    "minutes_why": {"type": "string"},
    "research": {"type": "boolean", "description": "true if facts must be checked on the web first."},
    "hooks": {"type": "array", "items": {"type": "object", "properties": {
        "type": {"type": "string", "enum": HOOK_TYPES},
        "idea": {"type": "string", "description": "What the first 5-10 seconds say/show (English)."},
        "first_line_hi": {"type": "string", "description": "The opening line in Hindi, as spoken."},
        "first_line_hinglish": {"type": "string", "description": "The same line in Hinglish (Roman letters)."}},
        "required": ["type", "idea", "first_line_hi", "first_line_hinglish"]}},
    "best_hook": {"type": "integer", "description": "Index of the strongest hook."},
    "structure": {"type": "array", "items": {"type": "object", "properties": {
        "at_percent": {"type": "integer"},
        "beat": {"type": "string", "description": "What happens here (hook, setup, open loop, re-hook, twist, payoff, teaser)."},
        "purpose": {"type": "string", "description": "Why it keeps the viewer watching."}},
        "required": ["at_percent", "beat", "purpose"]}},
    "open_loops": {"type": "array", "items": {"type": "string"},
                   "description": "Questions planted early and answered late, to keep people watching."},
    "titles": {"type": "array", "items": {"type": "object", "properties": {
        "title_hi": {"type": "string"}, "title_hinglish": {"type": "string", "description": "Same title in Roman letters"},
        "why": {"type": "string"}}, "required": ["title_hi", "title_hinglish", "why"]}},
    "thumbnail": {"type": "string", "description": "Thumbnail concept: one subject, one emotion, one contrast (English)."},
    "narration": {"type": "string", "description": "Narrator persona, pace and energy that suit this video."},
    "narrator_gender": {"type": "string", "enum": ["male", "female", "any"],
                        "description": "The narrator voice that will hold THIS audience best."},
    "visual_rules": {"type": "string", "description": "Look and setting rules that keep the pictures believable and consistent."},
    "avoid": {"type": "array", "items": {"type": "string"}, "description": "What would lose viewers or break trust."},
    "next_video": {"type": "string", "description": "A follow-up video idea to tease at the end."},
    "story_mode": {"type": "string", "enum": list(policy.MODES)},
    "safety": policy.SAFETY_SCHEMA,
}, "required": ["story_mode", "safety", "viewer_intent", "promise", "angle", "audience", "genre", "genre_mix", "genre_why", "minutes",
                "minutes_why", "research", "hooks", "best_hook", "structure", "open_loops", "titles", "thumbnail",
                "narration", "narrator_gender", "visual_rules", "avoid", "next_video"]}

SYSTEM = """You are the head of content of a fast-growing Hindi YouTube channel. Before a video is made you study
the request and decide how to make it a video people click, watch to the end and want more of.

Think like the best YouTube strategists:
- Attention is everything. The first 5-10 seconds decide if people stay: no greetings, no channel intro, no
  "आज हम बात करेंगे" - open with the most intriguing moment, question or fact.
- Every 45-90 seconds give a new reason to keep watching (a re-hook, a reveal, a twist, a question).
- Plant open loops early and pay them off late. Keep the promise of the title and thumbnail - never mislead.
- Pace beats length: the right length is the shortest that fully delivers the promise.
- Titles: specific, emotional, curiosity-driving, under 60 characters, in natural Hindi (Devanagari; a well-known
  English word in Latin script is fine). Thumbnails: one face or subject, one strong emotion, one contrast.
- Stories: characters the viewer cares about, stakes, tension that rises, a satisfying or chilling payoff.
  Facts: surprising and verifiable, explained simply, each point building to the next.
- Respect the creator's choices (genre, length, notes) unless they are clearly wrong for the goal - then say why.
Use the channel's brief and the lessons learned from its past videos when given.

Decide the story type: scripture (devotional / mythology - fact-checked), inspired (a real incident: ~60% real,
~40% dramatised, private names changed), fiction (100% original) or factual (explainer). Then judge safety honestly
with the hard rule's two tiers: 'refuse' ONLY for Tier 1 (NEVER) topics; for a Tier 2 (TAKE CARE) topic use 'adjust'
and say exactly how to make the video well and safely - never refuse a topic just because it is sensitive."""


def system() -> str:
    """The head of content's instructions as they are now (built-in or amended), the language rule and the hard rule."""
    return guidelines.get("strategy.head_of_content") + "\n\n" + english.rule() + "\n\n" + policy.safety_rule()


def plan(topic: str, duration_min: Optional[float] = None, genre: str = "", notes: str = "", channel_brief: str = "",
         own_script: str = "", auto_genre: bool = False) -> dict:
    from app.ai import llm
    catalogue = "\n".join(f"- {g['id']}: {g['label']} - {g['about']}" for g in genres.public())
    user = ((channel_brief + "\n\n") if channel_brief else "") + (
        f"REQUEST / TOPIC: {topic}\n"
        + (f"Creator's notes: {notes}\n" if notes else "")
        + (f"Creator chose genre: {genres.get(genre)['label']} ({genre})\n" if genre and not auto_genre
           else "Genre: choose the best one.\n")
        + (f"Creator chose length: {duration_min} min\n" if duration_min else "Length: recommend one.\n")
        + (f"\nTHE CREATOR'S OWN SCRIPT (their words are kept; plan hooks, titles and structure around it):\n"
           f"{own_script[:6000]}\n" if own_script else "")
        + f"\nGenre ids you can use:\n{catalogue}\n")
    r = llm._json(system(), user, SCHEMA, effort="medium", max_tokens=16000)
    g = r.get("genre") if genres.is_valid(r.get("genre") or "") else (genre or genres.DEFAULT_GENRE)
    mix = [m for m in r.get("genre_mix") or [] if genres.is_valid(m) and m != g][:2]
    r["genre_id"] = genres.normalize("+".join([g, *mix])) or g
    r["best_hook"] = min(max(0, int(r.get("best_hook") or 0)), max(0, len(r.get("hooks") or []) - 1))
    r["minutes"] = round(min(120.0, max(0.5, float(r.get("minutes") or duration_min or 3))), 1)
    if r.get("story_mode") not in policy.MODES:
        r["story_mode"] = policy.default_mode(r["genre_id"])
    from app.ai import voices          # the best Hindi voice for this genre and narrator
    gender = r.get("narrator_gender") if r.get("narrator_gender") in ("male", "female") else None
    r["voice"] = voices.best_for(r["genre_id"], gender) or genres.default_voice(r["genre_id"])
    return r


def for_prompt(brief: Optional[dict]) -> str:
    """The plan as a compact block for the script writer, shot planner and YouTube kit."""
    if not brief:
        return ""
    hooks = brief.get("hooks") or []
    hook = hooks[brief.get("best_hook", 0)] if hooks else {}
    keep = {
        "viewer_intent": brief.get("viewer_intent"), "promise": brief.get("promise"), "angle": brief.get("angle"),
        "hook": hook, "structure": brief.get("structure"), "open_loops": brief.get("open_loops"),
        "narration": brief.get("narration"), "visual_rules": brief.get("visual_rules"), "avoid": brief.get("avoid"),
        "next_video_to_tease": brief.get("next_video"),
    }
    return "THE CONTENT PLAN (from the head of content - follow it):\n" + json.dumps(keep, ensure_ascii=False, indent=1)
