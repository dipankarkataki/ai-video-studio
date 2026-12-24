"""Unattended work pays only for a step of a video that you approved, up to what you approved for it."""
import importlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.core import costs
from app.core.errors import BudgetStop
from app import pipeline
from app.api import autopilot, spend
from app.pipeline import jobs, saved
from app.studio import autonomy, growth, missing_sounds, paid_steps, prefs, revive, storage, trends, youtube


@pytest.fixture
def draft(studio):
    autonomy.set_autonomy_enabled(True)
    prefs.save({"AUTONOMY_DAILY_USD": 50, "AUTONOMY_MONTHLY_USD": 50, "BUDGET_STOP": False})
    storage.create_project("draft", {"autonomy_job": "job", "settings": {}, "stage": "script"})
    return "draft"


def unattended(step, usd, slug="draft"):
    """One paid call as the studio's own work would send it."""
    tokens = costs.project.set(slug), costs.step.set(step), costs.autonomy_spend.set(True)
    try:
        return costs.reserve("text", usd)
    finally:
        costs.autonomy_spend.reset(tokens[2])
        costs.step.reset(tokens[1])
        costs.project.reset(tokens[0])


def settle(slug):
    for _ in range(600):
        if not jobs.busy(slug):
            return storage.load(slug)
        time.sleep(0.05)
    raise TimeoutError(slug)


def test_unapproved_step_is_stopped_before_anything_is_sent_or_recorded(draft):
    with pytest.raises(BudgetStop, match="Waiting for your approval"):
        unattended("images", 0.2)
    assert list(costs.entries()) == []
    wait = paid_steps.waiting(storage.load(draft))
    assert wait["step"] == "images" and wait["need"] == 0.2
    assert paid_steps.status(draft)["waiting"]["suggested"] >= 0.4


def test_approved_step_runs_up_to_its_amount_and_no_other_step(draft):
    with pytest.raises(BudgetStop):
        unattended("images", 0.2)
    paid_steps.approve(draft, "images", 0.5, confirm=True)
    assert paid_steps.waiting(storage.load(draft)) is None
    unattended("images", 0.2)
    unattended("images", 0.3)
    with pytest.raises(BudgetStop, match="would be passed"):
        unattended("images", 0.1)
    with pytest.raises(BudgetStop, match="'voice' has not been approved"):
        unattended("voice", 0.01)
    assert round(sum(e["usd"] for e in costs.entries()), 4) == 0.5
    assert paid_steps.status(draft)["steps"] == [{"step": "images", "approved_usd": 0.5, "counted": 0.5}]


def test_taking_the_approval_back_stops_the_step_again(draft):
    paid_steps.approve(draft, "images", 1, confirm=True)
    unattended("images", 0.2)
    paid_steps.approve(draft, "images", None, confirm=True)
    with pytest.raises(BudgetStop, match="has not been approved"):
        unattended("images", 0.2)


def test_only_your_own_confirmed_click_approves(draft):
    with pytest.raises(ValueError):
        paid_steps.approve(draft, "images", 1)
    for flag in (costs.automatic, costs.autonomy_spend):
        token = flag.set(True)
        try:
            with pytest.raises(PermissionError):
                paid_steps.approve(draft, "images", 1, confirm=True)
        finally:
            flag.reset(token)
    token = jobs.BY.set("autopilot")
    try:
        with pytest.raises(PermissionError):
            paid_steps.approve(draft, "images", 1, confirm=True)
    finally:
        jobs.BY.reset(token)
    assert paid_steps.status(draft)["steps"] == []


def test_unattended_work_outside_a_video_cannot_pay(draft):
    token = costs.autonomy_spend.set(True)
    try:
        with pytest.raises(BudgetStop, match="belongs to no video"):
            costs.reserve("text", 0.01)
    finally:
        costs.autonomy_spend.reset(token)
    assert list(costs.entries()) == []


def test_your_own_work_is_not_asked(draft):
    token = costs.project.set(draft)
    try:
        costs.reserve("text", 0.2)
    finally:
        costs.project.reset(token)
    assert len(list(costs.entries())) == 1


