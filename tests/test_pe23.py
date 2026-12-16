"""PE2.3: compare, approve, lock and roll back takes.

The real gemini.image, gemini.tts and gemini.video run over a fake network (see test_assets). Nothing leaves the computer."""
import json
import subprocess
import threading
from pathlib import Path

import pytest

from app import pipeline
from app.ai import gemini
from app.api import approvals, assistant as assistant_api, editing
from app.api.schemas import Rejection
from app.core import config
from app.pipeline import jobs
from app.studio import assets, assistant, storage, takes
from conftest import fake_script
from test_assets import approve_to_the_end, net, old_project, project, web  # noqa: F401
from test_takes import contents, media_hashes, png, sha
# ruff: noqa: F811 - the imported names are pytest fixtures

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def made(studio, web, net, monkeypatch):
    """A whole video, re-opened for editing: every picture and voice-over generated (by the fake) and approved."""
    monkeypatch.setattr(gemini, "read_text_in_image", lambda p: fake_script()["title_hi"])
    slug = approve_to_the_end(studio, web)
    storage.update(slug, lambda d: d.__setitem__("stage", "review"))
    return slug


def shot(slug, i=-1):
    return storage.all_shots(storage.load(slug))[i]


def picture(slug, i=-1):
    return takes.shot_slots(shot(slug, i))[0]


def scene(slug, i=0):
    return storage.load(slug)["script"]["scenes"][i]


def voice(slug, i=0):
    return takes.scene_voice(scene(slug, i)["id"])


def read(slug, path) -> bytes:
    return (storage.project_dir(slug) / path).read_bytes()


def yes(fn):
    """Run as your confirmed request."""
    tok = takes.CONFIRMED.set(True)
    try:
        return fn()
    finally:
        takes.CONFIRMED.reset(tok)


def redraw(studio, slug, prompt="something else entirely"):
    yes(lambda: approvals.reject_image(slug, shot(slug)["id"], Rejection(prompt=prompt)))
    studio.wait(slug)


def rerecord(studio, slug):
    yes(lambda: approvals.rerecord_scene(slug, scene(slug)["id"]))
    studio.wait(slug)


def the_takes(slug, path):
    return takes.takes(slug, path)["takes"]


def state(slug):
    """What a refused action must leave exactly as it was."""
    d = storage.load(slug)
    files = {p: h for p, h in contents(slug).items()
             if p not in ("project.json", "PROGRESS.md", "asset-records.jsonl") and not p.startswith("work/")}
    return files, d["script"], d["stage"]


# ------------------------------------------------------------------ comparing

def test_picture_takes_show_what_made_them_and_which_is_in_use(studio, web, made):
    path = picture(made)
    first = read(made, path)
    redraw(studio, made)
    got = web.get(f"/api/projects/{made}/takes/slot", params={"path": path}).json()
    now, before = got["takes"][0], next(t for t in got["takes"] if t["sha256"] == sha(first))
    assert now["current"] and not before["current"] and now["sha256"] == got["current"] == sha(read(made, path))
    for t in (now, before):
        assert t["prompt"] and t["model"] and t["settings"]["aspect"] == "9:16" and t["at"] and t["billing"]["usd"] > 0
        assert sha(read(made, t["file"])) == t["sha256"]
    assert before["status"] == "rejected" and before["approved_before"] and now["status"] is None
    listed = {s["path"]: s for s in web.get(f"/api/projects/{made}/takes").json()["slots"]}
    assert listed[path]["takes"] >= 2 and listed[voice(made)]["type"] == "voice"


def test_voice_takes_can_be_played_and_compared(studio, web, made):
    path = voice(made)
    first = read(made, path)
    rerecord(studio, made)
    got = the_takes(made, path)
    assert {sha(first), sha(read(made, path))} <= {t["sha256"] for t in got}
    for t in got:
        assert t["origin"] == "recording" and t["prompt"] and t["model"] and t["settings"]["voice"] and t["billing"]["usd"] >= 0
        assert sha(read(made, t["file"])) == t["sha256"]
    assert next(t for t in got if t["sha256"] == sha(first))["approved_before"]


