"""Genre presets: one place that sets the mood of every step.

The TTS model speaks every word it is given (it can't take instructions), so pace and mood in the
voice come from: how the script is written (sentence length, punctuation, pauses), the voice chosen,
a small tempo change applied to the recording, and the pause between scenes.
"""
from typing import Dict, List, Optional

GENRES: Dict[str, dict] = {
    "devotional": {
        "label": "🙏 Devotional / Mythology", "fiction": False, "voice": "Sulafat",
        "wpm": 125, "tempo": 0.97, "pause": 0.9, "kb": 0.08, "fade": 0.6, "bed": 0.22,
        "script": "Reverent, warm and devotional storytelling of Hindu scriptures, deities and legends. Measured, "
                  "graceful sentences; let moments of wonder breathe with pauses (…). Respect all traditions; when "
                  "texts differ, say so ('पुराणों के अनुसार…'). End with a gentle, uplifting thought.",
        "visual": "Divine, luminous, richly coloured Indian devotional art: golden light, temples, soft glow, "
                  "intricate traditional details, majestic and serene.",
        "camera": "Slow, graceful moves: gentle push-ins on deities, slow reveals, calm pans.",
        "sound": "om drone, temple bells, warm pads, soft wind; peaceful and sacred.",
    },
    "educational": {
        "label": "📚 Educational / Explainer", "fiction": False, "voice": "Charon",
        "wpm": 145, "tempo": 1.0, "pause": 0.5, "kb": 0.12, "fade": 0.35, "bed": 0.14,
        "script": "Clear, curious, friendly explainer. Hook with a question, explain step by step with everyday "
                  "examples and analogies, recap at the end. Conversational, confident pace.",
        "visual": "Clean, bright, modern illustration or 3D explainer look; clear subjects, simple backgrounds.",
        "camera": "Steady, clear framing; moderate push-ins and pans that follow the explanation.",
        "sound": "light, positive pads; subtle ambience that fits each topic.",
    },
    "history": {
        "label": "🏛️ History / Documentary", "fiction": False, "voice": "Rasalgethi",
        "wpm": 135, "tempo": 0.98, "pause": 0.7, "kb": 0.1, "fade": 0.5, "bed": 0.18,
        "script": "Authoritative documentary narration. Set the scene with time and place, build the story "
                  "chronologically, add human detail, close with the event's legacy. Only verified facts.",
        "visual": "Cinematic, realistic historical scenes with period-accurate clothing and architecture, "
                  "muted film-like colours, dramatic natural light.",
        "camera": "Slow documentary moves: Ken Burns style pans across scenes, slow push-ins on key details.",
        "sound": "wind, distant ambience of the setting, low warm or tense pads depending on the moment.",
    },
    "horror": {
        "label": "👻 Horror", "fiction": True, "voice": "Algenib",
        "wpm": 124, "tempo": 1.0, "pause": 1.0, "kb": 0.07, "fade": 0.8, "bed": 0.32,
        "script": "A Hindi horror story told at night. OPEN INSIDE THE THREAT at 0:00 - a sudden real sound and a "
                  "danger the listener feels - never a slow, atmospheric build-up before the hook. After the hook: "
                  "short sentences, pauses written as '…', small eerie details and sounds, the second person "
                  "('आप') to pull the listener in; escalate on every beat-sheet turn, end on a chilling twist. "
                  "Creepy, not gory: no graphic violence or blood (YouTube-safe).",
        "visual": "Dark, eerie, cinematic horror look: low-key lighting, deep shadows, cold desaturated blue-green "
                  "tones, fog, moonlight, abandoned places; unsettling but not gory.",
        "camera": "Opening: quick, varied framings - the sound's source in close-up, POV, a frightened face, a reveal. "
                  "Later: slow creeping push-ins, off-centre framing, shapes half-hidden in shadow.",
        "sound": "dark drone, wind, heartbeat, clock ticks, night crickets; silence-heavy and tense.",
    },
    "mystery": {
        "label": "🕵️ Thriller / Mystery", "fiction": True, "voice": "Orus",
        "wpm": 135, "tempo": 0.98, "pause": 0.9, "kb": 0.1, "fade": 0.5, "bed": 0.26,
        "script": "Gripping mystery/thriller. Open with an intriguing question or crime, plant clues, raise the stakes "
                  "scene by scene, cliffhanger lines between scenes, satisfying reveal. Tight, punchy sentences.",
        "visual": "Moody neo-noir: high contrast, rain-wet streets, neon and lamp light, silhouettes, deep shadows.",
        "camera": "Tense slow push-ins, reveals from behind objects, close-ups on clues.",
        "sound": "tension pulse, clock ticks, rain, city hum, tense pads.",
    },
    "fantasy": {
        "label": "🐉 Fantasy / Adventure", "fiction": True, "voice": "Gacrux",
        "wpm": 135, "tempo": 0.98, "pause": 0.8, "kb": 0.12, "fade": 0.5, "bed": 0.25,
        "script": "Epic, wondrous fantasy adventure. Vivid world-building, a hero's journey, magic, mythical "
                  "creatures, rising action and a triumphant or bittersweet ending. Rich but easy-to-follow Hindi.",
        "visual": "Epic painterly fantasy art: magical glowing light, vast landscapes, castles and forests, rich "
                  "saturated colours, cinematic scale.",
        "camera": "Sweeping wide reveals, slow push-ins on magical moments, grand pans across landscapes.",
        "sound": "magical shimmer pads, wind, fire, ocean waves for journeys; adventurous mood.",
    },
    "scifi": {
        "label": "🚀 Sci-Fi", "fiction": True, "voice": "Iapetus",
        "wpm": 140, "tempo": 1.0, "pause": 0.7, "kb": 0.1, "fade": 0.45, "bed": 0.24,
        "script": "Imaginative science fiction: a big 'what if', futuristic technology, space or the future, a "
                  "human dilemma at its heart, thought-provoking ending.",
        "visual": "Sleek futuristic sci-fi: neon and cool blue light, spaceships, high-tech cities, vast space vistas.",
        "camera": "Smooth gliding moves, slow reveals of huge structures, steady push-ins on tech details.",
        "sound": "space hum, tense or wondrous pads, city hum for future cities.",
    },
    "comedy": {
        "label": "😂 Comedy", "fiction": True, "voice": "Puck",
        "wpm": 165, "tempo": 1.07, "pause": 0.35, "kb": 0.16, "fade": 0.2, "bed": 0.2,
        "script": "Fast-paced, family-friendly Hindi comedy. Relatable everyday situations, funny characters, "
                  "exaggeration, quick back-and-forth, setups and punchlines, a running gag, short snappy "
                  "sentences with '!' and '?' energy. Clean humour - no insults to religion, caste, gender or body.",
        "visual": "Bright, colourful, exaggerated cartoon style with expressive faces and funny poses, saturated colours.",
        "camera": "Snappy, energetic moves: quick zooms on reactions, bouncy framing.",
        "sound": "playful plucks, light warm pads, everyday ambience of the scene.",
    },
    "kids": {
        "label": "🧸 Kids story", "fiction": True, "voice": "Leda",
        "wpm": 120, "tempo": 0.97, "pause": 0.8, "kb": 0.1, "fade": 0.45, "bed": 0.2,
        "script": "Gentle, cheerful children's story (ages 4-10). Very simple Hindi words, short sentences, cute "
                  "animal or child characters, repetition kids enjoy, friendly sounds, a clear moral at the end "
                  "('इस कहानी से हमें सीख मिलती है…'). Nothing scary, violent or sad without a happy resolution.",
        "visual": "Soft, cute, colourful storybook / 3D animated style for kids, rounded friendly characters, "
                  "bright cheerful lighting.",
        "camera": "Gentle, bouncy, playful moves; clear and simple framing.",
        "sound": "playful plucks, warm pads, birds-like night crickets for night scenes, soft wind.",
    },
    "motivational": {
        "label": "🔥 Motivational", "fiction": False, "voice": "Alnilam",
        "wpm": 140, "tempo": 1.0, "pause": 0.7, "kb": 0.13, "fade": 0.4, "bed": 0.26,
        "script": "Powerful, emotional motivational speech. Start with a struggle the viewer feels, build intensity, "
                  "short punchy lines, repetition for impact, end with a strong call to action. Only real, "
                  "verified quotes and stories.",
        "visual": "Cinematic, inspiring imagery: sunrise, mountains, athletes, determined people, warm golden light.",
        "camera": "Rising, building moves: slow push-ins that speed up toward the climax, uplifting reveals.",
        "sound": "warm pads building in intensity, heartbeat for tension, wind on mountain tops.",
    },
    "drama": {
        # the format behind today's hit "AI dramas" / micro-dramas, in Hindi: emotion, twists and cliffhangers.
        # YouTube-safe: romance and tension are implied, never explicit; no sexual content.
        "label": "💔 Drama / Romance", "fiction": True, "voice": "Kore",
        "wpm": 140, "tempo": 1.0, "pause": 0.6, "kb": 0.12, "fade": 0.35, "bed": 0.16,
        "script": "Gripping Hindi drama in the style of hit micro-dramas: love, family secrets, betrayal, revenge, "
                  "hidden identities and dramatic reversals (the humiliated one rises; the truth comes out at the "
                  "wedding). Dialogue-led: the characters speak in short, sharp, emotional lines; the narrator only "
                  "bridges. A twist or confrontation in every scene, and end on a cliffhanger. Strong, clear "
                  "emotions (anger, longing, shock, triumph). Romance and attraction are implied with looks and "
                  "words - never explicit, nothing sexual, YouTube-safe for a general audience.",
        "visual": "Photoreal cinematic drama: beautiful, expressive young Indian characters, glamorous modern homes, "
                  "weddings, offices and city nights, rich warm colour grading, shallow depth of field, perfect "
                  "consistent faces and wardrobe.",
        "camera": "Close-ups on faces and eyes, over-the-shoulder confrontations, slow push-ins on reactions, "
                  "dramatic reveals.",
        "sound": "emotional strings, piano, tense pulses before reveals, soft rain or city night ambience.",
    },
}