def test_calls_at_the_same_moment_cannot_pass_the_approved_amount(draft):
    paid_steps.approve(draft, "images", 1, confirm=True)

    def one(_):
        try:
            unattended("images", 0.3)
            return True
        except BudgetStop:
            return False
    with ThreadPoolExecutor(8) as pool:
        sent = list(pool.map(one, range(12)))
    assert sum(sent) == 3
    assert round(sum(e["usd"] for e in costs.entries()), 4) == 0.9


def test_unattended_ceilings_still_hold_for_an_approved_step(draft):
    prefs.save({"AUTONOMY_DAILY_USD": 1})
    paid_steps.approve(draft, "images", 10, confirm=True)
    unattended("images", 0.8)
    with pytest.raises(BudgetStop, match="daily spending ceiling"):
        unattended("images", 0.3)
    autonomy.set_autonomy_enabled(False)
    with pytest.raises(BaseException, match="disabled"):
        unattended("images", 0.01)


def test_unattended_job_pauses_then_runs_after_your_approval(draft):
    sent = []

    def work():
        costs.reserve("text", 0.2)
        sent.append(True)

    def queue():
        token = costs.autonomy_spend.set(True)
        try:
            assert jobs.submit(draft, "images", work)
        finally:
            costs.autonomy_spend.reset(token)
    queue()
    d = settle(draft)
    assert sent == [] and d["job"]["state"] == "paused"
    assert "Waiting for your approval" in d["job"]["message"]
    assert paid_steps.brief(d)["waiting"]["step"] == "images"
    paid_steps.approve(draft, "images", 1, confirm=True)
    queue()
    d = settle(draft)
    assert sent == [True] and d["job"]["state"] == "done"
    assert paid_steps.brief(d) == {"waiting": None}


def test_a_waiting_video_keeps_its_place_so_no_new_one_is_commissioned(draft, monkeypatch):
    storage.update(draft, lambda d: d.update(settings={"autopilot": True}, job={"state": "paused"}))
    with pytest.raises(BudgetStop):
        unattended("images", 0.2)
    monkeypatch.setattr(autonomy, "_candidates", lambda *a, **k: pytest.fail("looked for a new video"), raising=False)
    monkeypatch.setattr(autonomy.config, "STILLS_MODE", True)
    assert not autonomy.commission_next_video("channel")


def test_api_shows_the_wait_and_takes_your_approval(draft):
    from app import main
    client = TestClient(main.app, base_url="http://127.0.0.1:8000")
    with pytest.raises(BudgetStop):
        unattended("images", 0.2)
    assert client.get(f"/api/projects/{draft}").json()["paid_steps"]["waiting"]["step"] == "images"
    assert client.post(f"/api/projects/{draft}/paid-steps", json={"step": "images", "max_usd": 1}).status_code == 409
    r = client.post(f"/api/projects/{draft}/paid-steps", json={"step": "images", "max_usd": 1, "confirm": True})
    assert r.status_code == 200 and r.json()["waiting"] is None
    assert client.get(f"/api/projects/{draft}/paid-steps").json()["steps"][0]["approved_usd"] == 1
    unattended("images", 0.2)


def test_approve_and_continue_resumes_as_the_studios_own_work(draft, monkeypatch):
    from app import main, pipeline
    seen = []
    monkeypatch.setattr(pipeline, "resume", lambda slug, paid=False: seen.append((paid, costs.autonomy_spend.get())) or "images")
    storage.update(draft, lambda d: d.update(job={"state": "paused"}))
    client = TestClient(main.app, base_url="http://127.0.0.1:8000")
    r = client.post(f"/api/projects/{draft}/paid-steps", json={"step": "images", "max_usd": 1, "confirm": True, "resume": True})
    assert r.status_code == 200 and r.json()["resumed"] == "images"
    assert seen == [(True, True)]


