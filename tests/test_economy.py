"""F1: an economy batch never makes a picture be paid for twice.

B1 library reuse left fewer than three pictures · B2 a shot was added while a batch waited · B3 'Draw now' with no job
running · B4 the answer to the send was lost or the studio was killed. Then: restart, resume, Stop, removed and
changed shots, two videos at once, and every charge settled or shown.

Google is faked: the batch service here records what it was sent. Nothing leaves the computer. Its cancellation and
failure billing are NOT modelled: the studio must not assume them."""
import json
import threading
from pathlib import Path

import httpx2 as httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.ai import batch_images, gemini, llm
from app.api import approvals, projects
from app.api.schemas import NewProject
from app.core import config, costs
from app.core.errors import BudgetStop
from app.pipeline import images, jobs
from app.studio import storage
from conftest import _finished, fake_script
from test_budget import near, row

ROOT = Path(__file__).resolve().parent.parent
ONE = costs.price("image", 100, 1000) * batch_images.BATCH_DISCOUNT


class Killed(BaseException):
    """Ends the worker the way a killed process would."""


class Google:
    """The batch service. state = what get() reports; the flags make one thing go wrong."""

    def __init__(self):
        self.sent, self.cancelled, self.order = [], [], []
        self.state, self.omit = "JOB_STATE_SUCCEEDED", set()
        self.die = False                    # the studio is killed while waiting
        self.partial = False                # an unsuccessful batch that still has a result file
        self.cancel_ends = True             # False: Google never reports the cancellation as over
        self.create_error = None            # raised AFTER Google has accepted the batch
        self.cancel_error = self.list_error = None
        self.listed = True                  # False: the batch can't be found in Google's list
        self.on_create = None
        self._uploads, self._lock = {}, threading.Lock()
        g = self

        class Files:
            def upload(self, file, config=None):
                keys = [json.loads(x)["key"] for x in Path(file).read_text(encoding="utf-8").splitlines()]
                with g._lock:
                    name = f"files/{len(g._uploads) + 1}"
                    g._uploads[name] = keys
                return type("F", (), {"name": name})

            def download(self, file):
                batch = next(b for b in g.sent if f"out/{b['name']}" == file)
                return "\n".join(json.dumps(row(k)) for k in batch["keys"] if k not in g.omit).encode()

        class Batches:
            def create(self, model, src, config):
                if g.on_create:
                    g.on_create()
                with g._lock:
                    b = {"name": f"batches/{len(g.sent) + 1}", "label": config["display_name"], "keys": g._uploads[src],
                         "video": costs.project.get()}
                    g.sent.append(b)
                if g.create_error:
                    raise g.create_error
                return type("J", (), {"name": b["name"]})

            def get(self, name):
                if g.die:
                    raise Killed()
                state = type("S", (), {"name": g.state})
                file = f"out/{name}" if g.state == "JOB_STATE_SUCCEEDED" or g.partial else None
                return type("J", (), {"name": name, "state": state, "completion_stats": None, "error": None,
                                      "dest": type("D", (), {"file_name": file})})

            def list(self, config=None):
                if g.list_error:
                    raise g.list_error
                return [type("J", (), {"name": b["name"], "display_name": b["label"]}) for b in g.sent if g.listed]

            def cancel(self, name):
                g.order.append("cancel")
                if g.cancel_error:
                    raise g.cancel_error
                g.cancelled.append(name)
                if g.cancel_ends:
                    g.state = "JOB_STATE_CANCELLED"

        self.files, self.batches = Files(), Batches()

    def never_twice(self):
        for video in {b["video"] for b in self.sent}:
            keys = [k for b in self.sent if b["video"] == video for k in b["keys"]]
            assert len(keys) == len(set(keys)), f"{video}: sent twice {keys}"


