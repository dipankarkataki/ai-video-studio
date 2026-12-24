"""Scenes as a sequence of BEATS: narrator lines, character lines (each character has their own voice) and sound
effects at exact moments. The narrator tells the story, hands over to a character for their dialogue, and takes
over again. A scene without beats is the old format: the narrator reads narration_hi.

beat = {"kind": "line", "speaker": "narrator" | <character id>, "text_hi": "...", "emotion": "" | EMOTIONS}
     | {"kind": "sfx", "sound_en": "close thunder crack", "volume": 0.3-1.0, "pause": seconds}
       pause = how long the sound plays on its own before the next line (0 = it plays under the next line)
"""
import json
import re
from typing import Dict, List
from app.core import language
from app.studio import guidelines

NARRATOR = "narrator"

# Delivery tags the TTS model performs without reading them aloud, and that change the delivery reliably
# (tested live: shouting/angry/sad/calm/sarcastic were ignored or came out wrong, so they are not offered).
EMOTIONS = ["whispering", "laughs", "sighs", "gasps", "crying", "excited", "scared", "nervous", "menacing",
            "mysterious", "urgent", "tired", "cheerful", "serious", "determined", "gentle"]

# The narrator stays the same storyteller: only gentle delivery changes (heavy ones are for characters).
NARRATOR_EMOTIONS = ["whispering", "mysterious", "urgent", "gentle", "sighs", "gasps"]

GAP_SAME = 0.15      # seconds between two lines of the same speaker
GAP_CHANGE = 0.3     # … when the speaker changes (a natural hand-over)

# The acoustic space of a scene. Characters are IN the scene, so their lines get its reverb; the narrator stays
# dry (the storyteller is outside the story) - the usual film/audio-drama convention.
SPACES = {
    "none": "",
    "outdoor": "aecho=0.9:0.7:18:0.08",
    "small_room": "aecho=0.85:0.6:22|41:0.16|0.09",
    "hall": "aecho=0.85:0.65:55|95|140:0.22|0.14|0.08",
    "temple": "aecho=0.85:0.7:70|130|210:0.26|0.17|0.10",
    "cave": "aecho=0.85:0.75:90|170|260|360:0.30|0.21|0.13|0.07",
}


def beats_of(sc: dict) -> List[dict]:
    """The scene's beats (old scenes → a single narrator line)."""
    if sc.get("beats"):
        return sc["beats"]
    return [{"kind": "line", "speaker": NARRATOR, "text_hi": sc.get("narration_hi", ""), "emotion": ""}]


def lines(sc: dict) -> List[dict]:
    return [b for b in beats_of(sc) if b["kind"] == "line"]


def clean(beats: List[dict], char_ids: List[str]) -> List[dict]:
    """Validate beats from the AI or the editor. Unknown speakers become the narrator."""
    out = []
    for b in beats or []:
        kind = b.get("kind") or ("sfx" if b.get("sound_en") else "line")
        if kind == "sfx":
            s = str(b.get("sound_en") or "").strip()[:200]
            if s:
                out.append({"kind": "sfx", "sound_en": s,
                            "volume": max(0.1, min(1.0, float(b.get("volume") or 0.7))),
                            "pause": max(0.0, min(4.0, float(b.get("pause") or 0)))})
        else:
            # a last guard: studio notes ⟦..⟧ / [..] / {..} are never spoken
            t = re.sub(r"\s{2,}", " ", re.sub(r"⟦.*?⟧|\[[^\[\]]*\]|\{[^{}]*\}", " ", str(b.get("text_hi") or ""))).strip()
            if t:
                sp = b.get("speaker") if b.get("speaker") in char_ids else NARRATOR
                allowed = NARRATOR_EMOTIONS if sp == NARRATOR else EMOTIONS
                em = b.get("emotion") if b.get("emotion") in allowed else ""
                out.append({"kind": "line", "speaker": sp, "text_hi": t[:3000], "emotion": em})
    return out


def sync(sc: dict, wpm: float = 140) -> dict:
    """Keep narration_hi (all spoken text, used for planning, subtitles fallback and search) and the estimate
    in step with the beats."""
    if sc.get("beats"):
        sc["narration_hi"] = " ".join(b["text_hi"] for b in sc["beats"] if b["kind"] == "line")
        pauses = sum(b.get("pause", 0) for b in sc["beats"] if b["kind"] == "sfx")
        sc["est_seconds"] = round(len(sc["narration_hi"].split()) / wpm * 60 + pauses, 1)
    return sc


def speakers(sc: dict) -> List[str]:
    return list(dict.fromkeys(b["speaker"] for b in lines(sc)))


def scenes_with(script: dict, speaker: str) -> List[int]:
    return [sc["id"] for sc in script.get("scenes", []) if speaker in speakers(sc)]


