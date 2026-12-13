"""PE1: every paid call is held in the ledger before it is sent, and enforced limits can't be passed.

The real google-genai client is used over a fake network, so these count the requests that would reach Google."""
import base64
import io
import json
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types
from PIL import Image

from app.ai import batch_images, gemini
from app.core import cancel, config, costs, tasks
from app.core.errors import BudgetStop, QuotaExhausted, VideoOutcomeUnknown
from app.pipeline import jobs
from app.studio import prefs, storage

ROOT = Path(__file__).resolve().parent.parent
MODEL = "gemini-text-test"
USAGE = {"promptTokenCount": 100, "candidatesTokenCount": 50}
ANSWER = {"candidates": [{"content": {"role": "model", "parts": [{"text": "ok"}]}, "finishReason": "STOP"}],
          "usageMetadata": USAGE}


class Net:
    """Each request takes the next answer: "ok", a status code, an exception class or (code, json)."""

    def __init__(self):
        self.answers, self.sent, self.delay = [], [], 0.0
        self.lock = threading.Lock()

    def __call__(self, request):
        with self.lock:
            self.sent.append(request)
            a = self.answers.pop(0) if self.answers else "ok"
        time.sleep(self.delay)
        if isinstance(a, type) and issubclass(a, BaseException):
            raise a("boom", request=request) if issubclass(a, httpx.HTTPError) else a()
        if a == "ok":
            return httpx.Response(200, json=ANSWER)
        code, body = a if isinstance(a, tuple) else (a, {"error": {"code": a, "message": "no"}})
        return httpx.Response(code, json=body)


@pytest.fixture
def net(monkeypatch, tmp_path):
    n = Net()
    monkeypatch.setattr(costs, "DIR", tmp_path / "costs")
    monkeypatch.setattr(gemini, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gemini, "_client", None)
    monkeypatch.setattr(gemini, "_video_client", None)
    monkeypatch.setattr(gemini, "_http_client", lambda: httpx.Client(transport=httpx.MockTransport(n)))
    monkeypatch.setattr(cancel, "sleep", lambda s: None)
    costs.project.set("p1")
    yield n
    costs.project.set(None)


@pytest.fixture
def limits(monkeypatch):
    """Switch enforcement on: limits(month=…, job=…)."""
    real, chosen = prefs.value, {}
    monkeypatch.setattr(prefs, "value", lambda k: chosen.get(k, real(k)))

    def set_(month=0.0, job=0.0, on=True):
        chosen.update(BUDGET_STOP=on, MONTHLY_BUDGET_USD=month, MAX_JOB_USD=job)
    return set_


def cfg(**kw):
    return types.GenerateContentConfig(max_output_tokens=1000, **kw)


def ask(model=MODEL, text="hello"):
    return gemini.client().models.generate_content(model=model, contents=text, config=cfg())


def most():
    return costs.bound(MODEL, "hello", cfg())[0]


def actual():
    return costs.price("text", 100, 50)


def total():
    return sum(e["usd"] for e in costs.entries())


def outcomes():
    return [e["outcome"] for e in costs.entries() if e.get("hold_id")]


def near(x):
    return pytest.approx(x, abs=2e-6)


# ------------------------------------------------------------------ holding and settling

def test_switched_off_still_holds_and_settles(net, limits):
    limits(month=0.000001, job=0.000001, on=False)
    ask()
    lines = list(costs.lines())
    assert [x["outcome"] for x in lines] == ["reserved", "charged"]
    assert lines[0]["usd"] == near(most()) and total() == near(actual())
    s = costs.summary()
    assert s["calls"] == 1 and s["usd"] == near(round(actual(), 4)) and len(net.sent) == 1


def test_the_hold_is_written_before_the_request_is_sent(net, monkeypatch):
    seen = []
    monkeypatch.setattr(net, "answers", [])
    real = net.__call__

    def look(request):
        seen.append([x["outcome"] for x in costs.lines()])
        return real(request)
    monkeypatch.setattr(gemini, "_http_client", lambda: httpx.Client(transport=httpx.MockTransport(look)))
    ask()
    assert seen == [["reserved"]]