def test_approval_continues_the_step_that_waited_not_the_stage_before_it(draft, monkeypatch):
    from app import main, pipeline
    ran = []
    monkeypatch.setattr(pipeline, "run_research", lambda slug: ran.append("research"))
    monkeypatch.setattr(pipeline, "write_script", lambda slug: (costs.reserve("text", 0.2), ran.append("script")))
    storage.update(draft, lambda d: d.update(stage="research"))          # research approved: the stage moves with the script
    token = costs.autonomy_spend.set(True)
    try:
        assert jobs.submit(draft, "script", pipeline.Call("write_script", draft))
    finally:
        costs.autonomy_spend.reset(token)
    assert settle(draft)["job"]["state"] == "paused" and ran == []
    client = TestClient(main.app, base_url="http://127.0.0.1:8000")
    r = client.post(f"/api/projects/{draft}/paid-steps", json={"step": "script", "max_usd": 1, "confirm": True, "resume": True})
    assert r.status_code == 200 and r.json()["resumed"] == "script"
    d = settle(draft)
    assert ran == ["script"] and d["job"]["state"] == "done" and not d.get("saved_queue")
    assert [e["step"] for e in costs.entries()] == ["script"]


def test_a_wait_on_a_video_you_made_yourself_is_shown_too(studio):
    autonomy.set_autonomy_enabled(True)
    prefs.save({"AUTONOMY_DAILY_USD": 50, "AUTONOMY_MONTHLY_USD": 50, "BUDGET_STOP": False})
    storage.create_project("mine", {"settings": {}, "stage": "done"})
    assert paid_steps.brief(storage.load("mine")) is None
    with pytest.raises(BudgetStop):
        unattended("horizon post-mortem", 0.1, "mine")
    assert paid_steps.brief(storage.load("mine"))["waiting"]["step"] == "horizon post-mortem"
    paid_steps.approve("mine", "horizon post-mortem", 1, confirm=True)
    unattended("horizon post-mortem", 0.1, "mine")


def test_approval_past_the_first_step_of_a_stage_resumes_from_the_checkpoint(draft, monkeypatch):
    from app import main, pipeline
    asked = []
    monkeypatch.setattr(pipeline, "resume", lambda slug, paid=False: asked.append(slug) or "test image")
    monkeypatch.setattr(pipeline, "plan_and_test_image", lambda slug: costs.reserve("text", 0.2))
    storage.update(draft, lambda d: d.update(stage="test_image"))
    token = costs.autonomy_spend.set(True)
    try:
        assert jobs.submit(draft, "test image", pipeline.Call("plan_and_test_image", draft))
    finally:
        costs.autonomy_spend.reset(token)
    assert settle(draft)["job"]["state"] == "paused"
    client = TestClient(main.app, base_url="http://127.0.0.1:8000")
    r = client.post(f"/api/projects/{draft}/paid-steps", json={"step": "test image", "max_usd": 1, "confirm": True, "resume": True})
    assert r.json()["resumed"] == "test image" and asked == [draft]


def test_an_unattended_video_request_waits_for_your_yes_too(studio):
    autonomy.set_autonomy_enabled(True)
    storage.create_project("clip", {"settings": {}, "autonomy_job": "j"})
    project, unattended = costs.project.set("clip"), costs.autonomy_spend.set(True)
    step = costs.step.set("videos")
    try:
        with pytest.raises(BudgetStop, match="not been approved"):
            costs.open_request("veo", 1.0, request_type="clip", attempt=1, shot="1a", fingerprint="f")
        assert not costs.video_requests()
    finally:
        costs.step.reset(step)
        costs.autonomy_spend.reset(unattended)
        costs.project.reset(project)


@pytest.mark.parametrize("flag", [costs.automatic, costs.own_accord])
def test_work_the_studio_starts_by_itself_on_your_video_waits_for_your_yes(studio, flag):
    storage.create_project("mine", {"settings": {"autopilot": True}})
    project, token = costs.project.set("mine"), flag.set(True)
    step = costs.step.set("script")
    try:
        with pytest.raises(BudgetStop, match="not been approved"):
            costs.reserve("text", 0.1)
        with pytest.raises(PermissionError):
            paid_steps.approve("mine", "script", 1, confirm=True)
        costs.project.set("bhim:nothing")
        with pytest.raises(BudgetStop, match="belongs to no video"):
            costs.reserve("text", 0.1)
    finally:
        costs.step.reset(step)
        flag.reset(token)
        costs.project.reset(project)
    paid_steps.approve("mine", "script", 1, confirm=True)
    project, token, step = costs.project.set("mine"), flag.set(True), costs.step.set("script")
    try:
        costs.reserve("text", 0.1)                                   # the autonomy switch plays no part
    finally:
        costs.step.reset(step)
        flag.reset(token)
        costs.project.reset(project)