def old_video():
    """A project from before there were records, with its picture under the studio's usual name."""
    slug = old_project()
    sh = storage.all_shots(storage.load(slug))[0]
    storage.image_file(slug, sh).write_bytes(png((8, 8, 8)))
    storage.update(slug, lambda d: storage.find_shot(d, sh["id"]).update(image=takes.shot_slots(sh)[0]))
    return slug


def clip_video(net, monkeypatch):
    """A video at the clips step with one shot that has a picture, and AI video switched on."""
    monkeypatch.setattr(config, "STILLS_MODE", False)
    monkeypatch.setattr(gemini, "VEO_MODEL", "gemini-omni-test")
    slug = old_project()
    storage.update(slug, lambda d: d.update(stage="clips"))
    d = storage.load(slug)
    sh = storage.all_shots(d)[0]
    start = storage.image_file(slug, sh)
    start.write_bytes(png((3, 3, 3)))
    out = storage.clip_file(slug, sh)
    clips = []
    for extra in (b"one", b"two"):
        net.clip = net.clip + extra
        jobs.keep_clip(slug, out)
        gemini.video("push", start, 4, out, shot_id=sh["id"])
        clips.append(out.read_bytes())
    storage.update(slug, lambda x: storage.find_shot(x, sh["id"]).update(clip=storage.rel(out, slug), clip_status="done"))
    return slug, takes.shot_slots(sh)[1], clips


def test_clip_takes_and_rollback(studio, net, monkeypatch):
    slug, path, (one, two) = clip_video(net, monkeypatch)
    got = the_takes(slug, path)
    assert {sha(one), sha(two)} == {t["sha256"] for t in got} and all(t["prompt"] == "push" for t in got)
    from app.media import ffmpeg
    monkeypatch.setattr(ffmpeg, "duration", lambda p: 4.0)
    takes.use(slug, path, sha(one), sha(two))
    assert read(slug, path) == one and {sha(one), sha(two)} <= media_hashes(slug)


# ------------------------------------------------------------------ approval and rollback

def test_approve_and_reject_a_take(studio, web, made):
    path = picture(made)
    first = sha(read(made, path))
    redraw(studio, made)
    new = sha(read(made, path))
    base = f"/api/projects/{made}/takes"
    assert web.post(f"{base}/approve", json={"path": path, "sha256": new}).status_code == 200
    assert takes.approval(made, path) == "approved"
    assert web.post(f"{base}/reject", json={"path": path, "sha256": first}).status_code == 200
    old = next(t for t in the_takes(made, path) if t["sha256"] == first)
    assert old["status"] == "rejected" and old["approved_before"] and old["file"]          # still there
    r = web.post(f"{base}/reject", json={"path": path, "sha256": new})
    assert r.status_code == 409 and "in use" in r.json()["detail"]
    assert old["decisions"][0]["status"] == "approved" and old["decisions"][-1]["status"] == "rejected"


def test_an_earlier_take_comes_back_byte_for_byte_and_nothing_is_lost(studio, web, made):
    path = picture(made)
    first = read(made, path)
    redraw(studio, made)
    second = read(made, path)
    body = {"path": path, "sha256": sha(first), "current": sha(second)}
    assert web.post(f"/api/projects/{made}/takes/use", json=body).status_code == 200
    assert read(made, path) == first and takes.approval(made, path) == "approved"
    assert {sha(first), sha(second)} <= media_hashes(made)
    d = storage.load(made)
    assert d["final"]["stale"] and shot(made)["image_status"] == "done"
    # and forward again: the newer take was never lost. The one in use is approved, so this needs your yes
    body = {"path": path, "sha256": sha(second), "current": sha(first)}
    r = web.post(f"/api/projects/{made}/takes/use", json=body)
    assert r.status_code == 409 and r.json()["confirm"] == "replace_approved" and read(made, path) == first
    assert web.post(f"/api/projects/{made}/takes/use?replace_approved=true", json=body).status_code == 200
    assert read(made, path) == second
    history = [e["event"] for e in takes.takes(made, path)["history"]]
    assert history.count("used") == 2


