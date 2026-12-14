"""T07: every AI call's execution record - instructions and versions, sizes and fingerprints, on its own ledger line.

The real google-genai client runs over a fake network."""
import json

import httpx2 as httpx
import pytest
from google.genai import types

from app import db
from app.ai import gemini, llm
from app.core import costs, trace
from app.studio import guidelines, storage, warehouse
from test_pe31 import web  # noqa: F401 - a pytest fixture
# ruff: noqa: F811

SECRET = "गुप्त कहानी की पंक्ति"


@pytest.fixture
def google(monkeypatch, tmp_path):
    sent = []

    def answer(request):
        sent.append(request)
        return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": [{"text": '{"ok": "answer"}'}]},
                                                          "finishReason": "STOP"}],
                                         "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": 7}})
    monkeypatch.setattr(costs, "DIR", tmp_path / "ledger")
    monkeypatch.setattr(guidelines, "DIR", tmp_path / "_guidelines")
    monkeypatch.setattr(gemini, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gemini, "_client", None)
    monkeypatch.setattr(gemini, "_http_client", lambda: httpx.Client(transport=httpx.MockTransport(answer)))
    trace._read.set(())
    costs.project.set("p1")
    costs.step.set("script")
    yield sent
    costs.project.set(None)
    costs.step.set(None)


def call(system, user=SECRET):
    return llm._json(system, user, {"type": "object", "properties": {"ok": {"type": "string"}}})


def entry():
    return list(costs.entries())[-1]


def test_a_call_records_its_instructions_sizes_and_fingerprints_and_no_text(google):
    call(guidelines.get("script.writer"))
    e = entry()
    run = e["run"]
    assert run["prompts"] == ["script.writer@0"] and run["system_chars"] > 100 and run["chars"] >= len(SECRET)
    assert len(run["input"]) == 16 and len(e["answer"]) == 16 and e["model"] and e["out"] == 7 and e["usd"] > 0
    raw = (next(costs.DIR.glob("*.jsonl"))).read_text(encoding="utf-8")
    assert SECRET not in raw and guidelines.get("script.writer")[:60] not in raw and "test-key" not in raw


def test_the_version_in_force_is_recorded_and_only_instructions_actually_sent(google):
    guidelines.set_text("research.brief", "Turn the notes into a short brief, using only what they say.", reason="test")
    guidelines.get("shots.planner")                              # read, but not part of this call
    call(guidelines.get("research.brief"))
    assert entry()["run"]["prompts"] == ["research.brief@1"]
    call("something written by hand")
    assert "prompts" not in entry()["run"]                       # nothing left over from the call before


def test_a_template_is_recognised_after_its_blank_is_filled(google):
    call(guidelines.get("picture.prompt_reviser").replace("{what}", "clip prompt"))
    assert entry()["run"]["prompts"] == ["picture.prompt_reviser@0"]


def test_two_instructions_in_one_call_and_the_context_sources(google):
    trace.sources(["channel", "playbook"])
    call(guidelines.get("shots.planner") + "\n\n" + guidelines.get("assembly.director"))
    run = entry()["run"]
    assert run["prompts"] == ["shots.planner@0", "assembly.director@0"] and run["sources"] == ["channel", "playbook"]
    call("the next call, with no context built for it")
    assert "sources" not in entry()["run"]                        # nor the context of the call before


def test_different_input_gives_a_different_fingerprint_and_pictures_count(google):
    call("sys", "one")
    a = entry()["run"]
    call("sys", "two")
    assert entry()["run"]["input"] != a["input"]
    got = trace.describe([types.Part.from_bytes(data=b"abc", mime_type="image/png"), "look"], None)
    assert got["files"] == 1 and got["chars"] == 4


def test_a_videos_calls_can_be_traced_without_any_text(google, web):
    storage.create_project("p1", {"topic": "x"})
    costs.project.set("p1")
    call(guidelines.get("script.writer"))
    r = web.get("/api/projects/p1/ai-runs")
    assert r.status_code == 200 and r.json()["runs"][-1]["run"]["prompts"] == ["script.writer@0"]
    assert SECRET not in r.text
    assert web.get("/api/projects/nope/ai-runs").status_code == 404


def test_the_database_copy_carries_the_record_and_is_optional(google, monkeypatch):
    call(guidelines.get("script.writer"))
    assert warehouse.ingest_costs() == 0                          # no database: the ledger file is the record
    rows = []
    monkeypatch.setattr(db, "enabled", lambda: True)
    monkeypatch.setattr(db, "query", lambda *a, **k: [{"t": 0}])
    monkeypatch.setattr(db, "executemany", lambda sql, got: rows.extend(got) or len(got))
    warehouse.ingest_costs()
    run = json.loads(rows[-1][-1])
    assert run["prompts"] == ["script.writer@0"] and run["answer"]
    sql = (db.MIGRATIONS / "004_execution.sql").read_text()
    statements = [x for x in sql.splitlines() if x and not x.startswith("--")]
    assert statements == ["ALTER TABLE ai_costs ADD COLUMN IF NOT EXISTS run jsonb;"]          # additive only
