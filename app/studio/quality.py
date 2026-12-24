"""Free quality measurement: how good was this video's script and pictures, counted from files already on disk.

No AI call, no stored copy: every number is computed from the project's own data when it is asked for, so it is always
current and costs nothing.

- script_lint(): the mistakes a script writer's prompt is meant to prevent, found by plain text checks (a greeting
  opening, digits instead of spoken words, a sentence too long for one breath, the same sentence start again and again,
  a scene that is too long or too short, a line said twice, stage directions inside spoken text).
- metrics(): per video - pictures redrawn, pictures still flagged, script issues the reviewer raised, drafts needed,
  lint findings. These are the numbers the Guidelines page and the Doctor compare between versions of an instruction,
  so a change to a prompt is judged by what it did to real videos.
- remember_failures(): the lint failures are kept (capped) as a growing set of real examples of what went wrong - the
  "golden set" that a new instruction can be checked against by hand or by a test.
"""
import json
import re
import time
from pathlib import Path
from typing import Dict, List, Optional

from app.core.config import ROOT

FAILURES = ROOT / "workspace" / "evals" / "script-failures.jsonl"
MAX_FAILURES = 300

GREETINGS = ("दोस्तों", "नमस्कार", "नमस्ते", "आज हम बात", "आज हम जानेंगे", "स्वागत", "welcome", "hello", "hi guys", "आप सभी का")
GREETINGS_EN = ("welcome", "hello", "hi guys", "hey guys", "hey everyone", "today we're going to", "today we are going to",
                "today we will", "in this video", "what's up")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
SENTENCE = re.compile(r"(?<=[।?!.])\s+")
LATIN = re.compile(r"[A-Za-z][A-Za-z'\-]{2,}")
DIGITS = re.compile(r"[0-9०-९]")
DIRECTION = re.compile(r"[\[\](){}<>*_#]|[\U0001F300-\U0001FAFF☀-➿]")
LONG_SENTENCE_WORDS = 30
LONG_SCENE_WORDS = 130
SHORT_SCENE_WORDS = 15
SAME_START_RUN = 4


def _words(t: str) -> List[str]:
    return (t or "").split()


def _sentences(t: str) -> List[str]:
    return [s.strip() for s in SENTENCE.split(t or "") if s.strip()]


def script_lint(script: Optional[dict], lang: Optional[str] = None) -> List[dict]:
    """[{kind, scene, detail}] - empty when the script passes. Plain text checks only.
    lang: the video's language ("hi"/"en"); None = the language of the video being worked on now."""
    from app.core import language
    english = (lang or language.current()) == language.ENGLISH
    out: List[dict] = []
    scenes = (script or {}).get("scenes") or []
    if not scenes:
        return out
    first = " ".join(_words(scenes[0].get("narration_hi") or "")[:25]).lower()
    if any(g.lower() in first for g in (GREETINGS_EN if english else GREETINGS)):
        out.append({"kind": "weak_opening", "scene": scenes[0].get("id"), "detail": "opens with a greeting or 'today we will talk'"})
    seen: Dict[str, int] = {}
    starts: List[str] = []
    for sc in scenes:
        sid, text = sc.get("id"), sc.get("narration_hi") or ""
        n = len(_words(text))
        if n > LONG_SCENE_WORDS:
            out.append({"kind": "scene_length", "scene": sid, "detail": f"{n} words (a long time on the same pictures)"})
        elif n < SHORT_SCENE_WORDS:
            out.append({"kind": "scene_length", "scene": sid, "detail": f"only {n} words"})
        if DIGITS.search(text):
            out.append({"kind": "digits_in_speech", "scene": sid,
                        "detail": f"digits must be written as spoken {'English' if english else 'Hindi'} words"})
        if DIRECTION.search(text):
            out.append({"kind": "direction_in_speech", "scene": sid, "detail": "brackets, symbols or emoji inside the spoken text"})
        if english:          # an English voice reads Latin letters; Devanagari is the wrong script for it
            if DEVANAGARI.search(text):
                out.append({"kind": "wrong_script", "scene": sid, "detail": "Devanagari letters in English narration"})
            latin = []
        else:
            latin = sorted(set(LATIN.findall(text)))
        if latin:
            out.append({"kind": "latin_in_speech", "scene": sid, "detail": "English words the voice may misread: " + ", ".join(latin[:4])})
        for s in _sentences(text):
            w = _words(s)
            if len(w) > LONG_SENTENCE_WORDS:
                out.append({"kind": "long_sentence", "scene": sid, "detail": f"{len(w)} words in one sentence: {' '.join(w[:8])}…"})
            if w:
                starts.append(w[0])
            key = " ".join(w).lower()
            if len(w) >= 4:
                if key in seen and seen[key] != sid:
                    out.append({"kind": "repeated_line", "scene": sid, "detail": f"also said in scene {seen[key]}: {' '.join(w[:8])}…"})
                seen.setdefault(key, sid)
    run = best = 1
    for a, b in zip(starts, starts[1:], strict=False):
        run = run + 1 if a == b else 1
        best = max(best, run)
    if best >= SAME_START_RUN:
        out.append({"kind": "same_start", "scene": None, "detail": f"{best} sentences in a row start with the same word"})
    return out


def metrics(d: dict) -> dict:
    """The numbers that tell how a video went, counted from its own data."""
    from app.studio import storage
    shots = storage.all_shots(d) if d.get("script") else []
    done = [s for s in shots if s.get("image_status") == "done"]
    redrawn = sum(1 for s in done if (s.get("qa") or {}).get("auto_fixed"))
    flagged = sum(1 for s in done if (s.get("qa") or {}).get("ok") is False)
    issues = (d.get("review") or {}).get("issues") or []
    lint = script_lint(d.get("script"), _lang(d))
    return {"pictures": len(done), "redrawn": redrawn, "flagged": flagged,
            "redraw_rate": round(redrawn / len(done), 3) if done else None,
            "script_issues": len(issues), "script_important": sum(1 for i in issues if i.get("severity") == "important"),
            "drafts": d.get("script_version") or 0, "lint": len(lint), "lint_kinds": sorted({x["kind"] for x in lint})}


def _lang(d: dict) -> str:
    from app.core import language
    return language.of_settings(d.get("settings"))


def average(rows: List[dict], key: str) -> Optional[float]:
    vals = [r[key] for r in rows if r.get(key) is not None]
    return round(sum(vals) / len(vals), 3) if vals else None


def remember_failures(d: dict) -> int:
    """Keep this script's lint failures as real examples (once per script version). Returns how many were added."""
    lint = script_lint(d.get("script"), _lang(d))
    if not lint:
        return 0
    key = f"{d.get('slug')}#{d.get('script_version', 0)}"
    try:
        old = FAILURES.read_text(encoding="utf-8").splitlines() if FAILURES.exists() else []
    except OSError:
        old = []
    if any(f'"key": "{key}"' in ln for ln in old[-MAX_FAILURES:]):
        return 0
    rows = [json.dumps({"key": key, "at": time.time(), "kind": x["kind"], "scene": x["scene"], "detail": x["detail"],
                        "guidelines": d.get("guidelines") or {}}, ensure_ascii=False) for x in lint]
    FAILURES.parent.mkdir(parents=True, exist_ok=True)
    FAILURES.write_text("\n".join((old + rows)[-MAX_FAILURES:]) + "\n", encoding="utf-8")
    return len(rows)


def failures(limit: int = 50) -> List[dict]:
    try:
        lines = Path(FAILURES).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for ln in lines[-limit:]:
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out