@pytest.fixture
def google(monkeypatch):
    g = Google()
    monkeypatch.setattr(gemini, "client", lambda: g)
    monkeypatch.setattr(gemini.random, "uniform", lambda a, b: 0)      # no waiting between retries of a failed call
    scenes = [{"narration_hi": f"दृश्य {i} की बात। " * 3, "visual_en": f"visual {i}", "characters": [],
               "est_seconds": 5, "fact_ids": []} for i in range(1, 6)]
    monkeypatch.setattr(llm, "generate_script", lambda **k: {**fake_script(), "scenes": scenes})
    return g


@pytest.fixture
def drawn(studio, google, monkeypatch):
    """Every picture drawn at full price, as (video, file)."""
    calls, real = [], gemini.image

    def image(prompt, out, **k):
        google.order.append("draw")
        calls.append((costs.project.get(), Path(out).stem))
        real(prompt, out, **k)
    monkeypatch.setattr(gemini, "image", image)
    return calls


@pytest.fixture
def web(studio):
    from app import main
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as c:
        yield c


def until_idle(slug):
    with _finished:
        assert _finished.wait_for(lambda: not jobs.busy(slug), 90), slug


def job(slug):
    return storage.load(slug).get("job") or {}


def record(slug):
    return storage.load(slug).get("image_batch")


def shots(slug):
    return {s["id"]: s for s in storage.all_shots(storage.load(slug))}


def to_test_image(studio, topic="economy"):
    slug = projects.create(NewProject(topic=topic, duration_min=1, research=False))["slug"]
    studio.wait(slug)
    approvals.approve_script(slug)
    studio.wait(slug)
    approvals.approve_voice(slug)
    studio.wait(slug)
    return slug


def economy(slug):
    approvals.approve_test_image(slug, approvals.DrawMode(economy=True))
    until_idle(slug)


def waiting(studio, google, drawn, topic="economy"):
    """A video whose batch was sent and not collected when the studio died."""
    slug = to_test_image(studio, topic)
    google.die = True
    economy(slug)
    google.die = False
    restart()
    drawn.clear()
    google.order.clear()
    ids = record(slug)["ids"]
    assert len(ids) >= 4 and job(slug)["state"] == "error"
    return slug, ids


def restart():
    costs._live.clear()
    from app import main
    main.recover_interrupted_jobs()


def resume(slug):
    projects.resume(slug, paid=True)
    until_idle(slug)


def draw_now(web, slug, confirm=True):
    r = web.post(f"/api/projects/{slug}/images/draw-now", json={"confirm": confirm})
    until_idle(slug)
    return r


def open_charges(slug):
    return [u for u in costs.uncertain() if u["project"] == slug and u["outcome"] in ("batch-open", "reserved")]


def all_done(slug):
    for s in shots(slug).values():
        assert s["image_status"] == "done" and (storage.project_dir(slug) / s["image"].split("?")[0]).exists(), s


def collected_once(slug, ids, google, drawn, full_price=0):
    assert job(slug)["state"] == "done", job(slug)
    all_done(slug)
    google.never_twice()
    assert len([b for b in google.sent if b["video"] == slug]) == 1 and record(slug) is None
    assert len([d for d in drawn if d[0] == slug]) == full_price and open_charges(slug) == []


# ------------------------------------------------------------------ the four defects

def test_b1_library_reuse_does_not_abandon_the_batch(studio, google, drawn, monkeypatch):
    from app.studio import library_reuse
    slug, ids = waiting(studio, google, drawn)

    def reuse(s, shot_ids):                      # as if another finished video now holds pictures that fit
        take = shot_ids[:len(shot_ids) - 2]
        for i in take:
            jobs._update_shot(s, i, image_status="done", image=shots(s)[ids[0]].get("image") or "images/x.png")
        return take
    monkeypatch.setattr(library_reuse, "reuse", reuse)
    resume(slug)
    google.never_twice()
    assert len(google.sent) == 1 and record(slug) is None and drawn == [] and open_charges(slug) == []
    assert all((storage.project_dir(slug) / shots(slug)[i]["image"].split("?")[0]).exists() for i in ids)