def test_going_back_preserves_a_file_in_use_that_has_no_take(studio, made):
    path = picture(made)
    first = sha(read(made, path))
    redraw(studio, made)
    (storage.project_dir(made) / path).write_bytes(png((250, 1, 1)))          # put there from outside the studio
    other = sha(read(made, path))
    assert other not in {sha(p.read_bytes()) for p in (storage.project_dir(made) / "takes").rglob("*") if p.is_file()}
    yes(lambda: takes.use(made, path, first, other))
    assert sha(read(made, path)) == first and other in media_hashes(made)


def test_a_voice_over_rolls_back_with_its_timing_and_words(studio, made):
    path = voice(made)
    before = scene(made)
    first = read(made, path)
    effects = read(made, before["sfx_audio"]) if before.get("sfx_audio") else None
    rerecord(studio, made)
    second = read(made, path)
    assert second != first
    takes_now = {t["sha256"] for t in the_takes(made, path)}
    yes(lambda: takes.use(made, path, sha(first), sha(second)))
    after = scene(made)
    assert read(made, path) == first
    for k in ("audio_duration", "spoken_text", "timeline", "scene_duration", "voice"):
        assert after.get(k) == before.get(k), k
    assert bool(after.get("sfx_audio")) == bool(effects) and (effects is None or read(made, after["sfx_audio"]) == effects)
    assert takes_now == {t["sha256"] for t in the_takes(made, path)} and {sha(first), sha(second)} <= media_hashes(made)


def test_a_stale_view_changes_nothing(studio, web, made):
    path = picture(made)
    first = sha(read(made, path))
    redraw(studio, made)
    now = read(made, path)
    r = web.post(f"/api/projects/{made}/takes/use", json={"path": path, "sha256": first, "current": first})
    assert r.status_code == 409 and "since you looked" in r.json()["detail"] and read(made, path) == now


def test_only_this_videos_files_can_be_named(studio, web, made):
    for path in ("project.json", "../x/project.json", "takes/images/a.png", "images/nope.png"):
        r = web.post(f"/api/projects/{made}/takes/lock", json={"path": path})
        assert r.status_code == 409, path
        assert web.get(f"/api/projects/{made}/takes/slot", params={"path": path}).status_code == 409


# ------------------------------------------------------------------ locks

def lock(slug, *paths):
    for p in paths:
        takes.lock(slug, p)


def test_locking_and_unlocking(studio, web, made):
    path = picture(made)
    base = f"/api/projects/{made}/takes"
    assert web.post(f"{base}/lock", json={"path": path}).status_code == 200
    assert web.post(f"{base}/lock", json={"path": path}).status_code == 200  # idempotent
    assert web.get(f"/api/projects/{made}").json()["locks"] == [path]
    assert web.get(f"{base}/slot", params={"path": path}).json()["locked"]
    assert web.post(f"{base}/unlock", json={"path": path}).status_code == 200
    assert assets.locks(made) == set()
    redraw(studio, made)                                                  # free again
    events = [e["event"] for e in takes.takes(made, path)["history"]]
    assert [e for e in events if e.endswith("locked")] == ["locked", "unlocked"]


