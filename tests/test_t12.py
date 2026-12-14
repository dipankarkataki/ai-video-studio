"""T12: structured answers are checked against the schema asked for, and a fixed evaluation set checks what they say.
The recorded answers are written by hand; nothing here calls Google."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.ai import llm, shape
from app.intelligence import evaluate

ROOT = Path(__file__).resolve().parents[1]
CASES = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in (ROOT / "tests" / "eval").glob("*.json")}


def answer(kind):
    return copy.deepcopy(CASES[kind]["answer"])


@pytest.mark.parametrize("kind", ["research", "review", "titles", "analysis"])
def test_the_recorded_answers_pass(kind):
    assert evaluate.problems(kind, answer(kind), CASES[kind]["case"]) == []


@pytest.mark.parametrize("kind, spoil, says", [
    ("research", lambda a: a["facts"][0].update(source_ids=["S9"]), "not listed"),
    ("research", lambda a: a["facts"][0].update(source_ids=[]), "no source"),
    ("research", lambda a: a.update(facts=[]), "no facts"),
    ("review", lambda a: a["issues"][0].update(scene_id=9), "does not exist"),
    ("review", lambda a: a["impact"].update(overall=400), "out of range"),
    ("review", lambda a: a.update(issues=[]), "missed: hook"),
    ("titles", lambda a: a["titles"][0].update(title_hi="क" * 101), "longer than 100"),
    ("titles", lambda a: a["titles"][1].update(title_hi=a["titles"][0]["title_hi"]), "twice"),
    ("titles", lambda a: a["titles"][0].update(title_hi="YOU WILL NOT BELIEVE"), "capitals"),
    ("analysis", lambda a: a["health"].update(summary="Guaranteed to go viral."), "numbers don't show"),
    ("analysis", lambda a: a.pop("health"), "expected form"),
])
def test_a_bad_answer_is_caught(kind, spoil, says):
    a = answer(kind)
    spoil(a)
    assert any(says in p for p in evaluate.problems(kind, a, CASES[kind]["case"])), evaluate.problems(kind, a, CASES[kind]["case"])


SCHEMA = {"type": "object", "properties": {"title": {"type": "string"}, "n": {"type": "integer"},
          "items": {"type": "array", "items": {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}},
          "model_config": {"type": "string"}}, "required": ["title", "items"]}


def test_the_shape_check_is_lenient_where_the_studio_already_copes():
    shape.check({"title": "t", "items": [{}, {"a": None, "extra": 1}], "more": True}, SCHEMA)
    shape.check({"title": "t", "items": []}, SCHEMA)
    shape.check(["anything"], {"type": "array"})


@pytest.mark.parametrize("got, where", [({"items": []}, "title"), ({"title": "t"}, "items"), ({"title": ["no"], "items": []}, "title"),
                                        ({"title": "t", "items": "no"}, "items"), ({"title": "t", "items": [{"a": {}}]}, "items.0.a"),
                                        ([], "answer")])
def test_a_wrong_shape_is_refused_and_named(got, where):
    with pytest.raises(shape.WrongShape, match=where):
        shape.check(got, SCHEMA)


def test_every_structured_call_checks_its_answer(monkeypatch):
    class Reply:
        candidates = [type("C", (), {"finish_reason": "STOP"})()]
        text = '{"items": []}'
    monkeypatch.setattr(llm, "_generate", lambda *a, **k: Reply())
    with pytest.raises(shape.WrongShape, match="title"):
        llm._json("s", "u", SCHEMA)


def test_the_free_run_passes_and_a_live_run_needs_your_yes():
    run = lambda *a: subprocess.run([sys.executable, str(ROOT / "scripts" / "eval.py"), *a], capture_output=True, text=True, timeout=120)  # noqa: E731
    free = run()
    assert free.returncode == 0, free.stdout
    refused = run("--live")
    assert refused.returncode == 2 and "costs money" in refused.stdout
