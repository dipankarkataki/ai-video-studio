"""BHIM reads what the creator gives before anything is produced: what is CONTENT and what is an INSTRUCTION.

A creator's own script often carries notes meant for the studio, not the audience:
  "[slow, eerie music here]", "(Visual: an old haveli at night)", "Scene 2 - the well", "Note: keep this part scary",
  "SFX: door creaks", "यहाँ आवाज़ धीमी रखें", "Narrator:".
None of that may be spoken. Each line is sorted into:
  spoken     → narrated (or given to a character), word for word;
  direction  → used for the scene at that point (visuals, sounds, music, delivery, pauses) - never spoken;
  heading    → a scene/part title: starts a new scene, not spoken;
  global     → an instruction for the whole video (tone, voice, length…) → added to the project's instructions;
  mixed      → spoken text with an instruction inside it: only the instruction part (copied EXACTLY) is cut.

Safety: the AI never rewrites the creator's words. It only points at lines and exact substrings; the cutting is done
here, and anything it points at that isn't really in the line is ignored (the text is then kept and spoken).
Obvious instructions (bracketed notes, "Visual:", "SFX:", "Note:", "दृश्य 1"…) are caught even without the AI.
"""
import hashlib
import json
import re

from app.core import language
from pathlib import Path
from typing import Dict, List, Optional

L, R = "⟦", "⟧"                      # marks a direction inside the text handed to the script adapter
MARK = re.compile(re.escape(L) + r".*?" + re.escape(R), re.S)
LINES_PER_CALL = 220

_PREFIX = re.compile(
    r"^\s*(?:\*\*|__)?\s*(note|notes|instruction|instructions|direction|directions|visual|visuals|image|images|shot|"
    r"camera|scene|sfx|sound|sounds|sound effect|music|bgm|background music|ambience|voice|tone|mood|pause|"
    r"transition|cut to|fade in|fade out|b-roll|on screen|on-screen|text on screen|thumbnail|title card|"
    r"नोट|निर्देश|दृश्य|सीन|संगीत|म्यूज़िक|आवाज़|ध्वनि|कैमरा|विज़ुअल)\b\s*[\d.-]*\s*[:：\-–—]", re.I)
_HEADING = re.compile(r"^\s*(?:#+\s*)?(?:scene|part|chapter|episode|दृश्य|सीन|भाग|अध्याय|एपिसोड)\s*[\d०-९]+\s*[:.\-–—]?\s*.{0,60}$", re.I)
_WRAPPED = re.compile(r"^\s*[\[\(\{<](.+)[\]\)\}>]\s*$", re.S)
_INLINE = re.compile(r"\[[^\[\]]{1,300}\]|\{[^{}]{1,300}\}|<[^<>]{1,300}>|\(\((?:.|\n){1,300}?\)\)")
# an English production note in round brackets inside Hindi text, e.g. "(pause)", "(music fades)", "(show the map)";
# a plain English gloss such as "(Artificial Intelligence)" is left to the AI to judge
_LATIN_PAREN = re.compile(r"\((?=[^()]*\b(?:pause|music|sound|sfx|visual|show|camera|zoom|cut|fade|scene|shot|slow|"
                          r"fast|whisper|tone|voice|effect|bgm|ambience|transition|beat|silence|loud|soft)\b)"
                          r"[^()ऀ-ॿ]{3,300}\)", re.I)


# EN: in an English script, a bracket is a note only when it STARTS with a production word: "(pause)", "(music fades)",
# "(cut to the fort)" - "(a slow death)" stays spoken
_EN_NOTE_PAREN = re.compile(r"\(\s*(?:pause|music|sound|sfx|visual|show|camera|zoom|cut|fade|scene|shot|whisper|beat|"
                            r"silence|bgm|ambience|transition|effect)\b[^()]{0,120}\)", re.I)


def strip_marks(text: str) -> str:
    return MARK.sub(" ", text or "")


def _rule(line: str) -> Optional[dict]:
    """Instructions that are obvious without AI."""
    s = line.strip()
    if _HEADING.match(s) and len(s.split()) <= 8 and not re.search(r"[।?!]\s*$", s):   # a sentence is content
        return {"kind": "heading", "text": s}
    if _PREFIX.match(s):
        return {"kind": "direction", "text": s}
    w = _WRAPPED.match(s)
    # a whole line in [..] {..} <..> is a note; in (..) only when it isn't Hindi (a Hindi aside may be spoken)
    if w and (s.lstrip()[0] in "[{<" or not re.search(r"[ऀ-ॿ]", w.group(1))):
        return {"kind": "direction", "text": s}
    paren = _EN_NOTE_PAREN if language.is_english() else _LATIN_PAREN
    cuts = [m.group(0) for m in _INLINE.finditer(s)] + [m.group(0) for m in paren.finditer(s)]
    if cuts:
        return {"kind": "mixed", "cut": cuts}
    return None