def test_a_part_shows_the_step_its_long_video_waits_on(studio):
    storage.create_project("long", {"settings": {}, "approvals": {"paid_wait": {"step": "script", "need": 0.1}}})
    storage.create_project("long-1", {"settings": {}, "part_of": {"id": "long", "k": 1}})
    assert paid_steps.brief(storage.load("long-1")) == {"waiting": {"step": "script", "need": 0.1}}


@pytest.mark.parametrize("saved_before_the_flag", [False, True])
def test_a_held_autopilot_step_is_approved_then_continued(studio, monkeypatch, saved_before_the_flag):
    storage.create_project("mine", {"stage": "script", "queue_paused": True, "settings": {"autopilot": True}})
    paid = []

    def write(slug):
        costs.reserve("text", 0.1)
        paid.append(True)

    monkeypatch.setattr(pipeline, "write_script", write)
    monkeypatch.setattr(importlib.import_module("app.pipeline.resume"), "write_script", write)
    monkeypatch.setattr(autopilot, "_next", lambda slug, d: jobs.submit(slug, "script", saved.Call("write_script", slug)))
    autopilot.advance("mine")                                       # held: the queue is paused
    settle("mine")
    if saved_before_the_flag:
        storage.update("mine", lambda d: [d["saved_queue"][0].pop("own_accord")] and None)
    jobs.continue_queue("mine")
    d = settle("mine")
    assert not paid and d["job"]["state"] == "paused" and d["approvals"]["paid_wait"]["step"] == "script"

    monkeypatch.setattr(autopilot, "_next", lambda slug, d: None)
    spend.paid_steps_approve("mine", spend.StepApproval(step="script", max_usd=1, confirm=True, resume=True))
    studio.wait("mine")
    assert paid == [True]


def test_an_auto_resumed_chat_is_started_as_the_studios_own_work(studio, monkeypatch):
    from app.bhim import orchestrator
    from app.bhim import store as chats

    monkeypatch.setattr(chats, "list_sessions", lambda: [{"id": "c"}])
    monkeypatch.setattr(chats, "load", lambda sid: {"turn": {"state": "error", "interrupted": True, "at": time.time()}})
    monkeypatch.setattr(chats, "update", lambda sid, fn: None)
    stopped = []

    def post(sid, *args, **kwargs):
        with pytest.raises(BudgetStop, match="belongs to no video"):
            costs.reserve("text", 0.1)
        stopped.append(sid)

    monkeypatch.setattr(orchestrator, "post_message", post)
    revive.chats()
    assert stopped == ["c"]


def test_background_growth_sync_never_buys_an_analysis(studio, monkeypatch):
    monkeypatch.setattr(youtube, "accounts", lambda: [{"id": "a"}])
    monkeypatch.setattr(youtube, "connected", lambda: True)
    monkeypatch.setattr(youtube, "data", lambda: {"synced_at": 0, "videos": [{"published": "2026-01-01"}]})
    synced = []
    monkeypatch.setattr(youtube, "sync", lambda *a: synced.append(True))
    monkeypatch.setattr(growth, "analyze", lambda *a: pytest.fail("paid analysis"))
    monkeypatch.setattr(trends, "scan", lambda *a: pytest.fail("paid demand map"))
    assert "synced" in growth.autopilot_tick() and synced