@pytest.mark.parametrize("how", ["button", "pipeline", "regenerate", "generate", "put", "discard", "reject_file", "library"])
def test_a_locked_picture_cannot_be_redrawn_or_replaced(studio, web, made, net, tmp_path, how):
    path = picture(made)
    sh = shot(made)
    lock(made, path)
    before, sent = state(made), len(net.sent)
    root = storage.project_dir(made)
    (tmp_path / "other.png").write_bytes(png((1, 2, 3)))
    if how == "library":
        r = web.post("/api/library/delete", json={"items": [{"type": "project", "id": made, "path": path}]}).json()
        assert not r["deleted"] and "locked" in r["refused"][0]["reason"]
    else:
        act = {"button": lambda: yes(lambda: approvals.reject_image(made, sh["id"], Rejection(feedback="x"))),
               "pipeline": lambda: pipeline.reject_image_now(made, sh["id"]),
               "regenerate": lambda: pipeline.regenerate_image(made, sh["id"], "make it night", None),
               "generate": lambda: gemini.image("new", root / path, fresh=True),
               "put": lambda: assets.put(tmp_path / "other.png", root / path),
               "discard": lambda: assets.discard(root / path),
               "reject_file": lambda: jobs.delete_rejected(made, path, "picture")}[how]
        with pytest.raises(assets.Locked):
            act()
    assert state(made) == before and len(net.sent) == sent


def test_a_locked_picture_survives_resume(studio, made, net):
    path = picture(made)
    other = picture(made, 0)
    lock(made, path)
    content, sent = read(made, path), len(net.sent)
    ids = [shot(made, 0)["id"], shot(made)["id"]]
    def pending(d):
        for i in ids:
            storage.find_shot(d, i).update(image_status="pending")
    storage.update(made, pending)
    (storage.project_dir(made) / other).unlink()
    jobs.submit(made, "images", lambda: pipeline.generate_images(made, ids))
    studio.wait(made)
    assert read(made, path) == content and (storage.project_dir(made) / other).exists()      # the rest is still done
    assert len(net.sent) <= sent + 1                                 # at most the unlocked shot was drawn
    assert any("locked - left as" in e["event"] for e in storage.load(made)["log"])


@pytest.mark.parametrize("how", ["new visual", "redraw", "remove", "endpoint", "replan", "new plan", "back to script"])
def test_a_locked_picture_survives_replanning(studio, made, net, how):
    path = picture(made)
    sid = shot(made)["scene"]
    lock(made, path)
    if how == "back to script":
        storage.update(made, lambda d: d.__setitem__("stage", "voice"))
    before, sent = state(made), len(net.sent)
    act = {"new visual": lambda: pipeline.edit_scene(made, sid, None, "a completely different place"),
           "redraw": lambda: pipeline.edit_scene(made, sid, None, None, redraw_images=True),
           "remove": lambda: pipeline.delete_scene(made, sid),
           "endpoint": lambda: yes(lambda: editing.remove_scene(made, sid)),
           "replan": lambda: pipeline.scenes._replan_scene(made, sid),
           "new plan": lambda: pipeline.plan_and_test_image(made),
           "back to script": lambda: yes(lambda: approvals.back_to_script(made))}[how]
    with pytest.raises(assets.Locked):
        act()
    studio.wait(made)
    assert state(made) == before and len(net.sent) == sent


def test_a_locked_voice_over_survives_every_way_of_recording_it(studio, made, net):
    path = voice(made)
    sid = scene(made)["id"]
    lock(made, path)
    content, record = read(made, path), scene(made)
    for act in (lambda: yes(lambda: approvals.rerecord_scene(made, sid)),
                lambda: pipeline.edit_scene(made, sid, "बिल्कुल नए शब्द।", None),
                lambda: pipeline.delete_scene(made, sid),
                lambda: assets.put(storage.project_dir(made) / picture(made), storage.project_dir(made) / path)):
        with pytest.raises(assets.Locked):
            act()
    for act in (lambda: yes(lambda: approvals.rerecord_all(made)),                  # the others are recorded, this one not
                lambda: jobs.submit(made, "voice", lambda: pipeline.record_voice(made, fresh=True))):
        try:
            act()
        except assets.Locked:
            pass                                                                   # a video with only this scene
        studio.wait(made)
        assert read(made, path) == content and scene(made) == record