@pytest.mark.parametrize("answer", [400, 401, 403, 404, httpx.ConnectError])
def test_refused_or_never_sent_is_released(net, limits, answer):
    limits(month=100)
    net.answers = [answer]
    with pytest.raises(Exception):
        ask()
    assert total() == near(0) and outcomes() == []      # surely free: not even counted as a call
    assert [x["outcome"] for x in costs.lines()] == ["reserved", "released"]


@pytest.mark.parametrize("answer", [408, 409, 429, 500, 502, 503, 504, httpx.ReadTimeout, httpx.ReadError,
                                    httpx.RemoteProtocolError, KeyboardInterrupt, (200, {"candidates": []}),
                                    (200, {"candidates": [], "usageMetadata": {}})])
def test_anything_else_keeps_the_whole_hold(net, limits, answer):
    limits(month=100)
    net.answers = [answer]
    try:
        ask()
    except BaseException:  # noqa: BLE001 - KeyboardInterrupt stands for the program dying mid-call
        pass
    assert outcomes() == ["uncertain"] and total() == near(most()) and len(net.sent) == 1


def test_a_crash_leaves_the_hold_counted(net, limits):
    costs.reserve(MODEL, 3.0)                          # and the program dies here
    costs._live.clear()                                # a new process remembers nothing
    assert total() == 3.0 and outcomes() == ["reserved"]
    limits(month=3.5)
    with pytest.raises(BudgetStop):
        ask(text="x" * 200_000)
    assert net.sent == []


def test_each_retry_holds_again(net):
    net.answers = [503, 429, "ok"]
    gemini._retry(ask)
    assert len(net.sent) == 3 and outcomes() == ["uncertain", "uncertain", "charged"]
    assert total() == near(2 * most() + actual())


def test_retries_stop_at_the_limit(net, limits):
    limits(month=2.5 * most())
    net.answers = [503] * 9
    with pytest.raises(BudgetStop):
        gemini._retry(ask)
    assert len(net.sent) == 2 and total() <= 2.5 * most()


def test_the_library_itself_never_repeats_a_call(net):
    net.answers = [503] * 9
    with pytest.raises(Exception):
        ask()
    assert len(net.sent) == 1


# ------------------------------------------------------------------ month and job limits

def test_month_limit_refuses_before_sending(net, limits):
    limits(month=most() * 0.9)
    with pytest.raises(BudgetStop, match="monthly budget") as e:
        ask()
    assert e.value.scope == "month" and net.sent == [] and list(costs.lines()) == []


def test_past_spending_counts(net, limits):
    costs.record(MODEL, usd=9.99)
    limits(month=10)
    with pytest.raises(BudgetStop):
        ask()
    assert net.sent == []


@pytest.mark.parametrize("workers,fits", [(2, 1), (8, 3)])
def test_parallel_calls_cannot_share_the_same_money(net, limits, workers, fits):
    limits(month=most() * (fits + 0.5))
    net.delay, net.answers = 0.3, [httpx.ReadTimeout] * workers     # lost answers: nothing is given back
    results = []

    def one(_):
        costs.project.set("p1")
        try:
            ask()
        except BudgetStop:
            results.append("stopped")
        except Exception:  # noqa: BLE001
            results.append("sent")
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, range(workers)))
    assert len(net.sent) == fits and results.count("stopped") == workers - fits
    assert total() == near(fits * most())