def test_background_voice_refresh_does_not_pay_to_rate_voices(studio, tmp_path, monkeypatch):
    from app.ai import llm, voices

    voice = {"id": "v", "name": "v", "gender": "male", "pitch": "low", "age": 40, "persona": "", "description": "deep"}
    monkeypatch.setattr(voices, "CACHE", tmp_path / "voices.json")
    monkeypatch.setattr(voices, "_data", None)
    monkeypatch.setattr(voices, "_fetch", lambda: [dict(voice)])
    asked = []

    def rate(*a, **k):
        costs.reserve("text", 0.01)
        asked.append(True)
        return {"voices": [{"id": "v", "trait": "deep", "fit": {"horror": 9}}]}

    monkeypatch.setattr(llm, "_json", rate)
    thread = threading.Thread(target=voices._safe_refresh)
    thread.start()
    thread.join(30)
    assert not asked and voices.data()["voices"][0]["estimated"]
    voices.refresh(force=True)                                   # your own refresh rates them
    assert asked and voices.data()["voices"][0]["fit"] == {"horror": 9}


@pytest.mark.parametrize("opened", ["long", "long-1"])
def test_approving_on_a_long_video_continues_every_part_that_waited(studio, monkeypatch, opened):
    storage.create_project("long", {"kind": "series", "settings": {},
                                    "series": {"parts": [{"k": 1, "slug": "long-1"}, {"k": 2, "slug": "long-2"}]}})
    steps, paid = {"long-1": "script", "long-2": "voice"}, []
    for k, slug in enumerate(steps, 1):
        storage.create_project(slug, {"stage": "script", "settings": {}, "part_of": {"id": "long", "k": k}})

    def write(slug):
        costs.step.set(steps[slug])
        costs.reserve("text", 0.1)
        paid.append(slug)

    monkeypatch.setattr(pipeline, "write_script", write)
    monkeypatch.setattr(importlib.import_module("app.pipeline.resume"), "write_script", write)
    for slug in steps:
        token = costs.own_accord.set(True)
        try:
            jobs.submit(slug, "script", saved.Call("write_script", slug))
        finally:
            costs.own_accord.reset(token)
        settle(slug)

    def approve(slug):
        step = paid_steps.brief(storage.load(slug))["waiting"]["step"]
        spend.paid_steps_approve(slug, spend.StepApproval(step=step, max_usd=1, confirm=True, resume=True))
        for part in steps:
            settle(part)
        return step

    first = approve(opened)
    assert paid == [slug for slug, step in steps.items() if step == first]     # the other part was not restarted
    approve(opened)                                                            # and still has its card
    assert sorted(paid) == ["long-1", "long-2"]
    long = storage.load("long")
    assert long["series"]["parts"] and len(long["approvals"]["paid_steps"]) == 2


def test_approving_the_sound_search_searches_instead_of_redoing_the_stage(studio, monkeypatch):
    storage.create_project("mine", {"stage": "voice", "settings": {"autopilot": True}, "script": {"scenes": []}})
    searched = []

    def find(wanted):
        costs.step.set("sounds")
        costs.reserve("text", 0.1)
        searched.append(wanted)
        return "Found"

    monkeypatch.setattr(missing_sounds, "listing", lambda: [{"sound": "owl", "videos": [{"slug": "mine"}]}])
    monkeypatch.setattr(missing_sounds, "find_similar", find)
    monkeypatch.setattr(autopilot, "_next", autopilot._find_sounds)
    monkeypatch.setattr(pipeline, "resume", lambda *a, **k: pytest.fail("redid the stage"))
    autopilot.advance("mine")
    assert settle("mine")["job"]["state"] == "paused" and not searched

    monkeypatch.setattr(autopilot, "_next", lambda slug, d: None)
    spend.paid_steps_approve("mine", spend.StepApproval(step="sounds", max_usd=1, confirm=True, resume=True))
    settle("mine")
    assert searched == [["owl"]]


def test_parts_waiting_for_the_same_sound_search_it_once(studio, monkeypatch):
    searched, filled = [], []

    def find(wanted):
        if not filled:
            time.sleep(0.2)
            searched.append(wanted)
            filled.append(True)
        return "Found"

    monkeypatch.setattr(missing_sounds, "find_similar", find)
    for slug in ("a", "b"):
        storage.create_project(slug, {"settings": {}})
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda slug: autopilot.search_sounds(slug, ["owl"]), ("a", "b")))
    assert searched == [["owl"]]
