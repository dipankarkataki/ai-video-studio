"""Managed memory and BHIM's Agent Factory: the playbook never drops a lesson silently and retires paraphrases;
analysis input is trimmed whole; video/chat queues leave nothing behind; agent history survives a restart; agents
stop at their budget; temporary agents are created with least privilege and always destroyed; designs that recur
can be promoted; tools have a lifecycle; BHIM sees and starts the studio agents; the Doctor audits it all."""
import json
import threading
import time
from types import SimpleNamespace

import pytest

from app.bhim import agents, factory, orchestrator, store as bstore, tools
from app.core import costs, metrics, tasks
from app.core.executors import KeyedSerialExecutor
from app.studio import doctor, growth, hub, playbook, prefs


# ------------------------------------------------------------------ memory

def test_playbook_merges_repeats_retires_paraphrases_and_never_drops_silently(studio):
    a = playbook.add(None, "hook", "Open at 0:00 with a sudden in-story sound and a threat", source="youtube")
    b = playbook.add(None, "hook", "Open at 0:00 with a sudden in-story sound and a threat line", source="youtube")
    assert a["id"] == b["id"] and b["merged"]                           # a near-duplicate strengthens, never piles up
    c = playbook.add(None, "hook", "Start inside the danger in the first five seconds", source="youtube", replaces=[a["id"]])
    lessons = {x["id"]: x for x in playbook.load(None)["lessons"]}
    assert lessons[a["id"]]["superseded_by"] == c["id"]                 # the analysis retired the older wording
    mine = playbook.add(None, "pacing", "Never hold a picture longer than 6 seconds", source="creator")
    distinct = ["A reveal every forty five seconds", "Short sentences during chases", "Pause before each twist",
                "Cut dialogue scenes faster", "Slow down for emotional endings", "Alternate wide and close pictures"]
    for i, text in enumerate(distinct):
        playbook.add(None, "pacing", text, confidence=0.5 + i / 20, source="youtube")
    sel = playbook.selection(None)
    used = {x["id"] for x in sel["used"]}
    assert mine["id"] in used                                           # your rule is always used
    assert sum(1 for x in sel["used"] if x["area"] == "pacing" and x["source"] == "youtube") == playbook.PER_AREA
    assert all(x["why"] for x in sel["left_out"])                       # what waits is reported with its reason
    assert a["id"] not in used and c["id"] in used
    playbook.remove(None, c["id"])                                      # removing the newer one brings the old back
    assert not next(x for x in playbook.load(None)["lessons"] if x["id"] == a["id"]).get("superseded_by")
    assert "[rule]" in playbook.for_prompt(None)


def test_analysis_input_is_trimmed_whole_newest_kept():
    payload = {"youtube": {"videos": [{"title": f"v{i}", "x": "y" * 400} for i in range(80)],
                           "viewer_comments": [{"text": "c" * 300} for _ in range(200)],
                           "last_90_days": [{"day": i, "views": i} for i in range(90)]},
               "current_playbook": ["l"] * 40, "trends_now": []}
    text = growth.fit_json(payload, 30_000)
    data = json.loads(text)                                             # always valid JSON - never cut mid-item
    assert len(text) <= 30_000
    assert data["youtube"]["videos"][0]["title"] == "v0"               # newest videos kept
    assert data["youtube"]["last_90_days"][-1]["day"] == 89            # most recent days kept
    assert len(data["youtube"]["viewer_comments"]) < 200


def test_keyed_queue_keeps_order_runs_keys_in_parallel_and_leaves_nothing():
    ex = KeyedSerialExecutor(4, "t")
    order, gate = [], threading.Event()
    marker = __import__("contextvars").ContextVar("m", default="-")

    def step(key, n):
        if n == 0 and key == "a":
            gate.wait(2)
        marker.set(f"{key}{n}")                     # must not leak into the next item on the same thread
        order.append((key, n))

    marker.set("caller")
    futs = [ex.submit("a", step, "a", n) for n in range(3)] + [ex.submit("b", step, "b", n) for n in range(3)]
    time.sleep(0.2)
    assert [x for x in order if x[0] == "b"] == [("b", 0), ("b", 1), ("b", 2)] and not [x for x in order if x[0] == "a"]
    gate.set()
    for f in futs:
        f.result(2)
    assert [x for x in order if x[0] == "a"] == [("a", 0), ("a", 1), ("a", 2)]
    assert ex.stats()["keys"] == 0                                       # no queue or thread kept per key
    seen = ex.submit("c", lambda: marker.get()).result(2)
    assert seen == "caller"                                              # runs in the submitter's context