def voice_for(d: dict, speaker: str) -> str:
    narrator = d["settings"].get("voice") or "Kore"
    if speaker == NARRATOR:
        return narrator
    c = next((c for c in (d.get("script") or {}).get("characters", []) if c["id"] == speaker), None)
    return (c or {}).get("voice") or narrator


def tts_text(b: dict, spoken: str) -> str:
    """The delivery tag goes inline in front of the line (the model performs it, it is not read aloud)."""
    return f"[{b['emotion']}] {spoken}" if b.get("emotion") in EMOTIONS else spoken


def transcript(sc: dict, names: Dict[str, str]) -> str:
    """Readable version for markdown files: 'कथावाचक: …', '🔊 thunder', 'रावण (menacing): …'."""
    out = []
    for b in beats_of(sc):
        if b["kind"] == "sfx":
            out.append(f"🔊 [{b['sound_en']}]")
        else:
            who = "कथावाचक" if b["speaker"] == NARRATOR else names.get(b["speaker"], b["speaker"])
            how = f" ({b['emotion']})" if b.get("emotion") else ""
            out.append(f"**{who}**{how}: {b['text_hi']}")
    return "\n\n".join(out)


# ================================================================ voice casting

CASTING_SYSTEM = (
    "You are a casting director for a Hindi audio drama. Pick the best voice for each character from the "
        "catalogue: match gender, age (a child → the youngest, brightest voice; an old sage → an older, deeper "
        "voice; a villain → a deep, textured voice…), personality and the genre's mood. Every character must sound "
        "clearly different from the narrator and from each other. Use only ids from the catalogue.")



def cast(script: dict, genre: str, narrator_voice: str, only_missing: bool = True) -> Dict[str, dict]:
    """AI casting director: pick a voice for every SPEAKING character from the voice library, matching gender, age,
    personality and the genre's mood, distinct from the narrator and from each other.
    Returns {character_id: {"voice", "why"}}."""
    from app.studio import genres
    from app.ai import llm
    from app.ai import voices
    speaking = {sp for sc in script.get("scenes", []) for sp in speakers(sc)} - {NARRATOR}
    chars = [c for c in script.get("characters", []) if c["id"] in speaking and not (only_missing and c.get("voice"))]
    if not chars:
        return {}
    g = genres.get(genre)
    # a Hindi video casts native Hindi voices; an English one (EN) the voices that speak English
    vs = [v for v in voices.data()["voices"] if bool(v.get("hindi")) != language.is_english()] or voices.data()["voices"]
    catalogue = "\n".join(f"- {v['id']}: {v['gender']}, age {v.get('age') or '?'}, {v.get('pitch') or ''} pitch, "
                          f"{v.get('trait') or ''}; {(v.get('description') or '')[:110]}" for v in vs)
    taken = [narrator_voice] + [c["voice"] for c in script.get("characters", []) if c.get("voice")]
    schema = {"type": "object", "properties": {"cast": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "voice": {"type": "string"}, "why": {"type": "string"}},
        "required": ["id", "voice", "why"]}}}, "required": ["cast"]}
    res = llm._json(
        guidelines.get("voice.casting"),
        f"Genre: {g['label']} ({g['script'][:200]})\nNarrator voice (don't reuse): {narrator_voice}\n"
        f"Voices already used (avoid): {', '.join(taken)}\n\nCharacters to cast:\n"
        + json.dumps([{k: c.get(k) for k in ("id", "name", "gender", "age", "personality", "description_en")}
                      for c in chars], ensure_ascii=False, indent=1)
        + f"\n\nVoice catalogue:\n{catalogue}", schema, effort="low", max_tokens=6000)
    ids = {v["id"] for v in vs}
    out, used = {}, set(taken)
    for item in res.get("cast", []):
        c = next((c for c in chars if c["id"] == item.get("id")), None)
        if not c:
            continue
        v = item.get("voice") if item.get("voice") in ids and item.get("voice") not in used else None
        if not v:  # fall back: same gender, closest age, unused
            pool = [x for x in vs if x["id"] not in used and (not c.get("gender") or x["gender"] == c.get("gender"))]
            age = {"child": 20, "young": 25, "adult": 38, "old": 60}.get(str(c.get("age") or "").lower(), 35)
            pool.sort(key=lambda x: abs((x.get("age") or 35) - age))
            v = pool[0]["id"] if pool else narrator_voice
        used.add(v)
        out[c["id"]] = {"voice": v, "why": str(item.get("why") or "")[:200]}
    return out


def reverb(sc: dict) -> str:
    return SPACES.get(sc.get("space") or "none", "")


def public() -> dict:
    return {"emotions": EMOTIONS, "narrator_emotions": NARRATOR_EMOTIONS, "narrator": NARRATOR,
            "spaces": list(SPACES)}
