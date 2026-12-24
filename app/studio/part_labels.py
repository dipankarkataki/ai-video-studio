"""A video released in parts must always say WHICH part it is - and never name the wrong one.

For an episode (a part of a long video published on its own, or a "next episode"), this module, with plain code and no AI:
  - names an episode the way a web series does, from your topic: "Series | एपिसोड 2: Episode name";
  - puts "भाग N" on the title, so the thumbnail, the opening title card and the YouTube titles carry it. Where your
    topic names an episode ("Episode 2"), that is kept too: "एपिसोड 2 • भाग 1";
  - adds a short closing line when the narration doesn't say the next part follows. No opening "this is part N" line is
    added: viewers leave at it, the check asks for it to be removed, and putting it back made rewrites go round;
  - finds sentences that name the wrong part ("watch episode two" at the end of episode two), which stop approval.
Parts that are joined into one video are left alone: viewers watch one film.
"""
import re
from typing import List, Optional, Tuple

from app.core import language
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
_NEXT = re.compile(r"अगले (भाग|एपिसोड|वीडियो)|अगली कड़ी")
_TEASER = re.compile(r"देखिए|देखें|देखिये|अगले|अगला|इंतज़ार|इंतजार|आएगा|जानने के लिए")

# EN: the same checks for a video told in English ("watch part three", "the second episode", "in the next part")
_CARD_EN = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
_CARDINALS_EN = {w: i for i, w in enumerate(_CARD_EN) if w}
_ORDINALS_EN = {w: i for i, w in enumerate(("first", "second", "third", "fourth", "fifth", "sixth", "seventh"), 1)}
_PART_EN = r"(?:[Pp]art|[Ee]pisode|PART|EPISODE)"
_AFTER_EN = re.compile(r"(?<![\w])" + _PART_EN + r"\s*[-:#]?\s*([0-9]+|" + "|".join(_CARDINALS_EN) + r")(?![\w])", re.I)
_BEFORE_EN = re.compile(r"(?<![\w])(" + "|".join(_ORDINALS_EN) + r")\s+" + _PART_EN + r"(?![\w])", re.I)
_NEXT_EN = re.compile(r"\bnext (part|episode|video)\b|\bto be continued\b", re.I)
_TEASER_EN = re.compile(r"\b(watch|next|coming|stay tuned|find out|wait|continues)\b", re.I)


def _words() -> tuple:
    """(part, episode) as written on titles in the current video's language."""
    return ("Part", "Episode") if language.is_english() else ("भाग", "एपिसोड")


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


_EPISODE = re.compile(r"(?:एपिसोड|[Ee]pisode|EPISODE)\s*[-:#]?\s*([0-9०-९]+)")


def _topic(d: dict) -> str:
    """Your topic. A part of a long video takes it from the whole video when that one names the episode."""
    topic = d.get("topic") or ""
    part = d.get("part_of")
    if part:
        try:
            whole = storage.load(part["id"]).get("topic") or ""
            topic = whole if _EPISODE.search(whole) else topic
        except FileNotFoundError:
            pass
    return topic


def episode_number(d: dict) -> Optional[int]:
    """The episode your topic names, or None."""
    found = _EPISODE.search(_topic(d))
    return int(found.group(1)) if found else None


def named(d: dict, text: str = "") -> Optional[str]:
    """The web-series name, "Series | एपिसोड N: Name", or None when the topic isn't written as "Series - Episode N".
    A topic without an episode name takes it from `text` (the script's own title)."""
    topic = _topic(d)
    found = _EPISODE.search(topic)
    if not found:
        return None
    before = topic[:found.start()].rstrip()
    series = before.rstrip(" -–—:|(")
    if series == before or not series or len(series) > 60:        # "make episode 2 about..." is not a series name
        return None
    after = topic[found.end():].strip()
    name = re.split(r"[(|]| [-–—] ", after.lstrip(" :-–—"))[0].strip() if after[:1] in (":", "-", "–", "—") else ""
    if not name:
        bits = [_BEFORE.sub("", _AFTER.sub("", b)).strip(" -–—:()[]•·") for b in (text or "").split("|")]
        name = next((b for b in bits if b and b != series), "")
    if not name:
        return None
    part = d.get("part_of") and info(d)
    part_w, ep_w = _words()
    tail = f" • {part_w} {part[0]}" if part else ""
    return f"{series} | {ep_w} {found.group(1)}: {name}"[:TITLE_MAX - len(tail)].rstrip() + tail


def title(d: dict, text: str) -> str:
    """`text` with its episode and part numbers, replacing any already in it."""
    at, ep = info(d), episode_number(d)
    if not (at or ep) or not (text or "").strip():
        return text
    part_w, ep_w = _words()
    if ep and re.search(rf"{ep_w} {ep}:", text):                   # already named like a web series
        label = f"{part_w} {at[0]}" if at and d.get("part_of") else ""
        return text if not label or label in text else f"{text[:TITLE_MAX - len(label) - 3].rstrip()} • {label}"
    after, before = (_AFTER_EN, _BEFORE_EN) if language.is_english() else (_AFTER, _BEFORE)
    bits = [before.sub("", after.sub("", b)).strip(" -–—:()[]•·") for b in text.split("|")]
    base = " | ".join(b for b in bits if b)
    labels = [f"{ep_w} {ep}"] if ep else []
    if at and (d.get("part_of") or at[0] != ep):
        labels.append(f"{part_w} {at[0]}")
    label = " • ".join(labels)
    return f"{base[:TITLE_MAX - len(label) - 3].rstrip()} | {label}" if base else label


def _numbers(sentence: str) -> List[int]:
    if language.is_english():
        return [int(x) if x.isdigit() else _CARDINALS_EN[x.lower()] for x in _AFTER_EN.findall(sentence)] + \
            [_ORDINALS_EN[x.lower()] for x in _BEFORE_EN.findall(sentence)]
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
    ep = episode_number(d)
    out = []
    for sc in (d.get("script") or {}).get("scenes", []):
        for s in _sentences(sc.get("narration_hi", "")):
            teaser = bool((_TEASER_EN if language.is_english() else _TEASER).search(s))
            said = _EPISODE.sub(lambda m: "" if int(m.group(1)) == ep else m.group(0), s)     # the true episode
            for m in _numbers(said):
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
    if scenes:
        script["title_hi"] = named(d, script.get("title_hi", "")) or title(d, script.get("title_hi", ""))
    if not at or not scenes:
        return []
    k, n = at
    english = language.is_english()
    card = _CARD_EN if english else _CARD
    say = lambda i: card[i] if i < len(card) else str(i)  # noqa: E731
    added = []

    ending = scenes[-1].get("narration_hi", "")
    if n and k < n and not (_NEXT_EN if english else _NEXT).search(ending) \
            and not any(k + 1 in _numbers(s) for s in _sentences(ending)):
        text = f"The story continues in part {say(k + 1)}." if english else f"आगे की कहानी देखिए भाग {say(k + 1)} में।"
        beat = {"kind": "line", "speaker": dialogue.NARRATOR, "text_hi": text, "emotion": ""}
        scenes[-1]["beats"] = [*dialogue.beats_of(scenes[-1]), beat]
        dialogue.sync(scenes[-1], wpm)
        added.append(text)
    return added