def test_b2_a_shot_added_while_waiting_is_the_only_one_drawn(studio, google, drawn):
    slug, ids = waiting(studio, google, drawn)

    def add(d):
        first = d["script"]["scenes"][0]["shots"]
        first.append({**first[0], "id": "1z", "part": len(first) + 1, "image": None, "image_status": "pending"})
    storage.update(slug, add)
    resume(slug)
    collected_once(slug, ids, google, drawn, full_price=1)


def test_b3_draw_now_with_no_job_cancels_before_it_redraws(studio, google, drawn, web):
    google.state = "JOB_STATE_RUNNING"
    slug, ids = waiting(studio, google, drawn)
    draw_now(web, slug)
    if job(slug)["state"] != "done":
        resume(slug)
    assert google.cancelled == ["batches/1"] and google.order[0] == "cancel"
    assert len(drawn) == len(ids) and record(slug) is None and open_charges(slug) == []
    held = [u for u in costs.uncertain() if u["project"] == slug]
    assert len(held) == 1 and held[0]["outcome"] == "uncertain" and not held[0]["why_not"]     # yours to reconcile


def test_b4_a_lost_answer_is_found_again_not_resent(studio, google, drawn):
    slug = to_test_image(studio)
    google.create_error = httpx.ReadTimeout("lost")
    drawn.clear()
    economy(slug)
    google.create_error = None
    drawn.clear()
    resume(slug)
    ids = google.sent[0]["keys"]
    collected_once(slug, ids, google, drawn)


def test_b4_a_kill_before_the_number_was_saved_does_not_send_twice(studio, google, drawn):
    slug = to_test_image(studio)
    google.create_error = Killed()
    economy(slug)
    google.create_error = None
    restart()
    drawn.clear()
    resume(slug)
    collected_once(slug, google.sent[0]["keys"], google, drawn)


# ------------------------------------------------------------------ cancelling needs your word

def test_draw_now_without_a_yes_changes_nothing(studio, google, drawn, web):
    slug, ids = waiting(studio, google, drawn)
    before = record(slug)
    r = draw_now(web, slug, confirm=False)
    assert r.status_code == 409 and "paid twice" in r.json()["detail"]
    assert record(slug) == before and drawn == [] and google.order == []


def test_switching_the_video_to_now_does_not_cancel_the_batch(studio, google, drawn, web):
    slug, ids = waiting(studio, google, drawn)
    assert web.patch(f"/api/projects/{slug}/settings", json={"image_mode": "now"}).status_code == 200
    resume(slug)
    assert google.cancelled == []
    collected_once(slug, ids, google, drawn)


def test_draw_now_on_a_batch_that_already_finished_just_collects_it(studio, google, drawn, web):
    slug, ids = waiting(studio, google, drawn)
    assert draw_now(web, slug).status_code == 200
    google.never_twice()
    assert drawn == [] and google.cancelled == [] and record(slug) is None
    all_done(slug)


def test_an_unconfirmed_cancel_redraws_nothing_until_you_insist(studio, google, drawn, web):
    google.state = "JOB_STATE_RUNNING"
    slug, ids = waiting(studio, google, drawn)
    google.cancel_error = httpx.ConnectError("down")
    draw_now(web, slug)
    assert job(slug)["state"] == "paused" and "did not confirm" in job(slug)["message"]
    assert drawn == [] and record(slug)["ids"] == ids and len(open_charges(slug)) == 1
    draw_now(web, slug)                           # the second yes
    assert len(drawn) == len(ids) and record(slug) is None and open_charges(slug) == []
    assert [u["outcome"] for u in costs.uncertain() if u["project"] == slug] == ["uncertain"]


# ------------------------------------------------------------------ a batch that was never confirmed

@pytest.mark.parametrize("how", ["not listed", "list unreachable"])
def test_a_batch_that_cannot_be_found_stops_everything_until_you_decide(studio, google, drawn, web, how):
    slug = to_test_image(studio)
    google.create_error = httpx.ReadTimeout("lost")
    economy(slug)
    google.create_error = None
    if how == "not listed":
        google.listed = False
    else:
        google.list_error = httpx.ConnectError("down")
    drawn.clear()
    for _ in range(2):
        resume(slug)
        assert job(slug)["state"] == "paused" and "never received" in job(slug)["message"]
        assert drawn == [] and len(google.sent) == 1 and record(slug)["state"] == "unconfirmed"
    draw_now(web, slug)
    assert record(slug) is None and len(drawn) == len(google.sent[0]["keys"]) and len(google.sent) == 1
    assert [u["outcome"] for u in costs.uncertain() if u["project"] == slug] == ["uncertain"]


