"""PE1.4: Stop while a paid clip is in flight, changing an approved amount while a job runs, rejecting a clip with no
allowance, and picking up an economy batch after a restart.

The real google-genai client is used over a fake network (the batch service is faked), so these count what would
actually be sent. Nothing leaves the computer."""
import base64
import json
import threading

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.ai import batch_images, gemini, llm
from app.api import approvals, projects
from app.api.schemas import NewProject
from app.core import config, costs
from app.pipeline import clips, jobs
from app.studio import prefs, revive, spend_approval, storage
from test_budget import ask, batch, limits, near, net, row  # noqa: F401 - shared fake network
from conftest import _finished, fake_script, ff
# ruff: noqa: F811 - the imported names are pytest fixtures

PRICE = 4 * config.VEO_PRICE_PER_SECOND


@pytest.fixture
def web(studio):
    from app import main
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as c:
        yield c


def state(slug):
    return (storage.load(slug).get("job") or {}).get("state")


def studio_wait(slug):
    """Like Studio.wait, for a job that may end stopped, paused or in error."""
    with _finished:
        assert _finished.wait_for(lambda: not jobs.busy(slug), 60)


# ------------------------------------------------------------------ paid clips

class VideoNet:
    """Answers each creation request with a real little clip. `during` runs while the request is in flight."""

    def __init__(self, clip: bytes):
        self.sent, self.during, self.clip = [], None, clip

    def __call__(self, request):
        self.sent.append(request)
        if self.during:
            run, self.during = self.during, None
            run(request)
        return httpx.Response(200, json={"id": f"int_{len(self.sent)}", "status": "completed", "steps": [{
            "type": "model_output", "content": [{"type": "video", "mime_type": "video/mp4",
                                                 "data": base64.b64encode(self.clip).decode()}]}]})


@pytest.fixture
def video_net(monkeypatch, tmp_path):
    ff("-f", "lavfi", "-i", "color=c=blue:s=64x36:d=1", "-pix_fmt", "yuv420p", str(tmp_path / "answer.mp4"))
    n = VideoNet((tmp_path / "answer.mp4").read_bytes())
    monkeypatch.setattr(config, "STILLS_MODE", False)
    monkeypatch.setattr(clips, "STILLS_MODE", False)
    monkeypatch.setattr(clips, "VEO_CONCURRENCY", 1)          # one clip at a time, so "the next one" is well defined
    monkeypatch.setattr(gemini, "VEO_MODEL", "gemini-omni-test")
    monkeypatch.setattr(gemini, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gemini, "_client", None)
    monkeypatch.setattr(gemini, "_video_client", None)
    monkeypatch.setattr(gemini, "_http_client", lambda: httpx.Client(transport=httpx.MockTransport(n)))
    return n


def clip_project(ids=("1a", "1b"), stage="clips", ceiling=None):
    slug = storage.create_project(storage.unique_slug("c"), {"topic": "c"})["slug"]
    shots = [{"id": i, "scene": 1, "part": k + 1, "duration": 4, "motion_prompt_en": "push in", "image_prompt_en": i, "image": f"images/{i}.png",
              "image_status": "done", "clip_status": "pending"} for k, i in enumerate(ids)]
    storage.update(slug, lambda d: d.update(stage=stage, settings={"duration_min": 1, "genre": "educational"},
                                            approvals={}, job={"state": "idle"},
                                            script={"scenes": [{"id": 1, "shots": shots}]}))
    for k, i in enumerate(ids):
        p = storage.image_file(slug, storage.find_shot(storage.load(slug), i))
        p.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 36), (10 + 40 * k, 20, 30)).save(p)
    if ceiling is not None:
        spend_approval.approve(slug, ceiling, confirm=True)
    return slug


def shot(slug, sid):
    return storage.find_shot(storage.load(slug), sid)


def outcomes(slug):
    return [r["outcome"] for r in costs.video_requests(slug).values()]


def make_clips(slug, ids):
    jobs.submit(slug, "videos", lambda: clips.generate_clips(slug, ids, then_assemble=False))


def test_stop_while_a_clip_is_in_flight_keeps_it_and_sends_no_other(studio, video_net, limits):
    limits(month=1000)
    slug = clip_project(ceiling=50)
    video_net.during = lambda req: projects.stop(slug)
    make_clips(slug, ["1a", "1b"])
    studio_wait(slug)
    assert state(slug) == "stopped" and len(video_net.sent) == 1
    done = shot(slug, "1a")
    assert done["clip_status"] == "done" and (storage.project_dir(slug) / done["clip"].split("?")[0]).read_bytes() == video_net.clip
    assert shot(slug, "1b")["clip_status"] == "pending"
    assert outcomes(slug) == ["success"] and costs.video_counted(slug) == near(PRICE)

    make_clips(slug, clips.pending_clips(slug))                  # Resume: only the clip that was never made
    studio.wait(slug)
    assert len(video_net.sent) == 2 and outcomes(slug) == ["success", "success"]
    assert costs.video_counted(slug) == near(2 * PRICE)


