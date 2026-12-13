"""PE2.4: two writers never write one file, and a kill at any step leaves records, takes and project.json consistent.

Kills are real: a child process runs the studio's own code over a fake provider and exits (os._exit) at the chosen point,
so no `finally` runs. Nothing leaves the computer."""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi import HTTPException

from app import main, pipeline
from app.ai import gemini, picture_memory
from app.api import approvals
from app.api.schemas import Rejection
from app.core import config
from app.media import disclaimer
from app.pipeline import jobs, voice
from app.studio import assets, storage, takes
from test_assets import draw, net, project, web  # noqa: F401
from test_pe23 import clip_video, made, picture, read, redraw, rerecord, scene, shot, yes  # noqa: F401
from test_pe23 import voice as voice_file
from test_takes import contents, media_hashes, png, sha
# ruff: noqa: F811 - the imported names are pytest fixtures

ROOT = Path(__file__).resolve().parent.parent


def in_thread(fn):
    """Run fn in another thread; returns what it raised (or None)."""
    got = []

    def go():
        try:
            fn()
        except BaseException as e:  # noqa: BLE001 - Busy and Locked are BaseExceptions
            got.append(e)
    t = threading.Thread(target=go)
    t.start()
    t.join(60)
    assert not t.is_alive(), "it waited instead of refusing"
    return got[0] if got else None


class Held:
    """A generation stopped in the middle of the provider call, until release()."""

    def __init__(self, monkeypatch, name, start):
        self.inside, self._go, self.errors = threading.Event(), threading.Event(), []
        real, first = getattr(gemini, name), threading.Lock()

        def slow(*a, **k):
            if first.acquire(blocking=False):
                self.inside.set()
                assert self._go.wait(60)
            return real(*a, **k)
        monkeypatch.setattr(gemini, name, slow)

        def run():
            try:
                start()
            except BaseException as e:  # noqa: BLE001
                self.errors.append(e)
        self.thread = threading.Thread(target=run)
        self.thread.start()
        assert self.inside.wait(60), self.errors

    def release(self):
        self._go.set()
        self.thread.join(60)
        assert not self.thread.is_alive() and not self.errors, self.errors


# ------------------------------------------------------------------ two writers, one file

def test_while_a_file_is_being_made_nothing_else_writes_it(studio, net, monkeypatch, tmp_path):
    slug = project()
    draw(slug, "market.png", "a market")                          # remembered: asking again is free
    out = draw(slug)
    first = out.read_bytes()
    held = Held(monkeypatch, "_draw_image", lambda: draw(slug, prompt="slow one", fresh=True))
    sent, records = len(net.sent), len(assets.records(slug))
    (tmp_path / "other.png").write_bytes(png((1, 2, 3)))
    for act in (lambda: draw(slug, prompt="second writer", fresh=True), lambda: assets.put(tmp_path / "other.png", out),
                lambda: assets.discard(out), lambda: jobs.delete_rejected(slug, "images/a.png", "picture"),
                lambda: draw(slug, prompt="a market")):                # even a free reuse of an earlier picture
        assert isinstance(in_thread(act), assets.Busy)
    assert out.read_bytes() == first and len(net.sent) == sent and len(assets.records(slug)) == records
    assert in_thread(lambda: draw(slug, "another.png", "not the same file", fresh=True)) is None       # others are free
    held.release()
    assert out.read_bytes() != first
    assert in_thread(lambda: draw(slug, prompt="now it is free", fresh=True)) is None


def test_a_claim_is_all_or_nothing_and_always_released(studio):
    slug = project()
    with assets.writing(slug, ["images/b.png"]):
        def both():
            with assets.writing(slug, ["images/a.png", "images/b.png"]):
                pass
        assert isinstance(in_thread(both), assets.Busy)

        def only_a():
            with assets.writing(slug, ["images/a.png"]):
                raise KeyError("fails while holding it")
        assert isinstance(in_thread(only_a), KeyError)
        assert isinstance(in_thread(only_a), KeyError)          # released, so it got in again
    assert not assets._claims