def test_two_processes_cannot_share_the_same_money(tmp_path):
    """Another program using the same ledger (a command-line tool, a second studio) waits its turn too."""
    code = """
import sys, time
from pathlib import Path
from app.core import costs
from app.core.errors import BudgetStop
from app.studio import prefs
costs.DIR = Path(sys.argv[1])
costs._limits = lambda: (True, 10.0, 0.0)
while time.time() < float(sys.argv[2]): time.sleep(0.01)
for _ in range(20):
    try: costs.reserve("gemini-text-test", 1.0)
    except BudgetStop: pass
"""
    at = str(time.time() + 3)
    procs = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path / "c"), at], cwd=ROOT) for _ in range(4)]
    assert [p.wait(60) for p in procs] == [0] * 4
    rows = [json.loads(x) for f in (tmp_path / "c").glob("*.jsonl") for x in f.read_text().splitlines()]
    assert len(rows) == 10 and sum(r["usd"] for r in rows) == 10.0


def test_job_limit_is_per_job(net, limits):
    limits(job=most() * 1.5)
    net.answers = [httpx.ReadTimeout]
    with costs.job("one"):
        with pytest.raises(Exception):
            ask()
        with pytest.raises(BudgetStop, match="limit for one job"):
            ask()
        with costs.job("another"):                     # work started from a job is its own job
            ask()
    assert len(net.sent) == 2


def test_a_resumed_job_gets_no_fresh_allowance(net, limits):
    limits(job=most() * 1.5)
    net.answers = [httpx.ReadTimeout]
    with costs.job("step") as first:
        with pytest.raises(Exception):
            ask()
    with costs.job("step", first.id, seed=True):
        with pytest.raises(BudgetStop):
            ask()
    with costs.job("step"):                            # you pressing Resume is a new job
        ask()


def test_an_unreadable_ledger_line_stops_paid_work_only_when_enforcing(net, limits):
    ask()
    with costs._file(time.time()).open("a") as f:
        f.write('{"usd": 5, broken')
    limits(month=100, on=False)
    ask()                                              # recorded on a new line, the damaged one left alone
    assert len(list(costs.lines())) == 4
    limits(month=100)
    with pytest.raises(BudgetStop, match="unreadable"):
        ask()
    assert len(net.sent) == 2


def test_if_the_hold_cannot_be_written_nothing_is_sent(net, monkeypatch, tmp_path):
    (tmp_path / "file").write_text("x")
    monkeypatch.setattr(costs, "DIR", tmp_path / "file" / "costs")
    with pytest.raises(OSError):
        ask()
    assert net.sent == []


# ------------------------------------------------------------------ video

@pytest.fixture
def video(net, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "STILLS_MODE", False)
    monkeypatch.setattr(gemini, "VEO_MODEL", "gemini-omni-test")
    p = tmp_path / "start.png"
    Image.new("RGB", (16, 9)).save(p)
    return lambda shot="1a": gemini.video("push in", p, 4, tmp_path / f"{shot}.mp4", shot_id=shot)


CLIP = {"id": "int_1", "status": "completed", "steps": [{"type": "model_output", "content": [
    {"type": "video", "mime_type": "video/mp4", "data": base64.b64encode(b"mp4").decode()}]}]}
PRICE = 4 * config.VEO_PRICE_PER_SECOND


def test_video_obeys_the_month_and_job_limits(net, limits, video):
    limits(month=PRICE * 1.5)
    net.answers = [(200, CLIP)]
    video("1a")
    with pytest.raises(BudgetStop):
        video("1b")
    assert len(net.sent) == 1 and total() == near(PRICE) and costs.unresolved() == []
    limits(job=PRICE * 0.5)
    with costs.job("videos"), pytest.raises(BudgetStop):
        video("1c")
    assert len(net.sent) == 1


def test_a_429_video_stays_counted_and_its_retry_must_fit(net, limits, video):
    limits(month=PRICE * 1.5)
    net.answers = [429, (200, CLIP)]
    with pytest.raises(BudgetStop):
        video()
    assert len(net.sent) == 1 and total() == near(PRICE)


def test_unknown_video_is_counted_and_not_resent(net, limits, video):
    limits(month=100)
    net.answers = [503]
    with costs.job("videos") as j, pytest.raises(VideoOutcomeUnknown):
        video()
    assert total() == near(PRICE) and j.usd == near(PRICE)