def test_stop_while_a_clip_is_in_flight_and_its_answer_is_lost(studio, video_net, limits):
    limits(month=1000)
    slug = clip_project(ceiling=50)

    def stop_and_lose(request):
        projects.stop(slug)
        raise httpx.ReadTimeout("lost", request=request)
    video_net.during = stop_and_lose
    make_clips(slug, ["1a", "1b"])
    studio_wait(slug)
    assert state(slug) == "stopped" and len(video_net.sent) == 1
    assert shot(slug, "1a")["clip_status"] != "done" and outcomes(slug) == ["unknown"]
    assert costs.video_counted(slug) == near(PRICE)              # it may have been charged, so it stays counted

    make_clips(slug, ["1a"])                                     # asking again must not send it again
    studio_wait(slug)
    assert len(video_net.sent) == 1 and costs.video_counted(slug) == near(PRICE)


# ------------------------------------------------------------------ changing the amount while a job runs

def two_calls(slug):
    """A job that makes one paid call, waits for us, then makes another."""
    first, go = threading.Event(), threading.Event()

    def step():
        ask()
        first.set()
        assert go.wait(30)
        ask()
    jobs.submit(slug, "voice", step)
    assert first.wait(30)
    return go


@pytest.mark.parametrize("new,sent,end", [(0.0, 1, "paused"), (None, 1, "paused"), (40.0, 2, "done")],
                         ids=["lowered", "cancelled", "raised"])
def test_the_amount_changed_while_a_job_runs_rules_the_next_call(web, net, limits, new, sent, end):
    limits(month=1000)
    slug = clip_project(stage="voice", ceiling=5)
    go = two_calls(slug)
    counted = costs.video_counted(slug)
    r = web.post(f"/api/projects/{slug}/budget", json={"max_usd": new, "confirm": True})
    assert r.status_code == 200 and state(slug) == "running"     # changing it neither stops nor restarts the job
    go.set()
    studio_wait(slug)
    assert state(slug) == end and len(net.sent) == sent
    if sent == 1:
        assert costs.video_counted(slug) == near(counted)        # what was already bought stays counted
    changes = storage.load(slug)["spend_approvals"]
    assert [(c["from"], c["to"]) for c in changes] == [(None, 5.0), (5.0, new)]


def test_lowering_the_amount_does_not_abandon_the_call_in_flight(web, net, limits, monkeypatch):
    limits(month=1000)
    slug = clip_project(stage="voice", ceiling=5)
    sending, lowered = threading.Event(), threading.Event()

    def slow(request):
        sending.set()
        assert lowered.wait(30)
        return net(request)
    monkeypatch.setattr(gemini, "_http_client", lambda: httpx.Client(transport=httpx.MockTransport(slow)))
    jobs.submit(slug, "voice", lambda: ask())
    assert sending.wait(30)
    assert web.post(f"/api/projects/{slug}/budget", json={"max_usd": 0, "confirm": True}).status_code == 200
    lowered.set()
    studio_wait(slug)
    assert state(slug) == "done" and len(net.sent) == 1 and costs.video_counted(slug) > 0


# ------------------------------------------------------------------ rejecting a clip without the money to remake it

