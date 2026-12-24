"""Two choices a video is made with: who tells the story, and whether it is shot like a film.

settings["voices"]  "characters" = no narrator, every line is spoken by someone in the story. Missing = with a narrator.
settings["look"]    "cinematic"  = staged, covered and graded like a shot film. Missing = as before (older videos).

The rules travel with the channel brief, so the script writer, the shot planner and the checker all read them; the
picture prompt and the finishing filters read the settings directly. No AI call of its own.
"""
from typing import List

CHARACTERS = "characters"
CINEMATIC = "cinematic"

NO_NARRATOR_NOTE = """THIS VIDEO HAS NO NARRATOR. This overrides every rule about a narrator.
- Every "line" beat is spoken by a CHARACTER (their id), as they would say it in that moment, to someone or to
  themselves. Never use speaker 'narrator' - not for the hook, a transition, or the closing call to like or subscribe.
- Show what happens through action, faces, places and sound effects (visual_en and sfx beats). A character never
  describes what the viewer can see, and never recaps for the audience.
- Write real speech: short, interrupted, specific to who is talking. Silence and a sound can carry a moment.
- People mostly state, order, warn, accuse or react. They do not interview each other to carry the plot.
- The viewer must follow the story from what people say and do alone, so give names and stakes naturally in dialogue."""

FILM_NOTE = """SHOOT IT LIKE A LIVE-ACTION FILM, not a slideshow of portraits.
- Nobody looks into the lens. Eyes are on the other person, on what they are doing, or off-screen.
- Catch people in the middle of doing something (pouring, searching, turning, stepping back), never standing posed.
- Cover a conversation as an editor needs it: over the listener's shoulder, the reverse, a close reaction, a two-shot,
  an insert of hands or the object in question. Vary wide, medium and close; never two single portraits in a row.
- Light comes from what is in the scene (window, lamp, overcast sky), soft in contrast and muted in colour, with
  ordinary imperfections: no glossy wet sheen on everything, no teal-and-orange, no heroic glow.
- motion_prompt: what the person does and how they react, as in a real take, with at most a small handheld drift.
  Not a push-in on every shot, and never a turn towards the camera."""

# the characters' voices are recorded separately, so mouths are not held on screen while they speak
NO_LIP_SYNC_NOTE = """While a line is spoken, show the person listening, an over-the-shoulder from behind the speaker, their
hands or the room. Do not hold on a face with a moving or open mouth: the voices are recorded separately."""

# talking shots: the speaker's face is what gets animated to the words, so it has to be on screen
TALKING_NOTE = """Some lines are lip-synced. When a character speaks an important line, show that character ALONE in the
shot, usually waist-up with the room and what they are doing around them (a close-up only for the one or two biggest
moments), face visible from the front or three-quarters, nothing covering the mouth, and list only them in
people_in_frame. The camera holds still: no push-in. Listeners, hands and the room get their own shots between lines."""

PICTURE_LINE = ("A single frame from a film, not a posed portrait: caught in the middle of an action, eyes on the other "
                "person or off-screen and never into the camera; light from sources in the scene, soft contrast and muted "
                "colour, real textures with no gloss or over-sharpening.")


def _settings(d: dict) -> dict:
    return (d or {}).get("settings") or {}


def no_narrator(d: dict) -> bool:
    return _settings(d).get("voices") == CHARACTERS


def cinematic(d: dict) -> bool:
    return _settings(d).get("look") == CINEMATIC


DRAWN = {"animated_3d", "cartoon_2d", "painted_anime", "anime", "watercolour", "devotional_art"}


def graded(d: dict) -> bool:
    """Shot like a film with photographic pictures: only these get the muted colour and the film grade."""
    return cinematic(d) and _settings(d).get("art_style") not in DRAWN


def picture_line(d: dict) -> str:
    return PICTURE_LINE if graded(d) else PICTURE_LINE.replace(", soft contrast and muted colour, real textures with "
                                                               "no gloss or over-sharpening", "")


def notes(d: dict) -> str:
    """What every AI step is told about these choices ('' for a video made without them)."""
    out: List[str] = []
    if no_narrator(d):
        out.append(NO_NARRATOR_NOTE)
    if cinematic(d):
        out.append(FILM_NOTE if graded(d) else FILM_NOTE.replace(", soft in contrast and muted in colour", ""))
        if no_narrator(d):
            from app.studio import prefs
            out.append(TALKING_NOTE if prefs.value("TALKING_SHOTS") else NO_LIP_SYNC_NOTE)
    return "\n\n".join(out)


def narrator_lines(script: dict) -> int:
    """How many lines a narrator still speaks."""
    from app.studio import dialogue
    return sum(1 for sc in script.get("scenes", []) for b in dialogue.beats_of(sc)
               if b.get("kind") == "line" and b.get("speaker") == dialogue.NARRATOR)