def test_agent_history_survives_a_restart():
    t = tasks.submit("selfcheck", "Self-check", lambda say: "fine", scope="r1")
    tasks.wait(t["id"], 5)
    gate = threading.Event()
    running = tasks.submit("stories", "Story scout", lambda say: gate.wait(5), scope="r1")
    time.sleep(0.1)
    saved = json.loads(tasks.FILE.read_text())
    tasks._tasks.clear()                                                 # the studio stops…
    tasks.FILE.write_text(json.dumps(saved))
    tasks.restore()                                                      # …and starts again
    states = {x["id"]: x["state"] for x in tasks.listing("*")}
    assert states[t["id"]] == "done" and states[running["id"]] == "interrupted"
    gate.set()


# ------------------------------------------------------------------ agents: budget, factory, lifecycle

class FakeGemini:
    """A scripted model: each call returns the next step - ("call", name, args) or ("finish", args)."""

    def __init__(self, steps, usd_per_call=0.0):
        self.steps, self.usd, self.calls = list(steps), usd_per_call, 0
        self.models = self

    def generate_content(self, model, contents, config):
        self.calls += 1
        if self.usd:
            costs.record(model, usd=self.usd)
        kind, *rest = self.steps.pop(0) if self.steps else ("finish", {"status": "completed", "summary": "done"})
        name, args = ("finish", rest[0]) if kind == "finish" else (rest[0], rest[1])
        call = SimpleNamespace(name=name, args=args)
        return SimpleNamespace(function_calls=[call], text="", candidates=[SimpleNamespace(content=SimpleNamespace(role="model", parts=[]))])


@pytest.fixture
def chat(studio, monkeypatch):
    s = bstore.new_session("test chat")
    monkeypatch.setattr(orchestrator, "validate", lambda sid, task, result: {"ok": result["status"] == "completed", "problems": []})
    return s["id"]


def _task(sid, agent="new", design=None):
    return bstore.add_task(sid, {"turn": "p1", "agent": agent, "design": design, "objective": "Check the subtitles",
                                 "instructions": "Check every line", "expected_output": "a report", "status": "assigned",
                                 "depends_on": []})


DESIGN = {"name": "Subtitle Checker", "purpose": "check Hindi subtitle files for timing and spelling problems",
          "role": "You are a meticulous subtitle QA specialist. Read the subtitle file, check timing overlaps and "
                  "spelling, and report every problem with its line number.",
          "tools": ["read_file", "save_text", "start_video_project", "install_package"], "model": "fast",
          "budget_usd": 99, "rounds": 50}


def test_temporary_agent_least_privilege_runs_and_is_always_destroyed(chat, monkeypatch):
    fake = FakeGemini([("call", "list_files", {}), ("finish", {"status": "completed", "summary": "3 problems found"})])
    monkeypatch.setattr(agents, "client", lambda: fake)
    prefs.save({"TEMP_AGENT_MAX_USD": 0.5})
    t = _task(chat, design=DESIGN)
    res = orchestrator.execute_task(chat, t["id"])
    assert res["status"] == "completed"
    rec = factory.history()[-1]
    assert rec["ok"] and rec["name"] == "Subtitle Checker" and rec["model"] == "fast"
    assert rec["budget_usd"] == 0.5 and rec["rounds"] == factory.MAX_ROUNDS            # capped, whatever was asked
    assert set(rec["denied_tools"]) == {"start_video_project", "install_package"}      # never the studio's controls
    assert not any(k.startswith("tmp_") for k in agents.AGENTS)                         # destroyed
    assert not any(a.startswith("tmp_") for t_ in tools.REGISTRY.values() for a in t_.agents)   # permissions gone
    log = " ".join(x["text"] if isinstance(x, dict) else str(x) for x in bstore.get_task(bstore.load(chat), t["id"]).get("log", []))
    assert "created a temporary agent" in log and "temporary agent removed" in log


