"""PE0 follow-up: nothing buys video by itself, and paid clips and finished videos are never lost."""
import hashlib
import importlib
import time

import httpx2 as httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from app.ai import gemini
from app.api import approvals, editing, projects
from app.api.schemas import NewProject, Rejection
from app.bhim import orchestrator
from app.core import config, costs
from app.core.errors import VideoOutcomeUnknown
from app.pipeline import images, jobs
from app.studio import revive, storage

from conftest import ff

resume_module = importlib.import_module("app.pipeline.resume")
assembly = importlib.import_module("app.pipeline.assemble")   # the package exports functions of the same names

STAGES = ("voice", "test_image", "images", "test_video", "clips", "review")
STEPS = ("voice", "images", "image 1a", "test image", "test video", "videos", "clip 1a", "assemble", "finalize")
PAID = {"test video", "videos"}


def interrupted(slug, stage, step):
    storage.create_project(slug, {"stage": stage, "topic": "t", "settings": {}, "approvals": {}, "test": {},
                                  "job": {"name": step, "state": "error", "interrupted": True, "updated_at": time.time()},
                                  "script": {"title_hi": "क", "scenes": [{"id": 1, "shots": []}]}})


@pytest.fixture
def submitted(studio, monkeypatch):
    seen = []
    monkeypatch.setattr(resume_module, "submit", lambda slug, name, fn: seen.append(name))
    return seen


@pytest.mark.parametrize("stills", [True, False])
@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("step", STEPS)
def test_automatic_resume_never_reaches_video_generation(submitted, monkeypatch, stills, stage, step):
    monkeypatch.setattr(resume_module, "STILLS_MODE", stills)
    interrupted("p", stage, step)
    revive.videos()
    assert not PAID & set(submitted), submitted


@pytest.mark.parametrize("stage,step", [("clips", "voice"), ("clips", "images"), ("test_video", "images"),
                                        ("test_video", "voice")])
def test_interrupted_step_before_paid_video_waits_for_the_creator(submitted, monkeypatch, stage, step):
    monkeypatch.setattr(resume_module, "STILLS_MODE", False)
    interrupted("p", stage, step)
    revive.videos()
    job = storage.load("p")["job"]
    assert submitted == [] and job["state"] == "paused" and "press Resume" in job["message"]
    assert revive.videos() == []                     # and it is not tried again
    assert projects.resume("p")["resumed"] == resume_module.WAITS_FOR_YOU and submitted == []   # chat / BHIM
    projects.resume_button("p")                      # the creator's own click
    assert submitted == ["videos" if stage == "clips" else "test video"]


def test_work_started_by_itself_cannot_buy_video(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "STILLS_MODE", False)
    pic = tmp_path / "a.png"
    Image.new("RGB", (16, 9)).save(pic)
    with revive._by_itself(), pytest.raises(RuntimeError, match="waits for you"):
        gemini.video("x", pic, 4, tmp_path / "o.mp4")
    assert not list(costs.video_requests().values()) or all(r.get("shot") for r in costs.video_requests().values())


def test_the_mark_follows_jobs_and_resumed_chats(studio, monkeypatch):
    seen = []
    storage.create_project("p", {"stage": "images", "topic": "t", "settings": {}})
    with revive._by_itself():
        jobs.submit("p", "probe", lambda: seen.append(costs.automatic.get()))
    studio.wait("p")
    from app.bhim import store
    sid = store.new_session()["id"]
    store.update(sid, lambda x: x.__setitem__("turn", {"state": "error", "interrupted": True, "at": time.time()}))
    monkeypatch.setattr(orchestrator, "_turn", lambda s: seen.append(costs.automatic.get()))
    revive.chats()
    end = time.time() + 20
    while len(seen) < 2 and time.time() < end:
        time.sleep(0.05)
    assert seen == [True, True] and not costs.automatic.get()


# ---------------------------------------------------------------- Veo: before sending vs ambiguous