# ------------------------------------------------------------------ economy batches

ITEMS = [{"key": k, "prompt": "a tree", "refs": [], "aspect": "16:9"} for k in ("a", "b", "c", "d")]


@pytest.fixture
def batch(monkeypatch, tmp_path):
    """A fake batch service; rows = what the finished batch returns."""
    monkeypatch.setattr(costs, "DIR", tmp_path / "costs")
    costs.project.set("p1")

    class Service:
        created, rows, fail = 0, [], None

        class files:
            @staticmethod
            def upload(**k):
                return type("F", (), {"name": "up"})

            @staticmethod
            def download(**k):
                return "\n".join(json.dumps(r) for r in Service.rows).encode()

        class batches:
            @staticmethod
            def create(**k):
                if Service.fail:
                    raise Service.fail
                Service.created += 1
                return type("J", (), {"name": "batches/1"})

            @staticmethod
            def cancel(**k):
                pass
    monkeypatch.setattr(gemini, "client", lambda: Service)
    monkeypatch.setattr(batch_images, "status", lambda n: {"ok": True, "file": "f", "state": "JOB_STATE_SUCCEEDED"})
    yield Service
    costs.project.set(None)


def row(key, priced=True):
    png = io.BytesIO()
    Image.new("RGB", (16, 9)).save(png, "PNG")
    resp = {"candidates": [{"content": {"parts": [{"inlineData": {"data": base64.b64encode(png.getvalue()).decode()}}]}}]}
    if priced:
        resp["usageMetadata"] = {"promptTokenCount": 100, "candidatesTokenCount": 1000}
    return {"key": key, "response": resp}


ONE = costs.price("image", 100, 1000) * batch_images.BATCH_DISCOUNT


def test_a_batch_is_held_when_sent_and_settled_when_collected(batch):
    batch_images.submit(ITEMS, "x")
    held = total()
    assert held == near(batch_images._bound(ITEMS)) and outcomes() == ["batch-open"]
    costs._live.clear()                                # a restart between sending and collecting
    batch.rows = [row(k) for k in "abcd"]
    batch_images.results("batches/1")
    batch_images.results("batches/1")                  # collected twice: settled once
    assert total() == near(4 * ONE) and total() < held and outcomes() == ["charged"]


def test_pictures_without_usage_keep_their_share(batch):
    batch_images.submit(ITEMS, "x")
    held = total()
    batch.rows = [row("a"), row("b", priced=False), {"key": "c", "error": {"message": "x"}}]     # d is missing
    batch_images.results("batches/1")
    assert total() == near(ONE + held * 3 / 4)


def test_a_cancelled_batch_stays_counted(batch):
    batch_images.submit(ITEMS, "x")
    held = total()
    batch_images.cancel("batches/1")
    assert total() == near(held) and outcomes() == ["uncertain"]


@pytest.mark.parametrize("error,kept", [(httpx.ReadError("x"), True), (httpx.ConnectError("x"), False)])
def test_a_batch_that_failed_to_start(batch, error, kept):
    batch.fail = error
    with pytest.raises((Exception, QuotaExhausted)):
        batch_images.submit(ITEMS, "x")
    assert (total() > 0) is kept


def test_a_batch_that_does_not_fit_is_not_sent(batch, limits):
    limits(month=batch_images._bound(ITEMS) * 0.9)
    with pytest.raises(BudgetStop):
        batch_images.submit(ITEMS, "x")
    assert batch.created == 0 and total() == 0