DEFAULT_GENRE = "devotional"
MAX_MIX = 3   # a main genre + up to two mixed in (more just muddies the tone)

# A video can mix genres, stored as one id: "horror+mystery". The FIRST is the main genre - it sets pace,
# narrator, research default and timings; the others are blended into the tone, visuals, camera and sounds.


def parse(genre: str) -> List[str]:
    """Known genre ids in a (possibly mixed) id, main first, no repeats."""
    out: List[str] = []
    for x in str(genre or "").split("+"):
        x = x.strip()
        if x in GENRES and x not in out:
            out.append(x)
    return out[:MAX_MIX]


def normalize(genre: str) -> Optional[str]:
    """The tidy mixed id, or None if it names no known genre."""
    ids = parse(genre)
    return "+".join(ids) if ids else None


def is_valid(genre: str) -> bool:
    return bool(parse(genre)) and all(x.strip() in GENRES for x in str(genre).split("+"))


def main(genre: str) -> str:
    ids = parse(genre)
    return ids[0] if ids else DEFAULT_GENRE


def has(genre: str, gid: str) -> bool:
    return gid in parse(genre)


def _about(gid: str) -> str:
    """One-sentence description of a genre (the first sentence of its script guide), in the current video's language."""
    from app.core import language
    about = GENRES[gid]["script"].split(".")[0] + "."
    return english_guide(about) if language.is_english() else about