def test_autopilot_and_the_assistant_cannot_get_past_a_lock(studio, made, net):
    path, sid = picture(made), shot(made)["id"]
    lock(made, path)
    before, sent = state(made), len(net.sent)
    jobs.BY.set("autopilot")
    try:
        with pytest.raises(assets.Locked):
            yes(lambda: approvals.reject_image(made, sid, Rejection()))
        pipeline.generate_images(made, [sid])
    finally:
        jobs.BY.set("")
    assert "locked" in assistant.t_edit_scene(made, {"scene_id": shot(made)["scene"], "visual_en": "elsewhere"})
    upload = storage.project_dir(made) / "uploads" / "u.png"
    upload.parent.mkdir(exist_ok=True)
    upload.write_bytes(png((5, 5, 5)))
    storage.update(made, lambda d: d.__setitem__("attachments", [{"id": "u1", "name": "u.png", "mime": "image/png", "path": "uploads/u.png"}]))
    assert "locked" in assistant.t_use_upload(made, {"upload_id": "u1", "purpose": "shot_image", "target": sid})
    with pytest.raises(assets.Locked):                                             # a proposal you confirm in the chat
        assistant_api._run_proposal(made, {"action": "reject_image", "args": {"shot_id": sid}})
    upload.unlink()
    assert state(made) == before and len(net.sent) == sent


def test_a_locked_clip_survives(studio, net, monkeypatch):
    slug, path, (one, two) = clip_video(net, monkeypatch)
    lock(slug, path)
    sh = storage.all_shots(storage.load(slug))[0]
    storage.update(slug, lambda d: storage.find_shot(d, sh["id"]).update(clip_status="pending"))
    sent, before = len(net.sent), state(slug)
    for act in (lambda: pipeline.reject_clip_now(slug, sh["id"]), lambda: pipeline.regenerate_clip(slug, sh["id"]),
                lambda: pipeline.reject_image_now(slug, sh["id"]), lambda: takes.use(slug, path, sha(one), sha(two))):
        with pytest.raises(assets.Locked):
            act()
        assert state(slug) == before, "something was changed before the lock refused"      # not even the picture
    pipeline.generate_clips(slug, [sh["id"]], then_assemble=False)
    assert read(slug, path) == two and len(net.sent) == sent and state(slug) == before       # not even attempted
    assert any("locked - left as" in e["event"] for e in storage.load(slug)["log"])


def test_a_lock_taken_while_a_picture_is_being_drawn_wins(studio, made, net, monkeypatch):
    path = picture(made)
    content = read(made, path)
    real = gemini._draw_image

    def lock_meanwhile(*a, **k):
        takes.lock(made, path)
        return real(*a, **k)
    monkeypatch.setattr(gemini, "_draw_image", lock_meanwhile)
    count = len(assets.load(made))
    with pytest.raises(assets.Locked):
        gemini.image("new", storage.project_dir(made) / path, fresh=True)
    assert read(made, path) == content
    new = assets.load(made)[count]                                    # what was paid for is kept and on record
    assert new["file"].startswith("takes/") and new["state"] == "replaced"


# ------------------------------------------------------------------ approved work needs your yes