@pytest.fixture
def veo(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "STILLS_MODE", False)
    monkeypatch.setattr(costs, "DIR", tmp_path / "costs")
    monkeypatch.setattr(gemini, "VEO_MODEL", "veo-test")
    monkeypatch.setattr(gemini, "GEMINI_API_KEY", "fake")
    monkeypatch.setattr(gemini, "_client", None)
    monkeypatch.setattr(gemini, "_video_client", None)
    sent = []
    monkeypatch.setattr(gemini, "_http_client",
                        lambda: httpx.Client(transport=httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(500))))
    pic = tmp_path / "a.png"
    Image.new("RGB", (16, 9)).save(pic)
    costs.project.set("p")
    yield sent, lambda: gemini.video("x", pic, 4, tmp_path / "o.mp4", shot_id="1a")
    costs.project.set(None)


def test_veo_refused_by_the_library_before_sending_is_not_charged(veo):
    sent, ask = veo                                   # the real library: it refuses Veo for this kind of key
    for _ in range(2):
        with pytest.raises(RuntimeError, match="nothing was sent or charged"):
            ask()
    rows = list(costs.video_requests("p").values())
    assert not sent and [r["outcome"] for r in rows] == ["confirmed_failure"] * 2
    assert sum(r["counted_usd"] for r in rows) == 0 and not costs.unresolved("p")


@pytest.mark.parametrize("error,reached_network", [(httpx.ReadTimeout("t"), False), (httpx.RemoteProtocolError("d"), False),
                                                   (RuntimeError("?"), False), (ValueError("bad answer"), True),
                                                   (TypeError("odd"), True)])
def test_veo_ambiguous_failures_stay_charged(veo, monkeypatch, error, reached_network):
    def generate_videos(**kw):
        if reached_network:
            gemini._mark_sent(None)
        raise error
    fake = type("C", (), {"models": type("M", (), {"generate_videos": staticmethod(generate_videos)})()})()
    monkeypatch.setattr(gemini, "video_client", lambda: fake)
    with pytest.raises(VideoOutcomeUnknown):
        veo[1]()
    r = next(iter(costs.video_requests("p").values()))
    assert r["outcome"] == "unknown" and r["may_have_charged"] and r["counted_usd"] > 0


# ---------------------------------------------------------------- paid clips and finished videos

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def clip(path, colour="red", size="320x180"):
    path.parent.mkdir(exist_ok=True)
    ff("-f", "lavfi", "-i", f"color=c={colour}:s={size}:d=2:r=30", "-pix_fmt", "yuv420p", str(path))


@pytest.fixture
def made(studio):
    """A finished-for-review video whose shots all have a paid clip, as the three protected projects do."""
    slug = projects.create(NewProject(topic="उल्लू क्यों जागते हैं", duration_min=0.5, research=False))["slug"]
    d = studio.to_review(slug)
    size = "180x320" if (d["settings"].get("orientation") == "vertical") else "320x180"
    for sh in storage.all_shots(d):
        f = storage.clip_file(slug, sh)
        clip(f, size=size)                        # a clip has the shape of its video, as Google is asked for it
        jobs._update_shot(slug, sh["id"], clip=storage.rel(f, slug), clip_status="done")
    root = storage.project_dir(slug)
    d = storage.load(slug)
    final = assembly.finished_video(d)
    return slug, root, final, {f.name: sha(f) for f in (root / "video").glob("*.mp4")}


def clips_intact(root, before):
    have = {sha(f) for f in (root / "video").rglob("*.mp4")}
    assert set(before.values()) <= have


