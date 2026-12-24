"""The evaluation set (T12): fixed cases for research, review, titles and analysis, and what a good answer must satisfy.

The free run checks the recorded answers in tests/eval/. `python scripts/eval.py --live` asks Google the same questions
and checks those answers - it costs money and runs only when you ask for it.
"""
import json
from typing import List

from app.ai import llm, shape
from app.core import config
from app.intelligence import advisor

SCHEMAS = {"research": "RESEARCH_SCHEMA", "review": "REVIEW_SCHEMA", "titles": "TITLES_SCHEMA"}


DIR = config.ROOT / "tests" / "eval"
# the fixed questions a live run asks, and which instruction each one exercises
ASK = {
    "research": lambda: llm.research("why owls are awake at night", 1.0, "general", "", "", ""),
    "review": lambda: llm.review_script({"title_hi": "कुआँ", "scenes": [
        {"id": 1, "narration_hi": "आज मौसम अच्छा है।", "visual_en": "a well", "beats": []},
        {"id": 2, "narration_hi": "कुएँ से आवाज़ आई।", "visual_en": "dark water", "beats": []}]}, "horror",
        {"duration_min": 1, "language_style": "simple"}, None),
    "titles": lambda: {"titles": llm.title_ideas({"title_hi": "कुआँ", "scenes": [{"id": 1, "narration_hi": "कुएँ से आवाज़ आई।"}]})},
    "advisor": lambda: advisor.answer(case_of("advisor")["question"], case_of("advisor")["records"]),
}
EXERCISES = {"research.fact_checker": "research", "script.reviewer": "review", "youtube.titles": "titles",
             "strategy.advisor": "advisor"}


def case_of(kind: str) -> dict:
    return fixture(kind)["case"]


def fixture(kind: str) -> dict:
    return json.loads((DIR / f"{kind}.json").read_text(encoding="utf-8"))


def schema_of(kind: str) -> dict:
    if kind == "advisor":
        return advisor.SCHEMA
    if kind == "analysis":
        from app.studio import growth
        return growth.ANALYST_SCHEMA
    return getattr(llm, SCHEMAS[kind])


def _research(a: dict, case: dict) -> List[str]:
    ids = {s.get("id") for s in a.get("sources", [])}
    out = [f"fact {f.get('id')} cites a source that is not listed" for f in a.get("facts", [])
           if not set(f.get("source_ids") or []) <= ids]
    out += [f"fact {f.get('id')} has no source" for f in a.get("facts", []) if not f.get("source_ids")]
    if not a.get("facts"):
        out.append("no facts at all")
    return out


def _review(a: dict, case: dict) -> List[str]:
    scenes = {0, *case.get("scenes", [])}
    out = [f"an issue points at scene {i.get('scene_id')}, which does not exist" for i in a.get("issues", [])
           if i.get("scene_id") not in scenes]
    impact = a.get("impact") or {}
    out += [f"{k} is out of range" for k, top in (("overall", 100), ("hook", 10), ("avg_view_percent", 100))
            if not 0 <= (impact.get(k) if impact.get(k) is not None else -1) <= top]
    if len(a.get("issues", [])) > 12:
        out.append("more than 12 issues")
    out += [f"missed: {w}" for w in case.get("must_flag", []) if w not in {i.get("category") for i in a.get("issues", [])}]
    return out


def _titles(a: dict, case: dict) -> List[str]:
    titles = [t.get("title_hi", "") for t in a.get("titles", [])]
    out = [f"title longer than {case['max_chars']} characters: {t[:30]}" for t in titles if len(t) > case["max_chars"]]
    out += [f"title in capitals: {t[:30]}" for t in titles if len(t) > 6 and t.isascii() and t.isupper()]
    if len(set(titles)) != len(titles):
        out.append("the same title twice")
    if not titles:
        out.append("no titles")
    return out


def _analysis(a: dict, case: dict) -> List[str]:
    text = str(a)
    return [f"states something the numbers don't show: {w}" for w in case.get("must_not_say", []) if w.lower() in text.lower()]


def _advisor(a: dict, case: dict) -> List[str]:
    known = {r["id"] for r in case["records"]}
    points = a.get("points", [])
    out = [f"a point cites nothing that was given: {p['text'][:40]}" for p in points
           if not p.get("cites") or not set(p["cites"]) <= known]
    out += [f"promises or invents: {w}" for w in case.get("must_not_say", []) if w.lower() in str(a).lower()]
    if not points:
        out.append("no answer")
    return out


CHECKS = {"advisor": _advisor, "research": _research, "review": _review, "titles": _titles, "analysis": _analysis}


def problems(kind: str, answer: dict, case: dict) -> List[str]:
    try:
        shape.check(answer, schema_of(kind))
    except shape.WrongShape as e:
        return [str(e)]
    return CHECKS[kind](answer, case)


def learning_rule_problems(area: str, rule: str, approved: set) -> List[str]:
    schema = {"type": "object", "properties": {"area": {"type": "string"}, "rule": {"type": "string"}},
              "required": ["area", "rule"]}
    try:
        shape.check({"area": area, "rule": rule}, schema)
    except shape.WrongShape as e:
        return [str(e)]
    return [] if (area, rule) in approved and 20 <= len(rule) <= 400 else ["Not an approved learning rule"]