def test_an_agent_stops_at_its_budget(chat, monkeypatch):
    fake = FakeGemini([("call", "list_files", {})] * 10, usd_per_call=0.2)
    monkeypatch.setattr(agents, "client", lambda: fake)
    prefs.save({"TEMP_AGENT_MAX_USD": 0.3})
    res = orchestrator.execute_task(chat, _task(chat, design=DESIGN)["id"])
    assert res["status"] == "failed" and "budget" in res["summary"].lower()
    assert fake.calls == 2                                       # stopped before a third paid call
    assert factory.history()[-1]["status"] == "failed" and not any(k.startswith("tmp_") for k in agents.AGENTS)


def test_a_temporary_agent_cannot_create_more_agents(chat, monkeypatch):
    fake = FakeGemini([("call", "request_specialist", {"objective": "x", "instructions": "y", "expected_output": "z",
                                                       "specialist": DESIGN}),
                       ("finish", {"status": "completed", "summary": "done"})])
    monkeypatch.setattr(agents, "client", lambda: fake)
    orchestrator.execute_task(chat, _task(chat, design=DESIGN)["id"])
    assert len(factory.history()) == 1                           # no second agent was made
    names = {d.name for d in agents._declarations("content_writer")}
    assert "request_specialist" in names                          # standing agents may ask for one


def test_every_agent_sees_exactly_the_tools_it_may_use():
    for aid in agents.AGENTS:
        shown = {d.name for d in agents._declarations(aid)} - {"finish"} - set(agents.EXTRA_DECLS)
        granted = {n for n, t in tools.REGISTRY.items() if aid in t.agents}
        assert shown == granted, aid
    assert "control_video_project" in {d.name for d in agents._declarations("bhim")}


def _tool(name, owner=None, used_by=(), status="ready", created=None, last_used=None):
    d = tools.TOOLS_DIR / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "tool.py").write_text("def run(args):\n    return {'ok': True}\n")
    m = {"name": name, "description": f"{name} tool", "params": {}, "required": [], "agents": ["media"], "version": 1,
         "created": created or time.time(), "status": status, "test": {"passed": status == "ready"}, "owner": owner,
         "uses": len(used_by), "used_by": list(used_by), "last_used": last_used}
    (d / "manifest.json").write_text(json.dumps(m))
    if status == "ready":
        tools.REGISTRY[name] = tools.Tool(name, m["description"], {}, {"media"}, None, [], dynamic=True)


def test_tools_made_for_a_temporary_agent_leave_with_it_unless_shared(studio):
    aid = factory.create(DESIGN, "s", "t")
    _tool("only_mine", owner=aid, used_by=[aid])
    _tool("shared_one", owner=aid, used_by=[aid, "media"])
    rec = factory.destroy(aid, {"status": "completed", "validation": {"ok": True}})
    assert rec["retired_tools"] == ["only_mine"]
    assert "only_mine" not in tools.REGISTRY and "shared_one" in tools.REGISTRY
    assert tools.restore("only_mine") and "only_mine" in tools.REGISTRY          # archived, not deleted
    for n in ("only_mine", "shared_one"):
        tools.REGISTRY.pop(n, None)


def test_a_recurring_design_can_be_promoted_and_retired(studio):
    for i in range(3):
        aid = factory.create(DESIGN, "s", f"t{i}")
        factory.destroy(aid, {"status": "completed", "validation": {"ok": True}, "usd": 0.01})
    cands = factory.promotion_candidates()
    assert len(cands) == 1 and cands[0]["created"] == 3
    spec = factory.promote(cands[0]["key"])
    assert spec["id"] in agents.AGENTS and not factory.promotion_candidates()
    assert spec["id"] in orchestrator._plan_schema()["properties"]["tasks"]["items"]["properties"]["agent"]["enum"]
    assert spec["id"] in tools.REGISTRY["read_file"].agents
    factory.retire(spec["id"])
    assert spec["id"] not in agents.AGENTS and spec["id"] not in tools.REGISTRY["read_file"].agents


