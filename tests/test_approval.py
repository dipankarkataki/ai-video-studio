"""PE1.3: a video never spends past the amount you approved for it, and only you can approve or reconcile.

The real google-genai client is used over a fake network, so these count the requests that would reach Google."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx2 as httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from app.ai import batch_images, gemini
from app.api import projects
from app.api.schemas import NewProject
from app.core import config, costs
from app.core.errors import BudgetStop, VideoOutcomeUnknown
from app.pipeline import jobs
from app.studio import preflight, prefs, spend_approval, storage
from test_budget import CLIP, ITEMS, ask, batch, limits, most, near, net  # noqa: F401 - shared fake network
# ruff: noqa: F811 - the imported names are pytest fixtures

ROOT = Path(__file__).resolve().parent.parent
PRICE = 4 * config.VEO_PRICE_PER_SECOND


def video(stage="images", ceiling=None, **extra):
    slug = storage.create_project(storage.unique_slug("v"), {"topic": "v"})["slug"]
    storage.update(slug, lambda d: d.update(stage=stage, settings={"duration_min": 1, "genre": "educational"},
                                            approvals={}, job={"state": "idle"}, **extra))
    if ceiling is not None:
        spend_approval.approve(slug, ceiling, confirm=True)
    return slug


def work_on(slug):
    costs.project.set(slug)


def wait(slug):
    end = time.time() + 60
    time.sleep(0.2)
    while (jobs.busy(slug) or storage.load(slug).get("queue")) and time.time() < end:
        time.sleep(0.05)
    return storage.load(slug)


@pytest.fixture
def web(studio):
    from app import main
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as c:
        yield c


# ------------------------------------------------------------------ switch off and on

def test_switched_off_no_approval_is_needed_or_enforced(studio, net, limits):
    limits(on=False)
    slug = video(ceiling=0)
    work_on(slug)
    ask()
    assert len(net.sent) == 1 and costs.video_blocker(slug) is None and spend_approval.brief(slug) is None
    assert [e["video"] for e in costs.lines()] == [slug, slug]      # still recorded against the video


def test_switched_on_nothing_is_paid_without_an_approval(studio, net, limits):
    limits(month=1000)
    slug = video()
    work_on(slug)
    with pytest.raises(BudgetStop, match="not approved") as e:
        ask()
    assert e.value.scope == "video" and net.sent == [] and list(costs.lines()) == []
    spend_approval.approve(slug, 5, confirm=True)
    ask()
    assert len(net.sent) == 1


def test_work_that_belongs_to_no_video_needs_no_approval(studio, net, limits):
    limits(month=1000)
    work_on("other")
    ask()
    assert len(net.sent) == 1


def test_an_unreadable_project_record_stops_paid_work(studio, net, limits):
    limits(month=1000)
    slug = video(ceiling=5)
    (storage.project_dir(slug) / "project.json").write_text("{broken")
    work_on(slug)
    with pytest.raises(BudgetStop):
        ask()
    assert net.sent == []


# ------------------------------------------------------------------ a strict ceiling

def test_the_ceiling_counts_spent_and_uncertain_money(studio, net, limits):
    limits(month=1000)
    slug = video(ceiling=10)
    work_on(slug)
    costs.record("m", usd=10 - 2.5 * most())                       # already spent
    net.answers = [httpx.ReadTimeout]                              # an uncertain one
    with pytest.raises(Exception):
        ask()
    ask()                                                          # fits: its hold is released to the real price
    costs.record("m", usd=0.6 * most())
    with pytest.raises(BudgetStop, match="approved for this video"):
        ask()
    assert len(net.sent) == 2 and costs.video_counted(slug) <= 10


def test_the_request_is_not_sent_when_its_hold_would_pass_the_amount(studio, net, limits):
    limits(month=1000)
    slug = video(ceiling=round(most() * 0.9, 2))
    costs.video_ceiling(slug)
    work_on(slug)
    with pytest.raises(BudgetStop):
        ask()
    assert net.sent == []


@pytest.mark.parametrize("workers", [2, 8])
def test_parallel_jobs_cannot_share_the_same_allowance(studio, net, limits, workers):
    limits(month=1000)
    slug = video(ceiling=10)
    costs.record("m", usd=10 - 1.5 * most(), extra={"project": slug})
    net.delay, net.answers = 0.3, [httpx.ReadTimeout] * workers
    stopped = []

    def one(_):
        work_on(slug)
        try:
            ask()
        except BudgetStop:
            stopped.append(1)
        except Exception:  # noqa: BLE001
            pass
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, range(workers)))
    assert len(net.sent) == 1 and len(stopped) == workers - 1 and costs.video_counted(slug) <= 10


def test_parts_of_a_long_video_share_one_approval(studio, net, limits):
    limits(month=1000)
    main = video(stage="parts", ceiling=10)
    a, b = video(part_of={"id": main, "k": 1, "n": 2}), video(part_of={"id": main, "k": 2, "n": 2})
    storage.update(main, lambda d: d.update(kind="series", series={"n": 2, "parts": [{"k": 1, "slug": a}, {"k": 2, "slug": b}]}))
    costs.record("m", usd=10 - 1.5 * most(), extra={"project": a})
    net.answers = [httpx.ReadTimeout]
    work_on(a)
    with pytest.raises(Exception):
        ask()
    work_on(b)
    with pytest.raises(BudgetStop):
        ask()
    assert len(net.sent) == 1 and costs.video_of(b) == main
    with pytest.raises(FileNotFoundError):
        spend_approval.approve("no-such", 5, confirm=True)
    assert spend_approval.approve(b, 20, confirm=True)["video"] == main      # approving a part approves the whole


def test_the_month_and_job_limits_still_rule(studio, net, limits):
    slug = video(ceiling=100000)
    work_on(slug)
    limits(month=most() * 0.5)
    with pytest.raises(BudgetStop) as e:
        ask()
    assert e.value.scope == "month"
    limits(month=1000, job=most() * 0.5)
    with costs.job("step"), pytest.raises(BudgetStop) as e:
        ask()
    assert e.value.scope == "job" and net.sent == []


def test_retries_and_extra_takes_stop_at_the_ceiling(studio, net, limits):
    limits(month=1000)
    slug = video(ceiling=round(2.5 * most(), 2))
    work_on(slug)
    net.answers = [503] * 9
    with pytest.raises(BudgetStop):
        gemini._retry(ask)
    assert len(net.sent) == 2
    with pytest.raises(BudgetStop):                                # pressing again, or another take
        ask()
    assert len(net.sent) == 2 and costs.video_counted(slug) <= 2.5 * most() + 0.01


def test_video_clips_and_their_429s_obey_the_ceiling(studio, net, limits, monkeypatch, tmp_path):
    limits(month=1000)
    monkeypatch.setattr(config, "STILLS_MODE", False)
    monkeypatch.setattr(gemini, "VEO_MODEL", "gemini-omni-test")
    pic = tmp_path / "s.png"
    Image.new("RGB", (16, 9)).save(pic)
    slug = video(stage="clips", ceiling=round(PRICE * 1.5, 2))
    work_on(slug)
    net.answers = [429, (200, CLIP)]
    with pytest.raises(BudgetStop):
        gemini.video("push", pic, 4, tmp_path / "a.mp4", shot_id="1a")
    assert len(net.sent) == 1 and costs.video_counted(slug) == near(PRICE)


def test_an_economy_batch_must_fit_as_a_whole(studio, batch, limits):
    limits(month=1000)
    slug = video(ceiling=round(batch_images._bound(ITEMS) * 0.9, 2))
    work_on(slug)
    with pytest.raises(BudgetStop):
        batch_images.submit(ITEMS, "x")
    assert batch.created == 0
    spend_approval.approve(slug, 50, confirm=True)
    batch_images.submit(ITEMS, "x")
    assert batch.created == 1 and costs.video_counted(slug) == near(batch_images._bound(ITEMS))


# ------------------------------------------------------------------ jobs, Autopilot, agents, resume

def test_a_step_waits_for_approval_and_runs_on_resume(studio, net, limits):
    limits(month=1000)
    slug = video(stage="voice")
    jobs.submit(slug, "voice", lambda: ask())
    d = wait(slug)
    assert d["job"]["state"] == "paused" and "not approved" in d["job"]["message"] and net.sent == []
    spend_approval.approve(slug, 5, confirm=True)
    assert net.sent == [] and wait(slug)["job"]["state"] == "paused"      # approving starts nothing by itself
    jobs.submit(slug, "voice", lambda: ask())
    assert wait(slug)["job"]["state"] == "done" and len(net.sent) == 1


def test_automatic_resume_sends_nothing_over_the_amount(studio, net, limits):
    limits(month=1000)
    slug = video(stage="voice", ceiling=5)
    costs.record("m", usd=5, extra={"project": slug})
    token = costs.automatic.set(True)
    try:
        jobs.submit(slug, "voice", lambda: ask())
    finally:
        costs.automatic.reset(token)
    assert wait(slug)["job"]["state"] == "paused" and net.sent == []


def test_autopilot_waits_and_can_never_approve(studio, limits):
    from app.api import autopilot
    limits(month=1000)
    slug = video(stage="voice", script={"scenes": [{"id": 1, "audio": "a.wav"}]})
    assert "not approved" in autopilot.blocker(storage.load(slug))
    spend_approval.approve(slug, 5, confirm=True)
    assert autopilot.blocker(storage.load(slug)) is None
    costs.record("m", usd=5, extra={"project": slug})
    assert "used up" in autopilot.blocker(storage.load(slug))
    for var, value in ((costs.automatic, True), (jobs.BY, "autopilot")):
        token = var.set(value)
        try:
            with pytest.raises(PermissionError):
                spend_approval.approve(slug, 500, confirm=True)
            with pytest.raises(HTTPException) as e:
                projects.create(NewProject(topic="self approved", duration_min=1, approve_usd=500))
            assert e.value.status_code == 403
        finally:
            var.reset(token)
    assert costs.video_ceiling(slug) == 5 and not storage.project_dir("self-approved").exists()


def test_only_the_approval_route_and_video_creation_can_approve():
    """Agents, the assistant, Autopilot and resume have no way to call it."""
    callers = {p.relative_to(ROOT).as_posix() for p in (ROOT / "app").rglob("*.py")
               if "spend_approval.approve(" in p.read_text(encoding="utf-8")}
    assert callers == {"app/api/spend.py", "app/api/projects.py", "app/studio/series.py"}
    for p in (ROOT / "app").rglob("*.py"):
        if p.name != "spend_approval.py":
            text = p.read_text(encoding="utf-8")
            assert '["spend"] =' not in text and "spend=" not in text, p


def test_a_chat_about_a_video_spends_that_videos_money(studio, net, limits):
    from app.bhim import store
    limits(month=1000)
    slug = video()
    sid = store.new_session("x")["id"]
    other = store.new_session("y")["id"]
    store.update(sid, lambda d: d.__setitem__("project", slug))
    work_on(f"bhim:{sid}")
    with costs.meter("agent", cap=100), pytest.raises(BudgetStop) as e:
        ask()
    assert e.value.scope == "video" and net.sent == []
    spend_approval.approve(slug, 5, confirm=True)
    ask()
    assert costs.video_counted(slug) > 0
    work_on(f"bhim:{other}")                                        # a chat about no video
    ask()
    assert len(net.sent) == 2


def test_a_background_task_for_a_video_is_held_too(studio, net, limits):
    from app.core import tasks
    limits(month=1000)
    slug = video()

    def work(say):
        work_on(slug)
        ask()
    done = tasks.wait(tasks.submit("t", "title", work, key="approval-test")["id"])
    assert done["state"] == "stopped" and net.sent == []


# ------------------------------------------------------------------ changing the amount

def test_change_cancel_and_history(studio, net, limits):
    limits(month=1000)
    slug = video(ceiling=5)
    spend_approval.approve(slug, 8, confirm=True)
    s = spend_approval.approve(slug, None, confirm=True)
    assert s["approved_usd"] is None and [(h["from"], h["to"]) for h in s["history"]] == [(None, 5), (5, 8), (8, None)]
    work_on(slug)
    with pytest.raises(BudgetStop):
        ask()
    assert any("APPROVED" in x["event"] for x in storage.load(slug)["log"])
    with pytest.raises(ValueError):
        spend_approval.approve(slug, 5, confirm=False)
    for bad in (-1, float("nan"), float("inf"), 1e9):
        with pytest.raises(ValueError):
            spend_approval.approve(slug, bad, confirm=True)


def test_the_routes_need_an_explicit_yes(web, limits):
    limits(month=1000)
    slug = video()
    url = f"/api/projects/{slug}/budget"
    assert web.get(url).json()["approved_usd"] is None
    assert web.post(url, json={"max_usd": 5}).status_code == 409
    assert web.post(url, json={"max_usd": -3, "confirm": True}).status_code == 409
    assert web.get(url).json()["approved_usd"] is None             # looking and suggesting approve nothing
    assert web.post(url, json={"max_usd": 5, "confirm": True}).json()["approved_usd"] == 5
    assert web.get(f"/api/projects/{slug}").json()["spend_gate"] == {"approved_usd": 5, "blocked": None}
    assert web.post(url, json={"max_usd": None, "confirm": True}).json()["approved_usd"] is None


def test_any_route_of_a_video_is_billed_to_it(web, monkeypatch):
    from app.ai import llm
    seen = []
    slug = video(stage="script", script={"scenes": [], "title_hi": "x"})
    monkeypatch.setattr(llm, "title_ideas", lambda *a, **k: seen.append(costs.project.get()) or [])
    web.post(f"/api/projects/{slug}/titles", json={})
    assert seen == [slug]


def test_nothing_is_thrown_away_when_the_redraw_would_not_fit(studio, limits):
    from app.api import approvals
    from app.api.schemas import Rejection
    limits(month=1000)
    slug = video(ceiling=0.01, script={"scenes": [{"id": 1, "shots": [{"id": "1a", "image": "images/1a.png",
                                                                       "image_status": "done"}]}]})
    pic = storage.project_dir(slug) / "images" / "1a.png"
    pic.write_bytes(b"paid picture")
    work_on(slug)
    with pytest.raises(BudgetStop):
        approvals.reject_image(slug, "1a", Rejection())
    assert pic.read_bytes() == b"paid picture"


# ------------------------------------------------------------------ creating a video

def test_nothing_is_researched_before_approval(studio, limits, monkeypatch):
    limits(month=1000)
    seen = []
    from app.pipeline import research
    real = jobs.submit

    def submit(slug, name, fn):
        seen.append((name, costs.video_ceiling(slug)))
        real(slug, name, lambda: None)
    monkeypatch.setattr(research, "submit", submit, raising=False)
    monkeypatch.setattr(jobs, "submit", submit)
    from app import pipeline
    monkeypatch.setattr(pipeline, "submit", submit)
    a = projects.create(NewProject(topic="with amount", duration_min=1, research=True, approve_usd=7))["slug"]
    b = projects.create(NewProject(topic="without", duration_min=1, research=True))["slug"]
    assert seen == [("research", 7), ("research", None)] and costs.video_ceiling(a) == 7
    assert "not approved" in costs.video_blocker(b)


def test_a_long_video_needs_the_amount_before_its_paid_outline(studio, net, limits):
    limits(month=1000)
    long = dict(topic="a very long story", duration_min=40, research=False, genre="horror")
    with pytest.raises(HTTPException) as e:
        projects.create(NewProject(**long))
    assert e.value.status_code == 409 and net.sent == [] and not storage.list_projects()
    limits(month=0.01)                                             # approved, but the month has no room
    with pytest.raises(BudgetStop):
        projects.create(NewProject(**long, approve_usd=100))
    assert net.sent == [] and not storage.list_projects()           # no half-made project left


def test_the_outline_is_billed_to_the_long_video(studio, limits, monkeypatch):
    from app.studio import series
    seen = []
    monkeypatch.setattr(series, "outline", lambda *a, **k: seen.append(costs.project.get()) or
                        [{"title_en": "p", "covers": "c"}] * 9)
    monkeypatch.setattr(series, "start_part", lambda *a: None)
    slug = projects.create(NewProject(topic="long one", duration_min=40, research=False, approve_usd=90))["slug"]
    assert seen == [slug] and costs.video_ceiling(slug) == 90


def test_the_new_video_estimate_creates_and_spends_nothing(web):
    before = storage.list_projects()
    e = web.get("/api/estimate/new", params={"minutes": 5, "genre": "horror", "research": True}).json()
    low, likely, high = e["remaining"]
    assert 0 < low <= likely <= high and e["first_step"][0] == "Research" and e["planning"] > 0 and e["parts"] == 1
    assert e["suggested"]["total"] >= likely
    assert storage.list_projects() == before and list(costs.lines()) == []
    long = web.get("/api/estimate/new", params={"minutes": 40, "genre": "horror"}).json()
    assert long["parts"] > 1 and long["outline"] and long["remaining"][1] > likely
    assert web.get("/api/estimate/new", params={"minutes": 0}).status_code == 400


def test_the_suggestion_is_between_likely_and_maximum_and_leaves_room_for_a_call():
    s = spend_approval.suggestion(10, likely=4, maximum=40, largest_hold=1.3)
    assert s["total"] == 23 and s["likely_total"] == 14 and s["maximum_total"] == 50 and not s["above_maximum"]
    s = spend_approval.suggestion(10, likely=4, maximum=40, largest_hold=20)
    assert s["total"] == 34                                         # likely + the biggest single hold
    s = spend_approval.suggestion(0, likely=0.1, maximum=0.9, largest_hold=1.3)
    assert s["total"] == 1.5 and s["above_maximum"]                 # said plainly when it is above the maximum
    assert spend_approval.suggestion(3.21, 0, 0, 0)["total"] == 3.21


def test_resume_shows_the_price_before_paid_video(studio, monkeypatch):
    from app.pipeline import clips
    monkeypatch.setattr(config, "STILLS_MODE", False)
    monkeypatch.setattr(clips, "STILLS_MODE", False)
    slug = video(stage="clips", script={"scenes": [{"id": 1, "shots": [{"id": "1a", "duration": 8, "clip_status": "pending",
                                                                        "image_status": "done"}]}]})
    ran = []
    monkeypatch.setattr(projects, "resume", lambda s, paid=False: ran.append(paid))
    with pytest.raises(HTTPException) as e:
        projects.resume_button(slug)
    assert e.value.status_code == 409 and "1 clip(s)" in e.value.detail and "$" in e.value.detail and ran == []
    projects.resume_button(slug, confirm=True)
    assert ran == [True]
    monkeypatch.setattr(config, "STILLS_MODE", True)
    projects.resume_button(slug)                                    # free in stills mode: no question
    assert len(ran) == 2


# ------------------------------------------------------------------ reconciling

def lost_call(net, slug):
    work_on(slug)
    net.answers = [httpx.ReadTimeout]
    with pytest.raises(Exception):
        ask()
    return next(u for u in costs.uncertain() if u["type"] == "call")


def test_only_your_word_releases_an_uncertain_charge_and_the_trail_stays(web, net, limits):
    limits(month=1000)
    slug = video(ceiling=round(most() * 1.5, 2))
    entry = lost_call(net, slug)
    assert entry["usd"] == near(most()) and entry["video"] == slug and not entry["why_not"]
    before = list(costs.lines())
    url = f"/api/uncertain/{entry['id']}/reconcile"
    assert web.post(url, json={"charged_usd": 0}).status_code == 409                 # no confirmation
    assert web.post(url, json={"charged_usd": -1, "confirm": True}).status_code == 409
    assert list(costs.lines()) == before and web.get("/api/uncertain").json()[0]["id"] == entry["id"]
    token = costs.automatic.set(True)
    try:
        with pytest.raises(PermissionError):
            costs.reconcile_charge(entry["id"], 0)
    finally:
        costs.automatic.reset(token)
    assert web.post(url, json={"charged_usd": 0.01, "confirm": True, "note": "billing page"}).status_code == 200
    after = list(costs.lines())
    assert after[:len(before)] == before                            # nothing written earlier is changed
    assert after[-1]["reconciled"] == {"was": near(most()), "now": 0.01, "note": "billing page", "by": "creator",
                                       "on": after[-1]["reconciled"]["on"]}
    assert costs.video_counted(slug) == pytest.approx(0.01) and web.get("/api/uncertain").json() == []
    assert web.post(url, json={"charged_usd": 0, "confirm": True}).status_code == 409
    assert web.post("/api/uncertain/nothing/reconcile", json={"charged_usd": 0, "confirm": True}).status_code == 404


def test_nothing_is_released_by_itself(studio, net, limits):
    limits(month=1000)
    slug = video(ceiling=50)
    lost_call(net, slug)
    held = costs.video_counted(slug)
    costs._live.clear()                                             # a restart
    spend_approval.approve(slug, 60, confirm=True)
    jobs.submit(slug, "voice", lambda: None)
    wait(slug)
    assert costs.video_counted(slug) == held and len(costs.uncertain()) == 1


def test_running_calls_and_waiting_batches_cannot_be_reconciled(studio, batch):
    slug = video()
    work_on(slug)
    h = costs.reserve("gemini-text-test", 1.0)
    with pytest.raises(ValueError, match="still running"):
        costs.reconcile_charge(h["hold_id"], 0)
    batch_images.submit(ITEMS, "x")
    waiting = next(u for u in costs.uncertain() if u["outcome"] == "batch-open")
    assert "batch" in waiting["why_not"]
    with pytest.raises(ValueError, match="batch"):
        costs.reconcile_charge(waiting["id"], 0)
    batch_images.cancel("batches/1")
    costs.reconcile_charge(waiting["id"], 0.02)
    assert batch_images.costs.batch_hold("batches/1")["outcome"] == "reconciled"


def test_video_charges_including_a_429_can_be_reconciled(studio, net, limits, monkeypatch, tmp_path):
    limits(month=1000)
    monkeypatch.setattr(config, "STILLS_MODE", False)
    monkeypatch.setattr(gemini, "VEO_MODEL", "gemini-omni-test")
    pic = tmp_path / "s.png"
    Image.new("RGB", (16, 9)).save(pic)
    slug = video(stage="clips", ceiling=50)
    work_on(slug)
    net.answers = [429, (200, CLIP), 503]
    gemini.video("push", pic, 4, tmp_path / "a.mp4", shot_id="1a")
    with pytest.raises(VideoOutcomeUnknown):
        gemini.video("push", pic, 4, tmp_path / "b.mp4", shot_id="1b")
    refused, lost = sorted(costs.uncertain(), key=lambda u: u["outcome"])
    assert {refused["outcome"], lost["outcome"]} == {"confirmed_failure", "unknown"}
    costs.reconcile_charge(refused["id"], 0)
    costs.reconcile_charge(lost["id"], PRICE)
    assert costs.uncertain() == [] and costs.video_counted(slug) == near(2 * PRICE) and costs.unresolved() == []
    assert preflight.spent([slug])["uncertain"] == 0


def test_estimates_still_read_the_reconciled_ledger(studio, net):
    slug = video()
    entry = lost_call(net, slug)
    costs.reconcile_charge(entry["id"], 0.5)
    assert preflight.spent([slug]) == {"charged": near(0.5), "uncertain": 0, "total": near(0.5)}
    assert prefs.value("BUDGET_STOP") is False
    assert json.loads(json.dumps(spend_approval.status(slug)))["charged"] == near(0.5)