def test_reassembly_needs_a_yes_and_keeps_the_old_video(studio, made, monkeypatch):
    slug, root, final, clips_before = made
    before = sha(final)
    with pytest.raises(HTTPException) as e:
        editing.assemble(slug)
    assert e.value.status_code == 409 and sha(final) == before
    assembly.assemble(slug)                          # any other caller: nothing is replaced
    d = storage.load(slug)
    assert sha(final) == before and d["final"]["stale"] and d["job"]["warnings"] == assembly.KEPT_MESSAGE

    used = []
    real = assembly.media.normalize_clip
    monkeypatch.setattr(assembly.media, "normalize_clip", lambda a, *rest: used.append(a) or real(a, *rest))
    editing.assemble(slug, replace=True)             # stills mode: the clips you already have are used
    d = studio.wait(slug)
    assert len(used) == len(storage.all_shots(d)) and "existing clips reused" in d["final"]["checks"][0]["detail"]
    assert before in {sha(f) for f in (root / "publish" / "previous").glob("*.mp4")}
    clips_intact(root, clips_before)


def test_interrupted_assembly_leaves_the_finished_video(studio, made, monkeypatch):
    slug, root, final, clips_before = made
    before = sha(final)
    srt = next((root / "publish").glob("*.srt"))
    srt_before = sha(srt)

    def cut(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(assembly.media, "burn_subtitles", cut)
    with pytest.raises(KeyboardInterrupt):
        assembly.assemble(slug, replace=True)
    assert sha(final) == before and sha(srt) == srt_before
    clips_intact(root, clips_before)


@pytest.mark.parametrize("step", ["voice", "images", "assemble"])
def test_automatic_resume_keeps_the_finished_video(studio, made, step):
    slug, root, final, clips_before = made
    before = sha(final)
    storage.update(slug, lambda x: x.update(job={"name": step, "state": "error", "interrupted": True,
                                                 "updated_at": time.time()}))
    assert revive.videos() == [slug]
    studio.wait(slug)
    assert sha(final) == before
    clips_intact(root, clips_before)


def test_rejecting_a_picture_keeps_the_paid_clip(studio, made, confirms):
    slug, root, final, clips_before = made
    before, sid = sha(final), storage.all_shots(storage.load(slug))[0]["id"]
    approvals.reject_image(slug, sid, Rejection(feedback=""))
    d = studio.wait(slug)
    shot = storage.find_shot(d, sid)
    assert not shot["clip"] and (root / shot["kept_clips"][0]).is_file() and sha(final) == before
    clips_intact(root, clips_before)
    app_main = __import__("app.main").main
    with TestClient(app_main.app, base_url="http://127.0.0.1:8000") as c:           # accessible from the web page
        listed = [f["path"] for f in c.get(f"/api/projects/{slug}/files").json()["video"]]
    assert shot["kept_clips"][0] in listed


def test_other_removals_and_rewrites_keep_clips(studio, made):
    slug, root, final, clips_before = made
    d = storage.load(slug)
    first, second = storage.all_shots(d)[:2]
    from app.pipeline import clips as clip_steps
    clip_steps.reject_clip_now(slug, first["id"])
    jobs.keep_clip(slug, storage.clip_file(slug, second))
    clip(storage.clip_file(slug, second), "blue")                # as a new generation would
    images.reject_image_now(slug, second["id"])
    from app.pipeline import scenes
    scenes.delete_scene(slug, d["script"]["scenes"][0]["id"]) if len(d["script"]["scenes"]) > 1 else \
        scenes._delete_scene_media(slug, storage.load(slug)["script"]["scenes"][0], "test", audio=False)
    clips_intact(root, clips_before)


def test_reopening_keeps_videos_and_clips(studio, made):
    slug, root, final, clips_before = made
    studio.finish(slug)
    before = sha(final)
    projects.reopen(slug)
    assert sha(final) == before and storage.load(slug)["stage"] == "review"
    with pytest.raises(HTTPException):
        editing.assemble(slug)
    assert sha(final) == before
    clips_intact(root, clips_before)


# ---------------------------------------------------------------- a long video made of parts

@pytest.fixture
def long_video(studio, monkeypatch):
    """Two approved parts, ready to be joined. The YouTube kit step is skipped."""
    from app import pipeline
    monkeypatch.setattr(pipeline, "finalize", lambda slug: None)
    for k, colour in ((1, "red"), (2, "blue")):
        slug = f"long-part-{k}"
        storage.create_project(slug, {"topic": "t", "stage": "done", "settings": {}, "approvals": {},
                                      "part_of": {"id": "long", "k": k, "n": 2},
                                      "script": {"title_hi": "क", "slug_en": "story", "characters": [], "scenes": []},
                                      "final": {"video": "publish/v.mp4", "srt": "publish/v.srt"}})
        clip(storage.project_dir(slug) / "publish" / "v.mp4", colour)
        ff("-f", "lavfi", "-i", "sine=duration=2", "-i", str(storage.project_dir(slug) / "publish" / "v.mp4"),
           "-map", "1:v", "-map", "0:a", "-shortest", str(storage.project_dir(slug) / "publish" / "a.mp4"))
        (storage.project_dir(slug) / "publish" / "a.mp4").replace(storage.project_dir(slug) / "publish" / "v.mp4")
    storage.create_project("long", {"topic": "t", "kind": "series", "stage": "parts", "approvals": {},
                                    "settings": {"duration_min": 1, "autopilot": False},
                                    "series": {"n": 2, "publish_as": "one", "parts": [
                                        {"k": k, "slug": f"long-part-{k}", "status": "done"} for k in (1, 2)]}})
    return "long"


def merged(studio, slug, **kw):
    projects.merge_parts(slug, **kw)
    return studio.wait(slug)


def test_merging_again_needs_a_yes_and_keeps_the_old_video(studio, long_video):
    from app.studio import overview, series
    d = merged(studio, long_video)                                    # the first complete video: nothing to ask about
    final = assembly.finished_video(d)
    assert final and series.merge_action(d, "m", "q")["url"].endswith("/parts/merge?replace=true")
    final.write_bytes(final.read_bytes() + b"OLD")
    before = sha(final)
    storage.update(long_video, lambda x: x.update(stage="parts", job={"state": "idle"}))   # a part was re-opened
    d = storage.load(long_video)
    assert "replaces your finished" in series.merge_action(d, "m", "q")["confirm"]
    with pytest.raises(HTTPException) as e:
        projects.merge_parts(long_video)
    assert e.value.status_code == 409 and sha(final) == before
    series.build_complete(long_video)                                 # any caller without the yes
    assert sha(final) == before
    merged(studio, long_video, replace=True)
    assert sha(final) != before and before in {sha(f) for f in (final.parent / "previous").glob("*.mp4")}
    assert overview                                                   # imported: the page's action comes from here


def test_an_interrupted_merge_keeps_the_complete_video(studio, long_video, monkeypatch):
    from app.studio import series
    final = assembly.finished_video(merged(studio, long_video))
    before = sha(final)

    def cut(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(series.media, "quality_check", cut)
    monkeypatch.setattr(series, "_read_srt", cut)                     # stops before the new file is swapped in
    srt = storage.project_dir("long-part-1") / "publish" / "v.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nx\n", encoding="utf-8")
    with pytest.raises(KeyboardInterrupt):
        series.build_complete(long_video, replace=True)
    assert sha(final) == before


def test_autopilot_does_not_replace_a_complete_video(studio, long_video):
    from app.api import autopilot
    final = assembly.finished_video(merged(studio, long_video))
    before = sha(final)
    storage.update(long_video, lambda x: (x.update(stage="parts", job={"state": "done"}),
                                          x["settings"].__setitem__("autopilot", True)) and None)
    autopilot.advance(long_video)
    d = storage.load(long_video)
    assert not d.get("queue") and sha(final) == before and d["settings"]["autopilot"] is False
    assert any("Create full video" in e["event"] for e in d["log"])


def test_autopilot_never_makes_the_full_video_by_itself(studio, long_video):
    from app.api import autopilot
    storage.update(long_video, lambda x: x["settings"].__setitem__("autopilot", True))
    autopilot.advance(long_video)
    d = storage.load(long_video)
    assert not d.get("queue") and not assembly.finished_video(d) and d["settings"]["autopilot"] is False
