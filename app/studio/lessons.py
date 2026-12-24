"""What the studio learned from its own mistakes: small records, kept inside the project in train-data/.

No model is trained. A record is {mistake, reason, correct, count}. When the same mistake happens RULE_AT times, its
"correct" text is added as a rule to the next requests of that kind - free, no AI call, and one click switches it off.
Mistakes come from plain script checks (quality.script_lint) and from the creator's own redo comments (grouped by
wording, so very differently worded comments are not matched). If a mistake keeps happening after its rule, a
ready-made fix request is offered; code is never changed by itself. A rule is advice only: it can never change safety
rules, budgets or permissions.
"""
import json
import threading
import time
import uuid
from typing import List, Optional

from app.core import logs
from app.core.config import ROOT

DIR = ROOT / "train-data"
RULE_AT = 3          # the same mistake this many times -> its rule is used
STILL_AT = 2         # happening this often after the rule -> offer a code fix
MAX_RULES = 6        # per request kind: prompts must stay short
MAX_RECORDS = 400
_lock = threading.RLock()
log = logs.get("lessons")

# lint kind -> (why it matters, the correct way)
LINT = {
    "weak_opening": ("Viewers leave on a greeting", "Open inside the story. No greeting and no 'today we will talk about'."),
    "scene_length": ("The same pictures stay too long, or flash by", "Give every scene between 15 and 130 spoken words."),
    "digits_in_speech": ("The voice misreads digits", "Write every number as spoken Hindi words, never as digits."),
    "direction_in_speech": ("The voice reads symbols aloud", "Spoken text has only words: no brackets, symbols or emoji."),
    "latin_in_speech": ("The voice misreads English letters", "Write English words in Devanagari inside spoken text."),
    "long_sentence": ("Too long to say in one breath", "Keep every spoken sentence under 30 words; split longer ones."),
    "repeated_line": ("A repeated line sounds like an error", "Never say the same line in two scenes."),
    "same_start": ("Sounds monotonous", "Do not start several sentences in a row with the same word."),
}
# EN: the rules an English video learns where its wording differs; its script lessons are kept apart ("script.en"),
# so a Hindi habit ("write English words in Devanagari") never reaches an English script, nor the other way round
LINT_EN = {
    "digits_in_speech": ("The voice misreads digits", "Write every number as spoken English words, never as digits."),
    "wrong_script": ("The English voice can't read Devanagari", "Write every word in English (Latin letters); names "
                     "from other languages in plain Roman letters."),
}


def _area(area: str) -> str:
    """Script lessons are learned and used per language; other areas (pictures) are the same in every language."""
    from app.core import language
    return area + ".en" if area == "script" and language.is_english() else area


def _file():
    return DIR / "mistakes.json"


def _load() -> List[dict]:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        rows = []
        _seed(rows)
        return rows
    except ValueError:
        _file().replace(DIR / f"mistakes-unreadable-{int(time.time())}.json")   # keep it, start clean
        return []