def test_the_intent_and_the_charge_are_written_before_anything_is_sent(studio, google, drawn):
    slug, seen = to_test_image(studio), []
    google.on_create = lambda: seen.append((record(slug)["state"], record(slug)["label"],
                                            [u["outcome"] for u in costs.uncertain() if u["project"] == slug]))
    economy(slug)
    (state, label, outcomes), = seen
    assert state == "sending" and label == google.sent[0]["label"] and outcomes == ["reserved"]
    assert storage.load(slug)["batch_history"][-1]["outcome"] == "collected"
    assert {i["state"] for i in storage.load(slug)["batch_history"][-1]["items"].values()} == {"saved"}
    assert all(i["fp"] for i in storage.load(slug)["batch_history"][-1]["items"].values())


def test_a_send_that_surely_never_left_leaves_no_batch_and_no_charge(studio, google, drawn):
    slug = to_test_image(studio)

    def refuse():
        raise httpx.ConnectError("offline")
    google.on_create = refuse
    economy(slug)
    assert record(slug) is None and google.sent == [] and job(slug)["state"] == "error"
    assert [u for u in costs.uncertain() if u["project"] == slug] == []


# ------------------------------------------------------------------ Stop, and shots that changed

def test_stop_keeps_the_batch_and_resume_collects_it(studio, google, drawn, monkeypatch):
    slug = to_test_image(studio)
    google.state = "JOB_STATE_RUNNING"
    stopped = threading.Event()
    real = batch_images.status

    def status(name):
        if not stopped.is_set():
            stopped.set()
            projects.stop(slug)
        return real(name)
    monkeypatch.setattr(batch_images, "status", status)
    economy(slug)
    assert job(slug)["state"] == "stopped" and google.cancelled == [] and record(slug)["name"] == "batches/1"
    google.state = "JOB_STATE_SUCCEEDED"
    drawn.clear()
    resume(slug)
    collected_once(slug, google.sent[0]["keys"], google, drawn)


def test_stop_with_nothing_running_leaves_the_batch_alone(studio, google, drawn):
    slug, ids = waiting(studio, google, drawn)
    projects.stop(slug)
    assert google.cancelled == [] and record(slug)["ids"] == ids


def kept(slug):
    return sorted(p.name for p in (storage.project_dir(slug) / "images" / "kept").glob("*.png"))


def test_the_result_for_a_removed_shot_is_kept(studio, google, drawn):
    slug, ids = waiting(studio, google, drawn)
    gone = ids[-1]
    storage.update(slug, lambda d: [sc.__setitem__("shots", [s for s in sc["shots"] if s["id"] != gone])
                                    for sc in d["script"]["scenes"]] and None)
    resume(slug)
    assert gone not in shots(slug) and drawn == [] and len(kept(slug)) == 1
    collected_once(slug, ids, google, drawn)


def test_the_result_for_a_changed_shot_is_kept_and_the_new_picture_is_drawn(studio, google, drawn):
    slug, ids = waiting(studio, google, drawn)
    jobs._update_shot(slug, ids[0], image_prompt_en="something else entirely")
    resume(slug)
    assert len(kept(slug)) == 1 and drawn == [(slug, storage.shot_stem(shots(slug)[ids[0]]))]
    collected_once(slug, ids, google, drawn, full_price=1)


def test_a_picture_you_put_there_is_not_overwritten(studio, google, drawn):
    slug, ids = waiting(studio, google, drawn)
    mine = storage.image_file(slug, shots(slug)[ids[0]])
    mine.parent.mkdir(parents=True, exist_ok=True)
    mine.write_bytes(b"my own picture")
    jobs._update_shot(slug, ids[0], image=f"images/{mine.name}", image_status="done")
    resume(slug)
    assert mine.read_bytes() == b"my own picture" and len(kept(slug)) == 1 and drawn == []


