"""Which transition joins two scenes, and which atmosphere layers a scene gets. Free word rules on the approved script (no AI call).

Transitions never change a scene's length, so voice, subtitles and checks stay in step:
  dissolve  the ordinary join: the last picture of the scene before melts into the new one
  black     fade out and in through black: the opening hook, a jump in time, the last scene
  white     fade through white: a flashback, a dream, a divine moment (never two in a row)
Atmosphere is at most two quiet layers: a vignette (dark corners) and film grain."""
import re
from typing import List

from app.core import language

NAMES = {"dissolve": "cross dissolve", "black": "fade through black", "white": "fade through white"}
LAYERS = {"vignette": "vignette", "grain": "film grain"}

_FLASHBACK_HI = ("साल पहले", "सालों पहले", "वर्ष पहले", "बरसों पहले", "बरस पहले", "सदियों पहले", "सपने में")
_FLASHBACK_EN = r"\b(flashback|dream sequence|in a dream|childhood memory|memory of)\b"
_DIVINE_EN = r"\b(divine (light|vision|apparition|revelation)|celestial (light|vision|realm)|heavenly (light|realm))\b"
# a jump in time, said at the start of the scene's narration
_TIME_JUMP_HI = ("अगली सुबह", "अगले दिन", "अगली रात", "के बाद", "महीने बीत", "महीने गुज़र", "साल बीत", "दिन बीत", "फिर एक", "दूसरी रात",
                 "तीसरी रात", "चौथी रात", "कुछ दिन बाद")
# EN: the same cues in an English narration (matched in lower case)
_FLASHBACK_SAID_EN = ("years ago", "years earlier", "years before", "centuries ago", "long ago", "in a dream",
                      "she dreamed", "he dreamed", "she remembered", "he remembered")
_TIME_JUMP_SAID_EN = ("the next morning", "the next day", "the next night", "the following", "days later", "weeks later",
                      "months later", "years later", "a week later", "a month later", "the second night",
                      "the third night", "by morning", "a few days later")
_DARK_EN = r"\b(horror|eerie|haunted|ghost|corpse|sinister|ominous|terrifying|creepy)\b"
_DARK_GENRES = ("horror", "mystery")
_OPENING = 60          # characters of narration in which a time cue counts as how the scene begins


def _opening(sc: dict) -> str:
    text = (sc.get("narration_hi") or "")[:_OPENING]
    return text.lower() if language.is_english() else text


def _flashback_words() -> tuple:
    return _FLASHBACK_SAID_EN if language.is_english() else _FLASHBACK_HI


def _time_jump_words() -> tuple:
    return _TIME_JUMP_SAID_EN if language.is_english() else _TIME_JUMP_HI


def is_flashback(sc: dict) -> bool:
    return any(w in _opening(sc) for w in _flashback_words()) or bool(re.search(_FLASHBACK_EN, sc.get("visual_en") or "", re.I))


def transitions(scenes: List[dict]) -> List[str]:
    """One entry per boundary: entry i joins scene i to scene i+1."""
    out: List[str] = []
    for i in range(len(scenes) - 1):
        nxt = scenes[i + 1]
        if i == 0:
            kind = "black"          # the hook ends on a beat; with a cold open the intro plays right here
        elif is_flashback(nxt) or re.search(_DIVINE_EN, nxt.get("visual_en") or "", re.I):
            kind = "dissolve" if out[-1] == "white" else "white"
        elif i == len(scenes) - 2 or any(w in _opening(nxt) for w in _time_jump_words()):
            kind = "black"
        else:
            kind = "dissolve"
        out.append(kind)
    return out


def atmosphere(sc: dict, genre: str) -> List[str]:
    out = []
    if genre in _DARK_GENRES or re.search(_DARK_EN, sc.get("visual_en") or "", re.I):
        out.append("vignette")
    if genre == "history" or is_flashback(sc):
        out.append("grain")
    return out
