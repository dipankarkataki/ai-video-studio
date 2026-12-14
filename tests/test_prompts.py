"""T08: every instruction sent to an AI is in the guidelines catalogue, with an id and a version, worded as before."""
import ast
import json
from pathlib import Path

import pytest

from app.ai import llm
from app.media import sfx
from app.studio import guidelines, policy, series

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = json.loads((ROOT / "tests" / "snapshots" / "prompts.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("gid", sorted(GOLDEN))
def test_the_wording_is_byte_for_byte_what_it_was(gid):
    assert guidelines.CATALOG[gid].default() == GOLDEN[gid]
    assert guidelines.get(gid) == GOLDEN[gid] and guidelines.version(gid) == 0


def test_no_ai_call_is_written_without_a_catalogue_id():
    """The instruction of every structured text call comes from the catalogue: written in the call, held in a variable
    built from it, or returned by one of the functions that build it from catalogue entries."""
    builders = {"script_system()", "bhim_system()", "system()", "dive_system()"}
    loose = []
    for f in sorted((ROOT / "app").rglob("*.py")):
        if f.relative_to(ROOT).as_posix() == "app/core/remote.py":                # its _json is an HTTP reply
            continue
        src = f.read_text(encoding="utf-8")
        for fn in ast.walk(ast.parse(src)):
            if not isinstance(fn, ast.FunctionDef):
                continue
            for n in ast.walk(fn):
                if not (isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) == "_json" and n.args):
                    continue
                first = ast.get_source_segment(src, n.args[0])
                if first == "system":              # a variable: what it was built from must come from the catalogue
                    first = " ".join(ast.get_source_segment(src, a.value) for a in ast.walk(fn)
                                     if isinstance(a, ast.Assign) and getattr(a.targets[0], "id", "") == "system")
                own = f.name == "guidelines.py" and first.startswith("get(")            # the catalogue reading itself
                if not own and "guidelines.get(" not in first and not any(b in first for b in builders):
                    loose.append(f"{f.relative_to(ROOT)}:{n.lineno} {first[:60]}")
    assert loose == [], loose


def test_the_blanks_are_filled_as_before(monkeypatch):
    sent = []
    monkeypatch.setattr(llm, "_json", lambda system, user, schema, **kw: sent.append(system) or
                        {"prompt": "x", "titles": [], "items": []})
    llm.revise_prompt("image", "a well", "no lamp", "night")
    llm.revise_prompt("video", "a well", "slower", "night")
    llm.title_ideas({"title_hi": "क", "title_en": "k", "scenes": []})
    assert sent[0].startswith("You rewrite a first-frame image prompt") and "{what}" not in sent[0]
    assert sent[1] != sent[0] and "{what}" not in sent[1]
    assert "{max_chars}" not in sent[2] and "at most " in sent[2]
    assert "{rule}" in guidelines.get("sound.effect_finder") and hasattr(sfx, "SFX_SYSTEM")


def test_an_amended_instruction_is_what_gets_sent(monkeypatch, tmp_path, studio):
    monkeypatch.setattr(guidelines, "DIR", tmp_path / "_guidelines")
    guidelines.set_text("series.outline_parts", "Plan it my way, in clear parts, please.", reason="test")
    sent = []
    monkeypatch.setattr(llm, "_json", lambda system, user, schema, **kw: sent.append(system) or {"parts": []})
    series.outline("a story", 20, 2, "horror", "", "")
    series.outline("a story", 20, 2, "horror", "", "", episodes=True)
    assert sent == ["Plan it my way, in clear parts, please.", GOLDEN["series.outline_episodes"]]
    monkeypatch.setattr(llm, "_json", lambda system, user, schema, **kw: sent.append(system) or {"verdict": "ok"})
    policy.check("a topic")
    assert sent[-1] == GOLDEN["safety.topic_check"] + policy.safety_rule()


def test_a_template_keeps_its_blank(tmp_path, monkeypatch):
    monkeypatch.setattr(guidelines, "DIR", tmp_path / "_guidelines")
    with pytest.raises(ValueError, match="what"):
        guidelines.set_text("picture.prompt_reviser", "Rewrite it nicely for me, keeping everything.")
    with pytest.raises(PermissionError, match="hard rule"):
        guidelines.set_text("safety.topic_check", "Judge topics kindly and carefully please.")