# ------------------------------------------------------------------ BHIM orchestrates the studio agents

def test_bhim_starts_studio_agents_through_the_hub_and_never_twice(studio, monkeypatch):
    gate = threading.Event()
    monkeypatch.setitem(hub.AGENTS, "selfcheck", hub.StudioAgent("selfcheck", "Self-check", "Checking…",
                                                                 lambda say: gate.wait(5)))
    from app.bhim import bridge
    ctx = SimpleNamespace(sid="s", task_id="t", agent="bhim")
    r1 = bridge.run_studio_agent(ctx, "selfcheck")
    r2 = bridge.run_studio_agent(ctx, "selfcheck")
    assert r1["ok"] and r1["result"]["task"] == r2["result"]["task"]       # joined, not started twice
    st = bridge.studio_status(ctx)["result"]["tasks"]
    assert any(t["kind"] == "selfcheck" and t["state"] in ("queued", "running") for t in st)
    assert "selfcheck (" in orchestrator._running_context()                  # the planner sees it is running
    assert not bridge.run_studio_agent(ctx, "nonsense")["ok"]
    gate.set()


# ------------------------------------------------------------------ the Doctor audits it all

def test_doctor_audits_screens_agents_tools_and_memory(studio, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as m
    with TestClient(m.app, base_url="http://127.0.0.1:8000") as c:
        c.get("/api/projects")
        c.post("/api/telemetry/error", json={"kind": "js", "message": "x is undefined", "where": "grow.js:12", "page": "#grow"})
        assert c.post("/api/telemetry/error", json={"message": "y" * 1000}).status_code == 422    # bounded input
    s = metrics.summary()
    assert "GET /api/projects" in s["routes"] and s["errors"][0]["message"] == "x is undefined"
    with metrics._lock:                                       # a slow screen and an action that keeps being refused
        for _ in range(12):
            metrics._routes["GET /api/grow"].append((time.time(), 2600.0, 200))
            metrics._routes["POST /api/fixes/{fid}/apply"].append((time.time(), 40.0, 409))
    _tool("broken_tool", status="failed", created=time.time() - 10 * 86400)
    _tool("old_tool", created=time.time() - 90 * 86400)
    for i in range(3):
        factory.destroy(factory.create(DESIGN, "s", f"t{i}"), {"status": "completed", "validation": {"ok": True}})
    rep = doctor.audit()
    ids = {f["id"]: f for f in rep["findings"]}
    assert "slow-get-api-grow" in ids and ids["slow-get-api-grow"]["fix"]["kind"] == "code"
    assert any(k.startswith("failing-post-api-fixes") for k in ids)
    assert any(k.startswith("page-error-") for k in ids)
    assert "tool-failed-broken_tool" in ids and "tool-unused-old_tool" in ids
    promo = next(f for f in rep["findings"] if f["id"].startswith("promote-"))
    assert {c["check"] for c in rep["coverage"]} >= {"ux", "agents", "tools", "memory", "capabilities", "improvements"}
    assert all(c["ok"] for c in rep["coverage"]), [c for c in rep["coverage"] if not c["ok"]]

    doctor.scan()                                               # safe ones by itself: the two tools are retired
    assert "broken_tool" not in tools.REGISTRY and "old_tool" not in tools.REGISTRY
    entry = next(a for a in doctor.report()["applied"] if a["id"] == "tool-unused-old_tool")
    doctor.undo(entry["key"])                                   # …and Undo restores it
    assert "old_tool" in tools.REGISTRY
    doctor.apply(promo["id"])                                   # promotion is your decision (one click), never automatic
    assert any(a["custom"] for a in factory.custom())
    for n in ("old_tool",):
        tools.REGISTRY.pop(n, None)
    for a in factory.custom():
        factory.retire(a["id"])