def get(genre: str) -> dict:
    ids = parse(genre) or [DEFAULT_GENRE]
    g = dict(GENRES[ids[0]])
    g["id"] = "+".join(ids)
    g["about"] = " + ".join(_about(x) for x in ids)
    if len(ids) > 1:
        others = [GENRES[x] for x in ids[1:]]
        g["label"] = " + ".join([g["label"]] + [o["label"] for o in others])
        names = " + ".join(GENRES[x]["label"].split(" ", 1)[-1] for x in ids)
        for k in ("script", "visual", "camera", "sound"):
            g[k] = (f"A blend of {names}. Main: {g[k]} " if k == "script" else f"{g[k]} ") + " ".join(
                f"Also bring in {GENRES[x]['label'].split(' ', 1)[-1]}: {GENRES[x][k]}" for x in ids[1:])
        g["mix"] = ids
    from app.core import language
    if language.is_english():                 # EN: the same guide, for a video told in English
        g["script"] = english_guide(g["script"])            # (the "about" line is already English: _about)
    return g


_ENGLISH_GUIDE = (("A Hindi horror story", "A horror story"), ("Rich but easy-to-follow Hindi.", "Rich but easy-to-follow English."),
                  ("family-friendly Hindi comedy", "family-friendly comedy"), ("Very simple Hindi words", "Very simple English words"),
                  ("Gripping Hindi drama", "Gripping drama"), ("('पुराणों के अनुसार…')", "('According to the Puranas…')"),
                  ("('आप')", "('you')"), ("('इस कहानी से हमें सीख मिलती है…')", "('And so this story teaches us…')"))


def english_guide(text: str) -> str:
    """A genre's writing guide for an English video (it names Hindi in a few genres)."""
    for old, new in _ENGLISH_GUIDE:
        text = text.replace(old, new)
    return text


def default_voice(genre: str) -> str:
    m = main(genre)
    try:
        from app.ai import voices
        return voices.best_for(m) or GENRES[m]["voice"]
    except Exception:  # noqa: BLE001
        return GENRES[m]["voice"]


def public() -> list:
    """For the UI: id, label, fiction flag, default voice, words-per-minute, short description."""
    return [{"id": k, "label": v["label"], "fiction": v["fiction"], "voice": default_voice(k), "wpm": v["wpm"],
             "about": _about(k)} for k, v in GENRES.items()]