def test_replacing_approved_work_needs_confirmation(studio, web, made, net):
    sid, path = shot(made)["id"], picture(made)
    before, sent = state(made), len(net.sent)
    url = f"/api/projects/{made}/shots/{sid}/image/reject"
    for method, u, body in (("post", url, {}), ("post", f"/api/projects/{made}/voice/scene/{scene(made)['id']}", None),
                            ("post", f"/api/projects/{made}/voice/all", None),
                            ("delete", f"/api/projects/{made}/scenes/{shot(made)['scene']}", None),
                            ("put", f"/api/projects/{made}/scenes/{shot(made)['scene']}", {"visual_en": "elsewhere"})):
        r = web.request(method.upper(), u, json=body)
        assert r.status_code == 409 and r.json().get("confirm") == "replace_approved", (u, r.status_code, r.text)
    assert state(made) == before and len(net.sent) == sent
    jobs.BY.set("autopilot")                                              # Autopilot cannot say yes for you
    try:
        with pytest.raises(takes.NeedsConfirm):
            yes(lambda: approvals.reject_image(made, sid, Rejection()))
    finally:
        jobs.BY.set("")
    assert "haven't done it" in assistant.t_edit_scene(made, {"scene_id": shot(made)["scene"], "visual_en": "elsewhere"})
    assert state(made) == before
    assert web.post(url + "?replace_approved=true", json={"prompt": "at night"}).status_code == 200
    studio.wait(made)
    assert read(made, path) != before[0].get(path) and before[0][path] in media_hashes(made)


def test_work_you_have_not_approved_is_replaced_without_asking(studio, web, made):
    redraw(studio, made)                                                  # the new take is not approved
    assert takes.approval(made, picture(made)) is None
    r = web.post(f"/api/projects/{made}/shots/{shot(made)['id']}/image/reject", json={"prompt": "third"})
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ concurrency, restart, older videos

def test_two_rollbacks_at_once_do_not_corrupt_anything(studio, made):
    path = picture(made)
    one = sha(read(made, path))
    redraw(studio, made)
    two = sha(read(made, path))
    redraw(studio, made, "third")
    three = sha(read(made, path))
    results = []

    def go(target):
        try:
            results.append(yes(lambda: takes.use(made, path, target, three))["sha256"])
        except takes.Refused:
            results.append(None)
    threads = [threading.Thread(target=go, args=(t,)) for t in (one, two)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results, key=str).count(None) == 1 and sha(read(made, path)) in results
    assert {one, two, three} <= media_hashes(made)


def test_locks_approvals_and_history_survive_a_restart(studio, made):
    from app import main
    path = picture(made)
    redraw(studio, made)
    takes.decide(made, path, sha(read(made, path)), "approved")
    lock(made, path)
    before = takes.takes(made, path)
    main.recover_interrupted_jobs()
    assert takes.takes(made, path) == before and assets.locks(made) == {path}
    with (storage.project_dir(made) / assets.FILE).open("a") as f:
        f.write('{"event": "unlocked", "id": "slot:')                      # a line cut off by a crash
    assert assets.locks(made) == {path} and before["takes"] == takes.takes(made, path)["takes"]


def test_an_older_video_opens_unchanged_and_can_use_takes(studio, web):
    slug = old_video()
    before = contents(slug)
    listed = web.get(f"/api/projects/{slug}/takes").json()["slots"]
    path = next(s["path"] for s in listed if s["type"] == "picture")
    got = web.get(f"/api/projects/{slug}/takes/slot", params={"path": path}).json()
    assert contents(slug) == before and [t["recorded"] for t in got["takes"]] == [False]
    assert web.get(f"/api/projects/{slug}").status_code == 200 and contents(slug) == before
    assert web.post(f"/api/projects/{slug}/takes/lock", json={"path": path}).status_code == 200
    assert assets.locks(slug) == {path}
    web.post(f"/api/projects/{slug}/takes/unlock", json={"path": path})
    first = read(slug, path)
    jobs.delete_rejected(slug, path, "picture")                      # taken out of use; it has no record at all
    takes.use(slug, path, sha(first), None)
    assert read(slug, path) == first and shot(slug, 0)["image_status"] == "done"


def test_approval_given_before_takes_existed_is_honoured(studio):
    slug = old_video()
    path = picture(slug)
    assert takes.approval(slug, path) is None
    jobs.approve(slug, "images")
    assert takes.approval(slug, path) == "approved"
    with pytest.raises(takes.NeedsConfirm):
        takes.require(slug, [path], "Redraw")