def finished_clip(ceiling, stage="clips"):
    slug = clip_project(ids=("1a",), stage=stage, ceiling=ceiling)
    path = storage.clip_file(slug, shot(slug, "1a"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"the clip you paid for")
    storage.update(slug, lambda d: storage.find_shot(d, "1a").update(clip=f"video/{path.name}", clip_status="done"))
    return slug, path


def reject(web, slug):
    return web.post(f"/api/projects/{slug}/shots/1a/clip/reject", json={"feedback": ""})


@pytest.mark.parametrize("ceiling", [None, 0.0, round(8 * config.VEO_PRICE_PER_SECOND - 0.01, 2)],
                         ids=["not approved", "nothing left", "less than one clip"])
def test_a_clip_is_not_thrown_away_when_it_could_not_be_remade(web, video_net, limits, ceiling):
    limits(month=1000)
    slug, path = finished_clip(ceiling)
    before = shot(slug, "1a")
    r = reject(web, slug)
    assert r.status_code == 409 and ("approve" in r.json()["detail"].lower())
    assert video_net.sent == [] and path.read_bytes() == b"the clip you paid for" and shot(slug, "1a") == before
    assert not (path.parent / "kept").exists() and state(slug) == "idle"


def test_a_test_clip_is_not_thrown_away_either(web, video_net, limits):
    limits(month=1000)
    slug, path = finished_clip(0.0, stage="test_video")
    storage.update(slug, lambda d: d.update(test={"video": {"shot_id": "1a", "file": f"video/{path.name}",
                                                            "status": "ready", "n": 1}}))
    r = web.post(f"/api/projects/{slug}/test-video/reject", json={"feedback": ""})
    assert r.status_code == 409 and video_net.sent == [] and path.read_bytes() == b"the clip you paid for"


def test_with_enough_approved_a_rejected_clip_is_kept_and_remade_once(web, video_net, limits):
    limits(month=1000)
    slug, path = finished_clip(50)
    assert reject(web, slug).status_code == 200
    studio_wait(slug)
    assert len(video_net.sent) == 1 and shot(slug, "1a")["clip_status"] == "done"
    kept = list((path.parent / "kept").iterdir())
    assert [k.read_bytes() for k in kept] == [b"the clip you paid for"]


def test_a_nearly_used_up_month_still_never_destroys_the_clip(web, video_net, limits):
    """The month is only checked for being used up, so the rejection goes ahead and the redo pauses. The paid clip
    is moved to video/kept, not deleted."""
    limits(month=costs.month_total() + 0.01)
    slug, path = finished_clip(50)
    assert reject(web, slug).status_code == 200
    studio_wait(slug)
    assert video_net.sent == [] and state(slug) == "paused"
    assert [k.read_bytes() for k in (path.parent / "kept").iterdir()] == [b"the clip you paid for"]


# ------------------------------------------------------------------ an economy batch across a restart

class PowerCut(BaseException):
    """Ends the worker the way a killed process would: the saved record still says the step is running."""


def waiting_batch(studio, batch, monkeypatch, ceiling=50):
    """A video whose economy batch has been sent and not collected when the studio dies."""
    scenes = [{"narration_hi": f"दृश्य {i} की बात। " * 3, "visual_en": f"visual {i}", "characters": [], "est_seconds": 5,
               "fact_ids": []} for i in range(1, 6)]                  # enough pictures left over to be worth a batch
    monkeypatch.setattr(llm, "generate_script", lambda **k: {**fake_script(), "scenes": scenes})
    slug = projects.create(NewProject(topic="economy", duration_min=1, research=False, approve_usd=ceiling))["slug"]
    studio.wait(slug)
    approvals.approve_script(slug)
    studio.wait(slug)
    approvals.approve_voice(slug)
    studio.wait(slug)
    def alive(name):                                            # the shape the real status() returns
        return {"ok": True, "done": True, "succeeded": 0, "failed": 0, "file": "f", "state": "JOB_STATE_SUCCEEDED"}

    def cut(name):
        raise PowerCut()
    monkeypatch.setattr(batch_images, "status", cut)
    approvals.approve_test_image(slug, approvals.DrawMode(economy=True))
    studio_wait(slug)
    monkeypatch.setattr(batch_images, "status", alive)
    d = storage.load(slug)
    ids = d["image_batch"]["ids"]
    assert len(ids) >= 3 and state(slug) == "running" and batch.created == 1
    batch.rows = [row(k) for k in ids]
    costs._live.clear()                                           # nothing is remembered in memory
    from app import main
    main.recover_interrupted_jobs()
    assert state(slug) == "error" and storage.load(slug)["job"]["interrupted"]
    return slug, ids


def batch_lines(slug):
    return [e for e in costs.entries(project_slug=slug) if "batch" in (e.get("note") or "")]


def check_collected(slug, ids, batch, counted_before):
    d = storage.load(slug)
    assert state(slug) == "done", d["job"]
    assert batch.created == 1 and "image_batch" not in d
    assert all(storage.find_shot(d, i)["image_status"] == "done" and
               storage.image_file(slug, storage.find_shot(d, i)).exists() for i in ids)
    one = costs.price("image", 100, 1000) * batch_images.BATCH_DISCOUNT
    assert costs.video_counted(slug) < counted_before            # the hold became the real price, once
    assert costs.video_counted(slug) == near(len(ids) * one)
    assert not [u for u in costs.uncertain() if u["outcome"] == "batch-open"]


@pytest.mark.parametrize("how", ["resume button", "by itself"])
def test_a_batch_is_collected_after_a_restart_and_never_bought_twice(studio, batch, limits, monkeypatch, how):
    limits(month=1000)
    slug, ids = waiting_batch(studio, batch, monkeypatch)
    held = costs.video_counted(slug)
    spend_approval.approve(slug, round(held + 0.01, 2), confirm=True)   # no room for a second batch
    if how == "resume button":
        projects.resume(slug, paid=True)
    else:
        real = prefs.value
        monkeypatch.setattr(prefs, "value", lambda k: True if k == "AUTO_RESUME" else real(k))
        assert revive.videos() == [slug]
    studio_wait(slug)
    check_collected(slug, ids, batch, held)


def test_the_batch_name_is_on_disk_for_the_restart(studio, batch, limits, monkeypatch):
    limits(month=1000)
    slug, ids = waiting_batch(studio, batch, monkeypatch)
    saved = json.loads((storage.project_dir(slug) / "project.json").read_text())
    assert saved["image_batch"]["name"] == "batches/1" and saved["image_batch"]["ids"] == ids
    assert costs.video_counted(slug) == near(sum(e["usd"] for e in batch_lines(slug)))