def test_a_stop_while_checking_batch_pictures_loses_none_of_them(studio, monkeypatch):
    from app.api import approvals, projects
    from app.api.schemas import NewProject
    from app.pipeline import images
    slug = projects.create(NewProject(topic="economy", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    approvals.approve_script(slug)
    studio.wait(slug)
    approvals.approve_voice(slug)
    studio.wait(slug)
    ids = [s["id"] for s in storage.all_shots(storage.load(slug))]
    png = io.BytesIO()
    Image.new("RGB", (64, 36), (1, 2, 3)).save(png, "PNG")
    monkeypatch.setattr(batch_images, "submit", lambda items, label: "batches/x")
    monkeypatch.setattr(batch_images, "status", lambda n: {"done": True, "ok": True, "succeeded": 1, "state": "OK"})
    monkeypatch.setattr(batch_images, "results", lambda n: {k: png.getvalue() for k in ids})

    def stop(*a):
        raise BudgetStop("month", "the budget")
    monkeypatch.setattr(images, "inspect_and_fix", stop)
    with pytest.raises(BudgetStop):
        images.generate_images(slug, ids)
    d = storage.load(slug)
    assert all(storage.image_file(slug, storage.find_shot(d, i)).exists() for i in ids) and "image_batch" not in d


# ------------------------------------------------------------------ the stop reaches every kind of work

def stop_now(*a, **k):
    raise BudgetStop("month", "the monthly budget is used up")


def test_best_effort_blocks_cannot_swallow_it():
    assert not issubclass(BudgetStop, Exception)


def test_a_video_step_pauses_and_keeps_its_shots_pending(studio, monkeypatch):
    slug = storage.create_project("t", {"duration_min": 1})["slug"]
    storage.update(slug, lambda d: d.update(script={"scenes": [{"id": 1, "shots": [
        {"id": "1a", "image_status": "pending"}, {"id": "1b", "image_status": "pending"}]}]}))
    hooks = []
    monkeypatch.setattr(jobs, "AFTER_STEP", [hooks.append])     # Autopilot's way in

    def draw(slug, sid):
        jobs._update_shot(slug, sid, image_status="running")
        stop_now()
    jobs.submit(slug, "images", lambda: jobs._parallel(slug, ["1a", "1b"], draw, 2, "Drawing", "image_status"))
    end = time.time() + 30
    while jobs.busy(slug) and time.time() < end:
        time.sleep(0.05)
    d = storage.load(slug)
    assert d["job"]["state"] == "paused" and "budget" in d["job"]["message"] and not d["job"]["interrupted"]
    assert [s["image_status"] for s in storage.all_shots(d)] == ["pending", "pending"] and hooks == []


def test_a_background_task_stops():
    t = tasks.submit("t", "title", stop_now, key="budget-test")
    done = tasks.wait(t["id"])
    assert done["state"] == "stopped" and "budget" in done["message"]


def test_a_request_gets_a_plain_message(studio, monkeypatch):
    from app import main
    monkeypatch.setattr(gemini, "tts", stop_now)
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as c:
        r = c.post("/api/voice-preview", json={"voice": config.DEFAULT_VOICE, "text": "hi"})
    assert r.status_code == 409 and "budget" in r.json()["detail"]


def test_each_web_request_is_one_job(studio, monkeypatch):
    from app import main
    seen = []
    monkeypatch.setattr(gemini, "tts", lambda t, v, out: (seen.append(costs._job.get()), out.parent.mkdir(exist_ok=True),
                                                           out.write_bytes(b"w")))
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as c:
        for _ in range(2):
            c.post("/api/voice-preview", json={"voice": config.DEFAULT_VOICE, "text": "hi"})
    assert len({j.id for j in seen}) == 2


def test_sound_search_threads_keep_the_video_job_and_stop(studio, monkeypatch, tmp_path):
    from app.media import sfx
    monkeypatch.undo()                                 # the studio fixture fakes resolve_many
    from app.ai import llm
    monkeypatch.setattr(sfx, "library", lambda: [])
    monkeypatch.setattr(llm, "_json", lambda *a, **k: {"items": []})
    seen = []

    def fetch(desc, *a):
        seen.append((costs.project.get(), costs._job.get().id))
        stop_now()
    monkeypatch.setattr(sfx, "_fetch", fetch)
    costs.project.set("p-sound")
    with costs.job("assemble") as j, pytest.raises(BudgetStop):
        sfx.resolve_many(["thunder", "rain"])
    assert seen and set(seen) == {("p-sound", j.id)}


def test_front_desk_answers_with_the_reason(studio, monkeypatch):
    from app.ai import llm
    from app.bhim import frontdesk, orchestrator, store
    sid = store.new_session("x")["id"]
    monkeypatch.setattr(llm, "_json", stop_now)
    said, passed = [], []
    monkeypatch.setattr(orchestrator, "_say", lambda s, t, **k: said.append(t))
    monkeypatch.setattr(frontdesk, "_instruct", lambda *a: passed.append(a))
    frontdesk._handle(sid, "hello", [], time.time())
    assert "budget" in said[0] and passed == [] and store.load(sid)["replying"] == 0


def test_a_bhim_request_stops_whole(studio, monkeypatch):
    from app.bhim import orchestrator, store
    sid = store.new_session("x")["id"]
    ran, agents_id = [], orchestrator.agents.CONTENT
    monkeypatch.setattr(orchestrator, "_plan", lambda s: {"mode": "execute", "reply": "ok", "tasks": [
        {"key": k, "agent": agents_id, "objective": k, "instructions": "", "expected_output": "", "depends_on": d}
        for k, d in (("a", []), ("b", ["a"]))]})

    def run(*a, **k):
        ran.append(1)
        stop_now()
    monkeypatch.setattr(orchestrator.agents, "run", run)
    monkeypatch.setattr(orchestrator.agents, "get", lambda a: {"name": a})
    orchestrator.post_message(sid, "make something", [])
    end = time.time() + 30
    while time.time() < end and store.load(sid).get("turn", {}).get("state") != "error":
        time.sleep(0.05)
    d = store.load(sid)
    assert d["turn"]["state"] == "error" and not d["turn"]["interrupted"] and ran == [1]
    assert [t["status"] for t in d["tasks"]] == [orchestrator.FAILED, orchestrator.CANCELLED]
    assert "budget" in d["messages"][-1]["text"]


def test_an_agent_is_held_to_its_budget_call_by_call(net, limits):
    limits(month=100)
    with costs.meter("agent", cap=most() * 0.5):
        ask()                                          # text is checked on what is known before it runs
    with costs.meter("agent", cap=costs.price("image", 0, 100)):
        with pytest.raises(BudgetStop) as e:
            gemini.client().models.generate_content(model="gemini-image-test", contents="a cat")
    assert e.value.scope == "agent" and len(net.sent) == 1
    with costs.meter("agent", cap=0.0), pytest.raises(BudgetStop):
        ask()


@pytest.mark.parametrize("scope", ["job", "month"])
def test_the_agent_text_rule_never_loosens_the_month_or_job_limit(net, limits, scope):
    limits(**{"month": 100, scope: most() * 0.9})
    with costs.job("BHIM"), costs.meter("agent", cap=most() * 0.5):      # the agent's own check would let it through
        with pytest.raises(BudgetStop) as e:
            ask()
    assert e.value.scope == scope and net.sent == [] and list(costs.lines()) == []


def test_an_agent_can_pass_its_budget_by_one_text_call_only(net, limits):
    limits(month=100)
    net.answers = [(200, {**ANSWER, "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 1000}})]
    cap = costs.price("text", 100, 1000) / 2
    with costs.job("BHIM") as j, costs.meter("agent", cap=cap) as m:
        ask()                                          # its answer costs twice the agent's budget
        with pytest.raises(BudgetStop) as e:
            ask()
    assert e.value.scope == "agent" and len(net.sent) == 1 and m.usd > cap and j.usd == m.usd == near(total())


def test_an_agents_lost_text_call_is_held_in_full(net, limits):
    limits(month=100)
    net.answers = [httpx.ReadTimeout]
    with costs.meter("agent", cap=most() * 0.5) as m:
        with pytest.raises(Exception):
            ask()
        with pytest.raises(BudgetStop):
            ask()
    assert m.usd == near(most()) == total() and len(net.sent) == 1


def test_an_agents_budget_is_ignored_when_not_enforcing(net):
    with costs.meter("agent", cap=0.0):
        ask()
    assert len(net.sent) == 1


def test_an_agent_reports_its_own_budget_stop_and_passes_on_others(studio, monkeypatch):
    from app.bhim import agents, store
    sid = store.new_session("x")["id"]
    ctx = type("C", (), {"sid": sid, "agent": agents.CONTENT, "tools_used": [], "log": lambda self, s: None})()

    def raising(scope):
        def f(*a):
            raise BudgetStop(scope, "used up")
        return f
    monkeypatch.setattr(agents, "_run", raising("agent"))
    out = agents.run(agents.CONTENT, {"id": "t1"}, ctx, [])
    assert out["budget_stop"] and out["status"] == "failed"
    monkeypatch.setattr(agents, "_run", raising("month"))
    with pytest.raises(BudgetStop):
        agents.run(agents.CONTENT, {"id": "t1"}, ctx, [])


def test_nothing_is_thrown_away_when_the_budget_is_used_up(studio, limits):
    from app.api import approvals
    from app.api.schemas import Rejection
    slug = storage.create_project("t", {"duration_min": 1})["slug"]
    pic = storage.project_dir(slug) / "images" / "1a.png"
    pic.parent.mkdir(exist_ok=True)
    pic.write_bytes(b"paid picture")
    storage.update(slug, lambda d: d.update(stage="images", script={"scenes": [{"id": 1, "shots": [
        {"id": "1a", "image": "images/1a.png", "image_status": "done"}]}]}))
    costs.record(MODEL, usd=5)
    limits(month=5)
    with pytest.raises(BudgetStop):
        approvals.reject_image(slug, "1a", Rejection())
    assert pic.read_bytes() == b"paid picture"


def test_the_assistant_records_what_it_changed_before_a_stop(studio, monkeypatch):
    from app.studio import assistant
    slug = storage.create_project("t", {"duration_min": 1})["slug"]
    call = types.FunctionCall(name="noted", args={})
    answers = [type("R", (), {"function_calls": [call], "candidates": [type("C", (), {
        "content": types.Content(role="model", parts=[types.Part(function_call=call)])})]})]

    class Models:
        def generate_content(self, **k):
            return answers.pop() if answers else stop_now()
    monkeypatch.setattr(assistant, "client", lambda: type("G", (), {"models": Models()}))
    monkeypatch.setitem(assistant.TOOL_FUNCS, "noted", lambda s, a: "changed the title")
    with pytest.raises(BudgetStop):
        assistant.chat(slug, "rename it", [])
    d = storage.load(slug)
    assert d["assistant"][-1]["applied"] == ["changed the title"] and "budget" in d["assistant"][-1]["text"]


def test_the_doctor_never_sets_a_limit_by_itself(studio, limits):
    from app.studio import doctor
    costs.record(MODEL, usd=50)
    fix = lambda: next(f for f in doctor.check_budget([]) if f["id"] == "no-budget")["fix"]
    limits(on=False)
    assert fix()["auto"] is True
    limits(on=True)
    assert fix()["auto"] is False


def test_the_real_setting_is_off_by_default_and_switches_on(net):
    assert prefs.value("BUDGET_STOP") is False and prefs.value("MAX_JOB_USD") == 25 and not costs.enforced()
    prefs.save({"BUDGET_STOP": True, "MAX_JOB_USD": 0.000001})
    try:
        with costs.job("x"), pytest.raises(BudgetStop):
            ask()
        assert net.sent == []
    finally:
        prefs.save({"BUDGET_STOP": None, "MAX_JOB_USD": None})
    ask()
    assert len(net.sent) == 1


def test_only_an_automatic_resume_of_a_step_carries_its_spend(studio):
    slug = storage.create_project("t", {"duration_min": 1})["slug"]
    seen = []

    def run(automatic):
        def step():
            seen.append((costs._job.get().id, costs._job.get().usd))
            costs.record(MODEL, usd=2.0)
        token = costs.automatic.set(automatic)
        try:
            jobs.submit(slug, "voice", step)
        finally:
            costs.automatic.reset(token)
        end = time.time() + 30
        while jobs.busy(slug) and time.time() < end:
            time.sleep(0.05)
    run(False)
    run(True)
    run(False)
    assert seen[1] == (seen[0][0], 2.0) and seen[2][0] != seen[0][0] and seen[2][1] == 0


def test_a_starting_step_never_looks_idle(studio, monkeypatch):
    """Leaving the queue and being marked running are one write: no moment where neither is saved."""
    slug = storage.create_project("t", {"duration_min": 1})["slug"]
    real, seen = storage.update, []

    def watched(s, fn):
        d = real(s, fn)
        now = storage.load(s)
        seen.append((bool(now.get("queue")), (now.get("job") or {}).get("state")))
        return d
    monkeypatch.setattr(storage, "update", watched)
    jobs.submit(slug, "voice", lambda: None)
    end = time.time() + 30
    while jobs.busy(slug) and time.time() < end:
        time.sleep(0.05)
    done = next(i for i, (_, state) in enumerate(seen) if state == "done")
    assert all(queued or state == "running" for queued, state in seen[:done]), seen


def test_only_an_automatic_resume_of_a_chat_keeps_its_job(studio, monkeypatch):
    from app.bhim import orchestrator, store
    sid = store.new_session("x")["id"]
    monkeypatch.setattr(orchestrator.TURNS, "submit", lambda *a: None)
    ids = []
    for auto in (False, True, False):
        orchestrator.start_turn(sid, auto)
        ids.append(store.load(sid)["spend_id"])
    assert ids[0] == ids[1] != ids[2]


def test_the_spend_page_says_whether_the_budget_stops_work(studio, limits):
    from app import main
    limits(on=False)
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as c:
        assert c.get("/api/spend").json()["enforced"] is False
        limits(on=True)
        assert c.get("/api/spend").json()["enforced"] is True
    page = (ROOT / "static" / "js" / "pages.js").read_text(encoding="utf-8")
    assert 's.enforced ? " - over budget (paid work is stopped' in page


# ------------------------------------------------------------------ readers of the ledger

def test_cost_review_counts_each_call_once(net, video):
    from app.studio import cost_review
    ask()
    gemini.client().models.generate_content(model="gemini-image-test", contents="a cat")
    net.answers = [400]
    with pytest.raises(Exception):
        ask()
    net.answers = [(200, CLIP)]
    video()
    t = cost_review.totals()["p1"]
    assert (t["calls"], t["images"]) == (3, 1)


def test_the_database_copy_waits_for_an_open_batch(batch):
    costs.record(MODEL, usd=1)
    assert costs.open_since() is None
    batch_images.submit(ITEMS, "x")
    assert costs.open_since() == max(e["at"] for e in costs.entries())


def test_every_provider_call_goes_through_the_gate():
    """Text, picture and voice calls are gated on the client; video and batches have their own holds. New code that
    creates its own client, or calls another billed method, fails here."""
    allowed = {"genai.Client(": {"app/ai/gemini.py"}, ".generate_videos(": {"app/ai/gemini.py"},
               ".interactions.create(": {"app/ai/gemini.py"}, ".batches.create(": {"app/ai/batch_images.py"},
               ".embed_content(": set(), ".generate_images(model": set(), ".chats.create(": set(),
               ".live.connect(": set(), ".tunings.": set()}
    for f in (ROOT / "app").rglob("*.py"):
        src, name = f.read_text(encoding="utf-8"), f.relative_to(ROOT).as_posix()
        for call, files in allowed.items():
            assert call not in src or name in files, f"{name} calls {call} outside the spending gate"
        assert "AutomaticFunctionCallingConfig(disable=False" not in src