# ------------------------------------------------------------------ the page

@pytest.mark.parametrize("answer", [True, False])
def test_the_page_asks_before_replacing_approved_work(answer):
    core = (ROOT / "static" / "js" / "core.js").read_text(encoding="utf-8")
    start = core.index("async function api(")
    fn = core[start:core.index("\n}\n", start) + 3]
    script = f"""
const calls = [], asked = [];
global.confirm = (q) => (asked.push(q), {json.dumps(answer)});
global.fetch = async (path) => (calls.push(path), path.includes("replace_approved") ? {{ ok: true, status: 200, json: async () => ({{ ok: 1 }}) }}
  : {{ ok: false, status: 409, json: async () => ({{ detail: "Replace it?", confirm: "replace_approved" }}) }});
{fn}
api("POST", "/api/x").then((r) => console.log(JSON.stringify([calls, asked, "done"])), (e) => console.log(JSON.stringify([calls, asked, e.message])));
"""
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    want = [["/api/x", "/api/x?replace_approved=true"], ["Replace it?"], "done"] if answer else [["/api/x"], ["Replace it?"], "Nothing was replaced."]
    assert out == want


def test_overview_reads_records_and_hashes_files_once(studio, made, monkeypatch):
    counts = {"records": 0, "events": 0, "sha": []}
    real_records, real_events, real_sha = assets.records, assets.slot_events, assets._sha
    monkeypatch.setattr(assets, "records", lambda slug: (counts.__setitem__("records", counts["records"] + 1), real_records(slug))[1])
    monkeypatch.setattr(assets, "slot_events", lambda slug, path=None: (counts.__setitem__("events", counts["events"] + 1), real_events(slug, path))[1])
    monkeypatch.setattr(assets, "_sha", lambda p: (counts["sha"].append(str(p)), real_sha(p))[1])
    got = takes.overview(made)
    assert len(got) >= 3
    assert counts["records"] == 1 and counts["events"] == 1
    assert len(counts["sha"]) == len(set(counts["sha"]))


@pytest.mark.parametrize("cur_status", ["approved", None])
def test_takes_page_asks_once_when_replacing_approved_take(cur_status):
    core = (ROOT / "static" / "js" / "core.js").read_text(encoding="utf-8")
    api_fn = core[core.index("async function api("):core.index("\n}\n", core.index("async function api(")) + 3]
    takes_js = (ROOT / "static" / "js" / "takes.js").read_text(encoding="utf-8")
    bind_fn = takes_js[takes_js.index("function bindTakeButtons("):]
    script = f"""
const calls = [], asked = [];
let btn = {{ onclick: null }};
global.confirm = (q) => (asked.push(q), true);
global.data = {{ slug: "p1" }};
global.TAB = "takes";
global.TAKES = {{ slug: "p1", path: "images/a.png", detail: {{
  slot: {{ path: "images/a.png", type: "picture", shot: "1-1" }},
  current: "{'a' * 64}",
  takes: [{{ sha256: "{'a' * 64}", current: true, status: {json.dumps(cur_status)} }}, {{ sha256: "{'b' * 64}", current: false, status: null }}],
}} }};
global.$ = (sel) => sel === ".tk-use" ? btn : null;
global.$$ = () => [{{ dataset: {{ sha: "{'b' * 64}" }} }}];
global.act = async (fn) => await fn();
global.loadTakes = () => {{}};
global.fetch = async (path) => (calls.push(path), {{ ok: true, status: 200, json: async () => ({{ ok: 1 }}) }});
{api_fn}
{bind_fn}
bindTakeButtons();
btn.onclick().then(() => console.log(JSON.stringify([calls, asked])));
"""
    calls, asked = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert len(asked) == 1
    want_url = "/api/projects/p1/takes/use?replace_approved=true" if cur_status == "approved" else "/api/projects/p1/takes/use"
    assert calls == [want_url]
