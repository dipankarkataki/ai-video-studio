"""A video released in parts must always say WHICH part it is - and never name the wrong one.

For an episode (a part of a long video published on its own, or a "next episode"), this module, with plain code and no AI:
  - puts "भाग N" on the title, so the thumbnail, the opening title card and the YouTube titles carry it;
  - adds a short spoken line when the narration doesn't say it (which part this is, and that the next one follows);
  - finds sentences that name the wrong part ("watch episode two" at the end of episode two), which stop approval.
Parts that are joined into one video are left alone: viewers watch one film.
"""
import re
from typing import List, Optional, Tuple

from app.studio import dialogue, storage

TITLE_MAX = 100
_CARD = ["", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ", "दस"]
_CARDINALS = {w: i for i, w in enumerate(_CARD) if w} | {"पांच": 5, "छः": 6}
_ORDINALS = {w: i for i, stem in enumerate((("पहल",), ("दूसर",), ("तीसर",), ("चौथ",), ("पाँचव", "पांचव"), ("छठ",), ("सातव",)), 1)
             for s in stem for w in (s + "ा", s + "े", s + "ी", s + "ाँ", s + "ें", s + "ां")}
_PART = r"(?:भाग|एपिसोड|पार्ट|[Ee]pisode|[Pp]art)"
_END = r"(?![\w\u0900-\u0963\u0971-\u097F])"          # not followed by a letter (a danda । may follow)
_START = r"(?<![\w\u0900-\u0963\u0971-\u097F])"
_AFTER = re.compile(_START + _PART + r"\s*[-:#]?\s*([0-9०-९]+|" + "|".join(_CARDINALS) + ")" + _END)
_BEFORE = re.compile(_START + "(" + "|".join(_ORDINALS) + r")\s+" + _PART + _END)
_TEASER = re.compile(r"देखिए|देखें|देखिये|अगले|अगला|इंतज़ार|इंतजार|आएगा|जानने के लिए")


def info(d: dict) -> Optional[Tuple[int, Optional[int]]]:
    """(this part's number, how many parts there are or None) - None when the video is not released in parts."""
    part = d.get("part_of")
    if part:
        try:
            series = storage.load(part["id"]).get("series") or {}
        except FileNotFoundError:
            return None
        return (part["k"], part["n"]) if series.get("publish_as") == "episodes" else None
    n = (d.get("episode") or {}).get("n", 0)
    return (n, None) if n > 1 else None


def title(d: dict, text: str) -> str:
    """`text` with this part's number, replacing any part number already in it."""
    at = info(d)
    if not at or not (text or "").strip():
        return text
    bits = [_BEFORE.sub("", _AFTER.sub("", b)).strip(" -–—:()[]") for b in text.split("|")]
    base = " | ".join(b for b in bits if b)
    label = f"भाग {at[0]}"
    return f"{base[:TITLE_MAX - len(label) - 3].rstrip()} | {label}" if base else label


def _numbers(sentence: str) -> List[int]:
    return [int(x) if x.isdigit() else _CARDINALS[x] for x in _AFTER.findall(sentence)] + \
        [_ORDINALS[x] for x in _BEFORE.findall(sentence)]


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[।.!?…])\s+|\n+", text or "") if s.strip()]


def wrong(d: dict) -> List[Tuple[int, str]]:
    """(scene id, sentence) for every spoken sentence that names a part it shouldn't."""
    at = info(d)
    if not at:
        return []
    k, n = at
    out = []
    for sc in (d.get("script") or {}).get("scenes", []):
        for s in _sentences(sc.get("narration_hi", "")):
            teaser = bool(_TEASER.search(s))
            for m in _numbers(s):
                if (m <= k and not teaser) or (m == k + 1 and (n is None or k < n)):
                    continue
                out.append((sc.get("id"), s))
                break
    return out


def problem(d: dict) -> str:
    """Why this video can't be approved yet ("" = it can)."""
    bad = wrong(d)
    if not bad:
        return ""
    k, n = info(d)
    scene, sentence = bad[0]
    return (f"Scene {scene} says “{sentence[:200]}” but this video is part {k}{f' of {n}' if n else ''}. "
            "Edit or delete that line, then approve.")


def apply(d: dict, script: dict, wpm: float) -> List[str]:
    """Put the part number on the title and, when the narration doesn't say it, in the voice-over. Returns what was added."""
    at = info(d)
    scenes = script.get("scenes") or []
    if not at or not scenes:
        return []
    k, n = at
    script["title_hi"] = title(d, script.get("title_hi", ""))
    say = lambda i: _CARD[i] if i < len(_CARD) else str(i)  # noqa: E731
    added = []

    def line(scene: dict, text: str, first: bool) -> None:
        beat = {"kind": "line", "speaker": dialogue.NARRATOR, "text_hi": text, "emotion": ""}
        beats = list(dialogue.beats_of(scene))
        scene["beats"] = [beat, *beats] if first else [*beats, beat]
        dialogue.sync(scene, wpm)
        added.append(text)

    if k > 1 and not any(k in _numbers(s) for sc in scenes[:2] for s in _sentences(sc.get("narration_hi", ""))):
        line(scenes[0], f"यह इस कहानी का भाग {say(k)} है।", True)
    if n and k < n and not any(k + 1 in _numbers(s) for s in _sentences(scenes[-1].get("narration_hi", ""))):
        line(scenes[-1], f"आगे की कहानी देखिए भाग {say(k + 1)} में।", False)
    return added