def test_pictures_the_batch_did_not_return_are_drawn_once_and_never_rebatched(studio, google, drawn):
    slug, ids = waiting(studio, google, drawn)
    google.omit = set(ids[:3])
    resume(slug)
    assert len(google.sent) == 1 and len(drawn) == 3 and job(slug)["state"] == "done"
    all_done(slug)


def test_a_failed_batch_waits_for_you_before_drawing_at_full_price(studio, google, drawn):
    slug, ids = waiting(studio, google, drawn)
    google.state = "JOB_STATE_FAILED"
    resume(slug)
    assert job(slug)["state"] == "paused" and "may or may not bill" in job(slug)["message"]
    assert drawn == [] and record(slug) is None and open_charges(slug) == []
    assert [u["outcome"] for u in costs.uncertain() if u["project"] == slug] == ["uncertain"]
    resume(slug)
    assert len(drawn) == len(ids) and len(google.sent) == 1


def test_a_stop_at_the_budget_during_checking_costs_nothing_more_on_resume(studio, google, drawn, monkeypatch):
    slug, ids = waiting(studio, google, drawn)
    real = images.inspect_and_fix

    def stop(*a):
        raise BudgetStop("month", "the budget")
    monkeypatch.setattr(images, "inspect_and_fix", stop)
    resume(slug)
    assert job(slug)["state"] == "paused" and record(slug) is None
    monkeypatch.setattr(images, "inspect_and_fix", real)
    resume(slug)
    assert drawn == [] and len(google.sent) == 1 and costs.video_counted(slug) == near(len(ids) * ONE)
    all_done(slug)


# ------------------------------------------------------------------ nothing is drawn over an outstanding batch

def test_an_outstanding_batch_blocks_redraws_deletion_and_the_drawing_call_itself(studio, google, drawn, web):
    slug, ids = waiting(studio, google, drawn)
    with pytest.raises(BaseException, match="still outstanding"):
        images._draw(slug, ids[0], storage.image_file(slug, shots(slug)[ids[0]]))
    storage.update(slug, lambda d: d.update(job={"state": "idle"}, queue=[]))
    test_shot = next(i for i in shots(slug) if i not in ids)
    picture = storage.project_dir(slug) / shots(slug)[test_shot]["image"].split("?")[0]
    r = web.post(f"/api/projects/{slug}/shots/{test_shot}/image/reject", json={"feedback": ""})
    assert r.status_code == 409 and picture.exists() and drawn == []
    r = web.delete(f"/api/projects/{slug}")
    assert r.status_code == 409 and storage.project_dir(slug).exists() and len(google.sent) == 1


def test_a_redraw_job_settles_the_batch_first(studio, google, drawn):
    slug, ids = waiting(studio, google, drawn)
    target = next(i for i in shots(slug) if i not in ids)
    jobs.submit(slug, "image", lambda: images.regenerate_image(slug, target))
    until_idle(slug)
    assert record(slug) is None and drawn == [(slug, storage.shot_stem(shots(slug)[target]))] and len(google.sent) == 1


# ------------------------------------------------------------------ two videos at once

def test_two_videos_keep_their_own_batches_across_a_restart(studio, google, drawn):
    a, b = to_test_image(studio, "first video"), to_test_image(studio, "second video")
    google.die = True
    for s in (a, b):
        approvals.approve_test_image(s, approvals.DrawMode(economy=True))
    for s in (a, b):
        until_idle(s)
    google.die = False
    restart()
    drawn.clear()
    assert {record(a)["name"], record(b)["name"]} == {"batches/1", "batches/2"}
    for s in (a, b):
        projects.resume(s, paid=True)
    for s in (a, b):
        until_idle(s)
        assert job(s)["state"] == "done", job(s)
        all_done(s)
        assert record(s) is None and open_charges(s) == []
    google.never_twice()
    assert len(google.sent) == 2 and drawn == []