SYSTEM = """You are BHIM, the studio manager. A creator pasted their own video script. Before it is voiced you
must separate CONTENT (words the audience should hear) from INSTRUCTIONS meant for the studio (visual notes,
sound/music cues, camera notes, delivery or pacing notes, scene headings, notes to the editor, requests about
the whole video such as tone, voice or length). The lines are numbered.

Return ONLY lines that are NOT purely spoken content:
- direction: the whole line is an instruction for that point in the video (what to show, sounds, music, how to say
  the next lines, pauses). about = visual | sound | music | delivery | pause | camera | other.
- heading: a scene/part/chapter title that starts a new section and should not be read aloud.
- global: an instruction for the whole video (tone, narrator voice, length, audience, style, what to avoid).
- mixed: a spoken line that contains an instruction inside it. In `cut`, copy the instruction part(s) EXACTLY as
  they appear in the line (same characters), so they can be removed; the rest of the line stays spoken.
- speaker labels like "Narrator:" or "राजा:" at the start of a spoken line are NOT instructions (leave them).
Be careful: story text that describes sounds or scenes ("दरवाज़ा चरमराया", "हवा तेज़ चल रही थी") IS content.
Quoted dialogue IS content. When unsure, treat the line as content. Never rewrite anything."""

SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "n": {"type": "integer"},
    "kind": {"type": "string", "enum": ["direction", "heading", "global", "mixed"]},
    "about": {"type": "string"},
    "cut": {"type": "array", "items": {"type": "string"}},
}, "required": ["n", "kind"]}}}, "required": ["items"]}


def _ai_labels(lines: List[str]) -> Dict[int, dict]:
    from app.ai import llm
    out: Dict[int, dict] = {}
    for start in range(0, len(lines), LINES_PER_CALL):
        block = lines[start:start + LINES_PER_CALL]
        text = "\n".join(f"{start + i + 1}: {ln}" for i, ln in enumerate(block))
        from app.studio import guidelines
        res = llm._json(guidelines.get("script.intake"), text, SCHEMA, effort="low", max_tokens=16000)
        for it in res.get("items", []):
            n = int(it.get("n", 0)) - 1
            if 0 <= n < len(lines):
                out[n] = it
    return out


def understand(source: str, use_ai: bool = True) -> dict:
    """Sort the creator's script into content and instructions. See the module doc."""
    raw = (source or "").replace("\r\n", "\n")
    lines = raw.split("\n")
    labels: Dict[int, dict] = {}
    ai_ok = False
    if use_ai and any(ln.strip() for ln in lines):
        try:
            labels = _ai_labels(lines)
            ai_ok = True
        except Exception:   # noqa: BLE001 - quota, network…: the rules below still catch the obvious notes
            labels = {}
    out_lines, directions, globals_, headings = [], [], [], []
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not s:
            out_lines.append("")
            continue
        rule = _rule(s)
        lab = labels.get(i) or {}
        kind = lab.get("kind") or (rule or {}).get("kind")
        if rule and rule["kind"] in ("direction", "heading") and kind == "mixed":
            kind = rule["kind"]          # a fully bracketed / prefixed line is a note even if the AI said mixed
        if kind in ("direction", "heading", "global"):
            if kind == "global":
                globals_.append(s)
            elif kind == "heading":
                headings.append(s)
                out_lines += ["", f"{L}new scene: {s}{R}"]
            else:
                directions.append({"line": i + 1, "text": s, "about": lab.get("about") or "other"})
                out_lines.append(f"{L}direction: {s}{R}")
            continue
        cuts = [c for c in (lab.get("cut") or []) + ((rule or {}).get("cut") or []) if c and c.strip()]
        kept = s
        removed = []
        for c in sorted(set(cuts), key=len, reverse=True):
            if c in kept and len(c) < len(kept):       # only what is really in the line; never the whole line
                kept = kept.replace(c, f" {L}direction: {c.strip()}{R} ", 1)
                removed.append(c.strip())
        if removed:
            directions += [{"line": i + 1, "text": c, "about": lab.get("about") or "other"} for c in removed]
        out_lines.append(re.sub(r"[ \t]+", " ", kept).strip())
    text = "\n".join(out_lines).strip()
    spoken = re.sub(r"\n{3,}", "\n\n", "\n".join(re.sub(r" {2,}", " ", strip_marks(x)).strip() for x in out_lines)).strip()
    return {"text": text, "spoken": spoken, "directions": directions, "global": globals_, "headings": headings,
            "ai": ai_ok, "source_words": len(raw.split()), "spoken_words": len(spoken.split())}


def understand_cached(source_file: Path) -> dict:
    """understand() once per version of the script (revisions reuse it; editing the script re-reads it)."""
    src = source_file.read_text(encoding="utf-8")
    key = hashlib.sha256(src.encode()).hexdigest()[:16]
    cache = source_file.with_name("source-understood.json")
    if cache.exists():
        try:
            c = json.loads(cache.read_text(encoding="utf-8"))
            if c.get("key") == key and c.get("ai"):
                return c
        except ValueError:
            pass
    res = {**understand(src), "key": key}
    cache.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res