def _save(rows: List[dict]) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = _file().with_suffix(".tmp")
    tmp.write_text(json.dumps(rows[-MAX_RECORDS:], ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_file())


def _seed(rows: List[dict]) -> None:
    """The first run starts from the script mistakes already on disk (counted once per video)."""
    from app.studio import quality
    for f in quality.failures(quality.MAX_FAILURES):
        kind = f.get("kind")
        if kind in LINT:
            _count(rows, "script", kind, str(f.get("key", "")).split("#")[0], f.get("detail", ""))


def _count(rows: List[dict], area: str, key: str, where: str, example: str, mistake: str = "", reason: str = "",
           correct: str = "", source: str = "check") -> Optional[dict]:
    """Add one occurrence. Returns the record when this occurrence switched its rule on."""
    r = next((x for x in rows if x["area"] == area and x["key"] == key), None)
    if not r:
        why, how = (LINT_EN if area.endswith(".en") and key in LINT_EN else LINT).get(key, (reason, correct))
        r = {"id": uuid.uuid4().hex[:10], "area": area, "key": key, "source": source, "mistake": mistake or key.replace("_", " "),
             "reason": why, "correct": how, "count": 0, "after_rule": 0, "rule": "none", "where": []}
        rows.append(r)
    if where in r["where"]:
        return None
    r["where"] = [*r["where"], where][-30:]
    r.update(count=r["count"] + 1, example=example[:300], last=time.time())
    if r["rule"] == "on":
        r["after_rule"] += 1
    elif r["rule"] == "none" and r["count"] >= RULE_AT:
        r["rule"] = "on"
        return r
    return None


def _tell(slug: str, new: List[dict]) -> None:
    from app.studio import storage
    for r in new:
        storage.log(slug, f"Learned a rule after {r['count']} times: {r['correct'][:160]} (Guidelines page - you can switch it off)")


def from_script(d: dict) -> None:
    """Count this draft's mistakes (once per video each). Never raises: learning never stops a video."""
    try:
        from app.core import language
        from app.studio import quality
        with _lock, language.using(language.of_settings(d.get("settings"))):
            rows = _load()
            new = [r for x in quality.script_lint(d.get("script")) if x["kind"] in LINT or x["kind"] in LINT_EN
                   for r in [_count(rows, _area("script"), x["kind"], d["slug"], x["detail"])] if r]
            _save(rows)
        _tell(d["slug"], new)
    except Exception as e:  # noqa: BLE001
        log.warning("script mistakes not counted: %s", e)


def from_redo(area: str, slug: str, comment: str) -> None:
    """The creator asked for a redo and said why: the same request three times becomes a rule."""
    try:
        from app.bhim import skillbook
        from app.core import language
        from app.studio import playbook
        text = skillbook.lint(comment)
        if not text:
            return                              # too short, too long, or not safe to put in a prompt
        with language.using(language.of_project(slug)):
            area = _area(area)
        with _lock:
            rows = _load()
            same = next((x for x in rows if x["area"] == area and x["source"] == "creator"
                         and (x["mistake"].lower() == text.lower() or playbook.overlap(x["mistake"], text) >= playbook.SAME)), None)
            r = _count(rows, area, same["key"] if same else "redo-" + uuid.uuid4().hex[:8], f"{slug}@{time.time_ns()}", text,
                       mistake=text, reason="You asked for this to be redone", correct=f"The creator keeps asking: {text}",
                       source="creator")
            _save(rows)
        _tell(slug, [r] if r else [])
    except Exception as e:  # noqa: BLE001
        log.warning("redo comment not counted: %s", e)


def for_prompt(area: str) -> str:
    area = _area(area)
    try:
        with _lock:
            rules = sorted((x for x in _load() if x["area"] == area and x["rule"] == "on"), key=lambda x: -x.get("last", 0))
    except Exception:  # noqa: BLE001
        return ""
    if not rules:
        return ""
    return ("AVOID THESE REPEATED MISTAKES (advice only; the safety and content rules always come first):\n"
            + "\n".join(f"- {r['correct']}" for r in rules[:MAX_RULES]))


def listing() -> List[dict]:
    with _lock:
        rows = _load()
    out = []
    for r in sorted(rows, key=lambda x: (x["rule"] != "on", -x["count"])):
        fix = ""
        if r["rule"] == "on" and r["after_rule"] >= STILL_AT:
            fix = (f"In the Hindi video studio, this {r['area']} mistake still happens although the AI is told the rule.\n"
                   f"Mistake: {r['mistake']}\nWhy it matters: {r['reason']}\nCorrect: {r['correct']}\n"
                   f"Latest example: {r.get('example', '')}\nSince the rule: {r['after_rule']} times.\n"
                   "Fix it in code (prefer a plain check over more prompt wording), add no new AI calls, and add a test.")
        out.append({**{k: r.get(k) for k in ("id", "area", "source", "mistake", "reason", "correct", "count", "after_rule",
                                             "rule", "example", "last")}, "fix_request": fix})
    return out


def switch(rid: str, on: bool) -> None:
    with _lock:
        rows = _load()
        r = next(x for x in rows if x["id"] == rid)          # StopIteration -> unknown record
        r.update(rule="on" if on else "off", after_rule=0)
        _save(rows)


def remove(rid: str) -> None:
    with _lock:
        rows = _load()
        r = next(x for x in rows if x["id"] == rid)
        _save([x for x in rows if x is not r])