def together(n, fn):
    """n threads released at the same moment; the outcome of each."""
    gate, out = threading.Barrier(n), []

    def go(i):
        gate.wait()
        try:
            out.append(fn(i) or "done")
        except BaseException as e:  # noqa: BLE001
            out.append(e)
    threads = [threading.Thread(target=go, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    return out


def test_two_redraws_of_one_shot_pay_once(studio, made, net, monkeypatch):
    sid = shot(made)["id"]
    held = Held(monkeypatch, "_draw_image", lambda: pipeline.regenerate_image(made, sid, "", None))
    sent = len(net.sent)
    assert isinstance(in_thread(lambda: pipeline.regenerate_image(made, sid, "", None)), assets.Busy)
    assert isinstance(in_thread(lambda: pipeline.reject_image_now(made, sid)), assets.Busy)
    assert isinstance(in_thread(lambda: takes.use(made, picture(made), sha(read(made, picture(made))), None)), (assets.Busy, takes.Refused))
    assert len(net.sent) == sent
    held.release()
    assert len(net.sent) == sent + 1


def test_two_clicks_on_redraw_start_one_redraw(studio, made, net):
    sid, before = shot(made)["id"], len(net.sent)
    out = together(4, lambda i: yes(lambda: approvals.reject_image(made, sid, Rejection(prompt=f"at night {i}"))) and None)
    studio.wait(made)
    assert out.count("done") == 1 and len(net.sent) == before + 1, out


def test_a_busy_file_is_told_to_the_page(studio, web, made, net, monkeypatch):
    held = Held(monkeypatch, "_draw_image", lambda: pipeline.regenerate_image(made, shot(made)["id"], "", None))
    r = web.post(f"/api/projects/{made}/shots/{shot(made)['id']}/image/reject?replace_approved=true", json={})
    assert r.status_code == 409 and r.json().get("busy") and "another step" in r.json()["detail"]
    held.release()


def test_two_recordings_of_one_scene_pay_once(studio, made, net, monkeypatch):
    sid = scene(made)["id"]
    held = Held(monkeypatch, "_speak", lambda: pipeline.record_voice(made, [sid], fresh=True))
    sent = len(net.sent)
    assert isinstance(in_thread(lambda: pipeline.record_voice(made, [sid], fresh=True)), assets.Busy)
    assert isinstance(in_thread(lambda: takes.use(made, voice_file(made), sha(read(made, voice_file(made))), None)),
                      (assets.Busy, takes.Refused))
    assert len(net.sent) == sent
    held.release()


def test_a_scene_being_mixed_is_still_being_written(studio, made, net, monkeypatch, tmp_path):
    """After the lines are recorded nothing is being sent, but the scene's file is still this job's to write."""
    sid, path = scene(made)["id"], voice_file(made)
    mixing, go, errors, real = threading.Event(), threading.Event(), [], takes.note_mix

    def slow(*a):
        if not mixing.is_set():
            mixing.set()
            assert go.wait(60)
        return real(*a)
    monkeypatch.setattr(takes, "note_mix", slow)

    def record():
        try:
            pipeline.record_voice(made, [sid])
        except BaseException as e:  # noqa: BLE001
            errors.append(e)
    t = threading.Thread(target=record)
    t.start()
    assert mixing.wait(60), errors
    before = read(made, path)
    (tmp_path / "other.wav").write_bytes(b"something else")
    for act in (lambda: pipeline.record_voice(made, [sid]), lambda: assets.put(tmp_path / "other.wav", storage.project_dir(made) / path),
                lambda: pipeline.delete_scene(made, sid)):
        assert isinstance(in_thread(act), assets.Busy)
    assert read(made, path) == before
    go.set()
    t.join(60)
    assert not errors, errors


def test_a_second_redraw_that_checked_too_early_does_not_pay_again(studio, made, monkeypatch):
    """The other click finishes between this one's first look at the shot and its claim."""
    sid, submitted, real, outcomes, started = shot(made)["id"], [], takes.require, [], []
    monkeypatch.setattr(pipeline, "submit", lambda slug, name, fn: submitted.append(name))      # queued, not started yet
    click = lambda: yes(lambda: approvals.reject_image(made, sid, Rejection()))                 # noqa: E731

    def meanwhile(*a):
        real(*a)
        if not started:
            started.append(True)                  # the other click runs this hook too
            outcomes.append(in_thread(click))
    monkeypatch.setattr(takes, "require", meanwhile)
    with pytest.raises(HTTPException) as refused:
        click()
    assert refused.value.status_code == 409 and outcomes == [None] and len(submitted) == 1


def test_a_shared_cache_entry_is_always_whole(studio, tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    a.write_bytes(os.urandom(2_000_000))
    b.write_bytes(os.urandom(2_000_000))
    key, stop, bad = "ab" + "c" * 62, threading.Event(), []
    picture_memory.remember(key, a)

    def reading():
        while not stop.is_set():
            got = picture_memory._png(key).read_bytes()
            if got not in (a.read_bytes(), b.read_bytes()):
                bad.append(len(got))
    t = threading.Thread(target=reading)
    t.start()
    out = together(8, lambda i: [picture_memory.remember(key, a if i % 2 else b) for _ in range(10)] and None)
    stop.set()
    t.join()
    assert out == ["done"] * 8 and not bad and not list(picture_memory.DIR.rglob("*.tmp*"))
    held = {sha(p.read_bytes()) for p in picture_memory.DIR.rglob("*.png")}
    assert held == {sha(a.read_bytes()), sha(b.read_bytes())}


def test_the_shared_disclaimer_narration_appears_whole_or_not_at_all(studio, monkeypatch):
    def half(text, voice_name, out):
        out.write_bytes(b"half")
        assert not list(disclaimer.CACHE.glob("[0-9a-f]*.wav")), "another video could already be reading it"
        raise RuntimeError("cut off")
    monkeypatch.setattr(gemini, "tts", half)
    for old in disclaimer.CACHE.glob("*.wav"):
        old.unlink()
    assert disclaimer.narration("x", "Kore") is None and not list(disclaimer.CACHE.iterdir())


# ------------------------------------------------------------------ kills

WORKER = r'''
import os, sys, json
from pathlib import Path
import conftest                                     # moves every workspace folder to a temporary one
from test_assets import Net
from app.ai import gemini, picture_memory, inspect, llm
from app.core import config, costs
from app.media import sfx
from app.pipeline import clips, images, jobs, voice
from app.studio import assets, dialogue, storage, takes
base, slug, point, job = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
storage.PROJECTS_DIR = config.PROJECTS_DIR = base
costs.DIR = base / "_costs"
picture_memory.DIR = base / "_child_memory"
voice.SHARED_LINES = base / "_child_voice"
config.ECONOMY_BATCHES = False
config.STILLS_MODE = gemini.STILLS_MODE = clips.STILLS_MODE = job not in ("clip",)
if job == "clip":
    gemini.VEO_MODEL = "gemini-omni-test"
net = Net((base / "answer.mp4").read_bytes() if (base / "answer.mp4").exists() else b"")
net.n = 100
gemini.GEMINI_API_KEY = "test-key"
import httpx2 as httpx
gemini._http_client = lambda: httpx.Client(transport=httpx.MockTransport(net))
inspect.check = lambda *a, **k: {"ok": True, "problems": [], "fix": "", "focus": []}
dialogue.cast = conftest.fake_cast
sfx.resolve_many = lambda descs, log=print: {d: None for d in descs}
voice._spoken_tags = lambda slug, items: []
llm.design_sound = lambda *a, **k: {}

def die(*a, **k):
    os._exit(9)

def before(obj, name, when=lambda *a, **k: True):
    real = getattr(obj, name)
    def f(*a, **k):
        if when(*a, **k):
            die()
        return real(*a, **k)
    setattr(obj, name, f)

def after(obj, name, when=lambda *a, **k: True):
    real = getattr(obj, name)
    def f(*a, **k):
        r = real(*a, **k)
        if when(*a, **k):
            die()
        return r
    setattr(obj, name, f)

def half(prompt, out, *a):
    out.write_bytes(b"\x89PNG half a picture")
    die()

def arm():
    final = lambda src, dst, *a, **k: "takes" in Path(src).parts
    if point == "sent":            gemini._http_client = lambda: httpx.Client(transport=httpx.MockTransport(die))
    elif point == "half":          gemini._draw_image = half
    elif point == "arrived":       before(assets, "_add")
    elif point == "taken":         before(assets, "_event", lambda s, a, what, **k: what == "made")
    elif point == "recorded":      before(assets, "put", final)
    elif point == "published":     after(assets, "put", final)
    elif point == "unsaved":       before(images, "_update_shot", lambda s, i, **k: k.get("image_status") == "done")
    elif point == "unsaved-clip":  before(clips, "_update_shot", lambda s, i, **k: k.get("clip_status") == "done")
    elif point == "mixed":         before(assets, "put", lambda src, dst, *a, **k: Path(dst).parent.name == "audio")
    elif point == "voice-placed":  before(storage, "update", lambda s, fn: fn.__name__ == "fn" and "_record_scene" in fn.__qualname__)
    elif point == "using":         before(assets, "put", lambda src, dst, *a, **k: "takes" in Path(src).parts)
    elif point == "used-file":     before(takes, "_point")
    elif point == "approving":     before(images, "_update_shot", lambda s, i, **k: k.get("image_status") == "done")
    else:                          raise SystemExit("unknown point " + point)

costs.project.set(slug)
args = json.loads(sys.argv[5])
takes.CONFIRMED.set(True)
arm()
if job == "picture":
    images.generate_images(slug, [args["shot"]])
elif job == "clip":
    clips.generate_clips(slug, [args["shot"]], then_assemble=False)
elif job == "voice":
    voice.record_voice(slug, [args["scene"]], fresh=True)
elif job == "use":
    takes.use(slug, args["path"], args["sha"], args["current"])
elif job == "approve":
    images.approve_test_image(slug)
raise SystemExit("the kill point was never reached")
'''


def killed(tmp_path, slug, point, job, **args):
    r = subprocess.run([sys.executable, "-B", "-c", WORKER, str(tmp_path), slug, point, job, json.dumps(args)], cwd=ROOT,
                       env={**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "tests"), os.environ.get("PYTHONPATH", "")])},
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 9, f"not killed at {point}: {r.returncode}\n{r.stdout[-1500:]}\n{r.stderr[-3000:]}"


def restart():
    main.recover_interrupted_jobs()


def consistent(slug):
    """What must hold after any restart."""
    root = storage.project_dir(slug)
    d = storage.load(slug)                                              # project.json reads
    assets.records(slug), assets.slot_events(slug)
    for a in assets.load(slug):
        if a.get("made") and a.get("take"):
            assert sha((root / a["take"]).read_bytes()) == a["take_sha"], a
    for f in (root / "takes").rglob("*") if (root / "takes").is_dir() else []:
        m = re.fullmatch(r".+-([0-9a-f]{16})\.\w+", f.name)
        if f.is_file() and m and not f.parent.name.startswith("incoming-"):
            assert sha(f.read_bytes()).startswith(m.group(1)), f         # every take is exactly what its name says
    assert not [f for f in root.rglob(".*") if assets.PARTIAL.fullmatch(f.name)]
    for s in storage.all_shots(d):
        for kind in ("image", "clip"):
            if s.get(f"{kind}_status") == "done":
                assert (root / s[kind].split("?")[0]).is_file(), (s["id"], kind)
    for sc in d["script"]["scenes"]:
        if sc.get("audio"):
            assert (root / sc["audio"]).is_file()
    snapshot = contents(slug)
    restart()                                                            # doing it again changes nothing
    after = contents(slug)
    assert {p: h for p, h in after.items() if p not in ("project.json", "PROGRESS.md")} == \
           {p: h for p, h in snapshot.items() if p not in ("project.json", "PROGRESS.md")}


def pending_picture(slug):
    """One shot with no picture, about to be drawn again."""
    sid = shot(slug)["id"]
    jobs.delete_rejected(slug, shot(slug)["image"], "picture")

    def fn(d):
        storage.find_shot(d, sid).update(image=None, image_status="pending")
    storage.update(slug, fn)
    return sid


@pytest.mark.parametrize("point", ["sent", "half", "arrived", "taken", "recorded", "published", "unsaved"])
def test_killed_while_drawing_a_picture(studio, made, net, tmp_path, point):
    sid, path = pending_picture(made), picture(made)
    kept = media_hashes(made)
    killed(tmp_path, made, point, "picture", shot=sid)
    restart()
    consistent(made)
    assert kept <= media_hashes(made)                                   # nothing earlier was lost
    newest = assets.load(made)[-1]
    sent = len(net.sent)
    shutil.rmtree(picture_memory.DIR, ignore_errors=True)               # nothing comes free from memory
    jobs.submit(made, "images", lambda: pipeline.generate_images(made, pipeline.pending_images(made)))
    studio.wait(made)
    assert shot(made)["image_status"] == "done" and (storage.project_dir(made) / path).is_file()
    if point in ("sent", "half"):
        assert len(net.sent) == sent + 1                                # nothing had arrived: it has to be asked for again
        if point == "sent":
            assert newest["billing"]["status"] == "uncertain"           # and the first request is still counted
    else:
        assert len(net.sent) == sent, "a picture that had arrived was paid for again"
        assert newest["file"] and sha(read(made, path)) == newest["take_sha"], "the recovered picture was not used"
    consistent(made)


def test_a_partial_file_is_kept_but_never_used(studio, made, net, tmp_path):
    sid = pending_picture(made)
    killed(tmp_path, made, "half", "picture", shot=sid)
    restart()
    root = storage.project_dir(made)
    partial = list(root.rglob("incoming-*/*"))
    assert [p.read_bytes() for p in partial] == [b"\x89PNG half a picture"] and not (root / picture(made)).exists()
    assert assets.load(made)[-1]["state"] == "failed"
    assert all(t["file"] != partial[0].relative_to(root).as_posix() for t in takes.takes(made, picture(made))["takes"])


def test_a_recovered_picture_never_replaces_what_stands_there(studio, made, net, tmp_path):
    sid, path = pending_picture(made), picture(made)
    killed(tmp_path, made, "arrived", "picture", shot=sid)
    (storage.project_dir(made) / path).write_bytes(png((9, 9, 9)))       # something else is in the slot by now
    restart()
    assert read(made, path) == png((9, 9, 9))
    new = assets.load(made)[-1]
    assert new["file"].startswith("takes/") and new["sha256"] in {t["sha256"] for t in takes.takes(made, path)["takes"]}
    consistent(made)


@pytest.mark.parametrize("point", ["arrived", "recorded", "unsaved-clip"])
def test_killed_while_making_a_clip(studio, net, monkeypatch, tmp_path, point):
    monkeypatch.setattr(config, "STILLS_MODE", False)
    slug, path, (one, two) = clip_video(net, monkeypatch)
    (tmp_path / "answer.mp4").write_bytes(net.clip + b"three")
    sh = storage.all_shots(storage.load(slug))[0]

    def fn(d):
        storage.find_shot(d, sh["id"]).update(clip=None, clip_status="pending", motion_prompt_en="push")
    jobs.delete_rejected(slug, f"{path}", "clip")
    storage.update(slug, fn)
    killed(tmp_path, slug, point, "clip", shot=sh["id"])
    sent = len(net.sent)
    restart()
    now = storage.all_shots(storage.load(slug))[0]
    assert now["clip_status"] == "done" and read(slug, path).endswith(b"three") and len(net.sent) == sent
    assert {sha(one), sha(two)} <= media_hashes(slug)
    consistent(slug)


@pytest.mark.parametrize("point", ["sent", "arrived", "taken", "recorded", "mixed", "voice-placed"])
def test_killed_while_recording_a_voice(studio, made, net, tmp_path, point):
    path, before = voice_file(made), scene(made)
    old, kept = read(made, path), media_hashes(made)
    killed(tmp_path, made, point, "voice", scene=before["id"])
    restart()
    consistent(made)
    assert kept <= media_hashes(made), "an earlier recording is gone"
    after = scene(made)
    if point != "voice-placed":
        assert read(made, path) == old and after["audio_duration"] == before["audio_duration"]      # untouched
    else:                                                               # the new recording is in place: the record follows
        assert read(made, path) != old
        take = next(t for t in takes.takes(made, path)["takes"] if t["current"])
        assert after["audio_duration"] == take["settings"]["seconds"] and after["spoken_text"] == take["prompt"]
        assert storage.load(made)["final"]["stale"]
    sent = len(net.sent)
    shutil.rmtree(voice.SHARED_LINES, ignore_errors=True)
    jobs.submit(made, "voice", lambda: pipeline.record_voice(made, [before["id"]]))       # resume records what is missing
    studio.wait(made)
    assert len(net.sent) == sent                                          # every line is there: nothing is asked for again
    consistent(made)


@pytest.mark.parametrize("point", ["using", "used-file"])
def test_killed_while_going_back_to_an_earlier_take(studio, made, net, tmp_path, point):
    path = voice_file(made)
    first, before = read(made, path), scene(made)
    rerecord(studio, made)
    second = read(made, path)
    killed(tmp_path, made, point, "use", path=path, sha=sha(first), current=sha(second))
    restart()
    consistent(made)
    events = [e["event"] for e in assets.slot_events(made, path)]
    if point == "using":                                                 # the file never changed
        assert read(made, path) == second and events[-1] == "abandoned"
    else:                                                                # it did: the rest is finished
        assert read(made, path) == first and events[-1] == "used"
        assert scene(made)["audio_duration"] == before["audio_duration"] and scene(made)["timeline"] == before["timeline"]
    assert {sha(first), sha(second)} <= media_hashes(made)


def test_killed_while_going_back_to_an_earlier_picture(studio, made, net, tmp_path):
    path = picture(made)
    first = read(made, path)
    redraw(studio, made)
    second = read(made, path)
    killed(tmp_path, made, "used-file", "use", path=path, sha=sha(first), current=sha(second))
    restart()
    consistent(made)
    assert read(made, path) == first and shot(made)["image_status"] == "done" and storage.load(made)["final"]["stale"]
    assert sha(second) in media_hashes(made) and takes.approval(made, path) == "approved"


def test_killed_while_approving_the_test_picture_it_can_be_approved_again(studio, net, tmp_path, web):
    from test_assets import old_project
    slug = old_project()
    sh = storage.all_shots(storage.load(slug))[0]
    test = storage.project_dir(slug) / "images" / "image-test-01.png"
    test.write_bytes(png((4, 4, 4)))
    storage.update(slug, lambda d: d.update(stage="test_image", test={"image": {"shot_id": sh["id"], "n": 1,
                                                                                "file": "images/image-test-01.png", "status": "ready"}}))
    killed(tmp_path, slug, "approving", "approve")
    restart()
    consistent(slug)
    assert test.exists()
    pipeline.approve_test_image(slug)
    assert read(slug, takes.shot_slots(sh)[0]) == png((4, 4, 4)) and not test.exists()
    assert sha(png((4, 4, 4))) in media_hashes(slug)
    consistent(slug)


def test_only_a_file_that_arrived_whole_counts_as_whole(studio, tmp_path):
    from conftest import ff
    full = tmp_path / "full.mp4"
    ff("-f", "lavfi", "-i", "testsrc=s=320x180:d=4", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(full))
    (tmp_path / "full.png").write_bytes(png((1, 2, 3)))
    import wave
    with wave.open(str(tmp_path / "full.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\1\0" * 24000)
    for name in ("full.mp4", "full.png", "full.wav"):
        data = (tmp_path / name).read_bytes()
        cut = tmp_path / ("cut" + Path(name).suffix)
        cut.write_bytes(data[:len(data) * 6 // 10])
        assert assets._whole(tmp_path / name), name
        assert not assets._whole(cut), name          # the video still states its full length: only decoding tells


def test_recovery_leaves_an_older_project_alone(studio):
    from test_assets import old_project
    slug = old_project()
    stray = storage.project_dir(slug) / "images" / (".0123456789abcdef0123456789abcdef.tmp")
    stray.write_bytes(b"not ours: a project from before records is not looked into")
    before = contents(slug)
    assert takes.recover(slug) == [] and contents(slug) == before