# ------------------------------------------------------------------ switched off until accepted

def test_economy_batches_ship_switched_off():
    assert "\nECONOMY_BATCHES = False\n" in (ROOT / "app" / "core" / "config.py").read_text()


def test_switched_off_no_new_batch_can_be_started(studio, google, drawn, web, monkeypatch):
    from app.api import autopilot
    from app.studio import doctor, preflight, prefs
    monkeypatch.setattr(config, "ECONOMY_BATCHES", False)
    slug = to_test_image(studio)
    with pytest.raises(HTTPException) as e:
        economy(slug)
    assert e.value.status_code == 409
    assert web.patch(f"/api/projects/{slug}/settings", json={"image_mode": "economy"}).status_code == 409
    assert prefs.value("IMAGE_MODE_DEFAULT") == "economy"          # the old default is ignored, not rewritten
    autopilot._test_image(slug)
    until_idle(slug)
    assert google.sent == [] and job(slug)["state"] == "done"
    all_done(slug)
    led = [{"kind": "image", "step": "images", "usd": 1.0, "note": ""}] * 20
    assert doctor.check_full_price_pictures(led) == []
    assert preflight.estimate(slug)["remaining"] is not None
    assert web.get("/api/system").json()["economy_batches"] is False


def test_switched_off_a_video_saved_as_economy_draws_normally(studio, google, drawn, monkeypatch):
    slug, ids = to_test_image(studio), None
    approvals.approve_test_image(slug)
    until_idle(slug)
    monkeypatch.setattr(config, "ECONOMY_BATCHES", False)
    ids = list(shots(slug))
    for i in ids:
        jobs._update_shot(slug, i, image_status="pending", image_prompt_en=f"new {i}")
    storage.update(slug, lambda d: d["settings"].__setitem__("image_mode", "economy"))
    drawn.clear()
    jobs.submit(slug, "images", lambda: images.generate_images(slug, ids))
    until_idle(slug)
    assert google.sent == [] and len(drawn) == len(ids)


def test_switched_off_an_outstanding_batch_is_still_collected(studio, google, drawn, monkeypatch):
    slug, ids = waiting(studio, google, drawn)
    monkeypatch.setattr(config, "ECONOMY_BATCHES", False)
    resume(slug)
    collected_once(slug, ids, google, drawn)


def test_autopilot_does_not_redraw_behind_a_pause_for_you(studio, google, drawn):
    from app.api import autopilot
    slug, ids = waiting(studio, google, drawn)
    google.state = "JOB_STATE_FAILED"
    resume(slug)
    assert job(slug)["state"] == "paused"
    assert autopilot._redraw_missing(slug, storage.load(slug)) is False
    until_idle(slug)
    assert drawn == [] and len(google.sent) == 1


def test_a_batch_saved_by_the_old_code_is_still_collected(studio, google, drawn):
    slug, ids = waiting(studio, google, drawn)
    storage.update(slug, lambda d: d.__setitem__("image_batch", {"name": "batches/1", "ids": ids, "at": d["image_batch"]["at"]}))
    resume(slug)
    collected_once(slug, ids, google, drawn)


# ------------------------------------------------------------------ the real library

def test_a_batch_is_looked_up_by_its_label_with_the_real_library(monkeypatch):
    asked = []

    def net(request):
        asked.append((request.method, request.url.path))
        return httpx.Response(200, json={"operations": [
            {"name": "batches/other", "metadata": {"displayName": "bhim-other", "state": "BATCH_STATE_PENDING"}},
            {"name": "batches/mine", "metadata": {"displayName": "bhim-mine", "state": "BATCH_STATE_PENDING"}}]})
    monkeypatch.setattr(gemini, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gemini, "_client", None)
    monkeypatch.setattr(gemini, "_http_client", lambda: httpx.Client(transport=httpx.MockTransport(net)))
    monkeypatch.setattr(gemini, "client", real_client)
    assert batch_images.find("bhim-mine") == "batches/mine" and batch_images.find("bhim-none") is None
    assert {m for m, _ in asked} == {"GET"}


real_client = gemini.client
