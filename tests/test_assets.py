"""PE2.1: every new picture, clip and voice take has a lasting record.

The real gemini.image, gemini.tts and gemini.video run over a fake network, so records, ledger references and costs are
the real ones. Nothing leaves the computer."""
import base64
import io
import json
import subprocess
import sys
import threading
from pathlib import Path

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.ai import gemini
from app.api import approvals, projects
from app.api.schemas import NewProject
from app.core import config, costs
from app.pipeline import jobs, voice
from app.studio import assets, backup, storage, trash
from conftest import fake_script, ff
from test_economy import Killed, drawn, google, record, resume, to_test_image, waiting  # noqa: F401
# ruff: noqa: F811 - the imported names are pytest fixtures

ROOT = Path(__file__).resolve().parent.parent
REAL_IMAGE, REAL_TTS = gemini.image, gemini.tts          # taken before any fixture replaces them


class Net:
    """Answers picture, voice, clip and text requests. `fail` = an exception or status for the next request."""

    def __init__(self, clip: bytes):
        self.sent, self.fail, self.clip, self.n = [], None, clip, 0
        self._lock = threading.Lock()

    def __call__(self, request):
        with self._lock:
            self.sent.append(str(request.url))
            self.n += 1
            n, fail, self.fail = self.n, self.fail, None
        if isinstance(fail, type):
            raise fail("boom", request=request)
        if fail:
            return httpx.Response(fail, json={"error": {"code": fail, "message": "no"}})
        url = str(request.url)
        if "interactions" in url:
            return httpx.Response(200, json={"id": f"int_{n}", "status": "completed", "steps": [{"type": "model_output", "content": [
                {"type": "video", "mime_type": "video/mp4", "data": base64.b64encode(self.clip).decode()}]}]})
        if "tts" in url:
            part = {"inlineData": {"mimeType": "audio/L16;codec=pcm;rate=24000", "data": base64.b64encode(bytes([n % 250]) * 48000).decode()}}
        elif b"IMAGE" in request.content:
            png = io.BytesIO()
            Image.new("RGB", (1920, 1080), (n * 37 % 255, n * 91 % 255, 90)).save(png, "PNG")
            part = {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(png.getvalue()).decode()}}
        else:
            part = {"text": "{}"}
        return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP"}],
                                         "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 1000}})


@pytest.fixture
def net(studio, monkeypatch, tmp_path):
    ff("-f", "lavfi", "-i", "color=c=blue:s=64x36:d=1", "-pix_fmt", "yuv420p", str(tmp_path / "answer.mp4"))
    n = Net((tmp_path / "answer.mp4").read_bytes())
    monkeypatch.setattr(gemini, "image", REAL_IMAGE)
    monkeypatch.setattr(gemini, "tts", REAL_TTS)
    monkeypatch.setattr(gemini, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gemini, "_client", None)
    monkeypatch.setattr(gemini, "_video_client", None)
    monkeypatch.setattr(gemini, "_http_client", lambda: httpx.Client(transport=httpx.MockTransport(n)))
    monkeypatch.setattr(gemini.random, "uniform", lambda a, b: 0)
    monkeypatch.setattr(config, "ECONOMY_BATCHES", False)
    return n


@pytest.fixture
def web(studio):
    from app import main
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as c:
        yield c


def project(topic="assets"):
    return storage.create_project(storage.unique_slug(topic), {"topic": topic})["slug"]


def draw(slug, name="a.png", prompt="an old well", **kw):
    out = storage.project_dir(slug) / "images" / name
    costs.project.set(slug)
    gemini.image(prompt, out, **kw)
    return out


def only(slug, **want):
    got = [a for a in assets.load(slug) if all(a.get(k) == v for k, v in want.items())]
    assert len(got) == 1, (want, got)
    return got[0]


def approve_to_the_end(studio, web):
    slug = projects.create(NewProject(topic="a whole video", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    approvals.approve_script(slug)
    studio.wait(slug)
    approvals.approve_voice(slug)
    studio.wait(slug)
    approvals.approve_test_image(slug)
    studio.wait(slug)
    approvals.approve_images(slug)
    studio.wait(slug)
    approvals.approve_final(slug)
    studio.wait(slug)
    return slug


# ------------------------------------------------------------------ a whole video

def test_every_generated_file_of_a_whole_video_has_a_record(studio, web, net, monkeypatch):
    monkeypatch.setattr(gemini, "read_text_in_image", lambda p: fake_script()["title_hi"])      # the AI title is kept
    slug = approve_to_the_end(studio, web)
    got = assets.load(slug)
    assert len({a["id"] for a in got}) == len(got) and all(a["id"].startswith("a_") for a in got)
    root = storage.project_dir(slug)
    available = {a["path"] for a in got if a["state"] == "available"}
    made = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and assets.TAKES not in p.parts and (
        (p.parent.name == "lines" and p.suffix == ".wav") or (p.parent.name == "images" and p.suffix == ".png")
        or p.name in ("thumbnail.jpg", "thumbnail-title.jpg"))}
    assert made and made <= available, made - available
    assert all(a["file"].startswith("takes/") and (root / a["file"]).is_file() for a in got)        # PE2.2: its own file
    for a in got:
        assert a["project"] == slug and a["provider"] == "google" and a["model"] and a["prompt"] and a["at"]
        assert a["operation"]["kind"] == "live" and a["operation"]["id"].startswith("live:")
        assert a["billing"]["status"] == "confirmed" and a["billing"]["usd"] > 0, a
    pictures = [a for a in got if a["type"] == "picture" and a["shot"] and a["state"] == "available"]
    voices = [a for a in got if a["type"] == "voice"]
    assert voices and all(a["scene"] and a["settings"]["voice"] and a["purpose"].startswith("voice line") for a in voices)
    assert pictures and all(a["settings"]["aspect"] == "9:16" and a["decision"]["status"] == "approved" for a in pictures)
    assert all(a["decision"]["status"] == "approved" for a in voices)
    test = next(a for a in pictures if a["purpose"] == "test picture")          # followed to its final name
    assert test["path"].startswith("images/scene-001") and [h["event"] for h in test["history"]][1:3] == ["made", "moved"]
    others = [a for a in pictures if a["id"] != test["id"]]
    assert all(any(i["as"] == "style" for i in a["settings"]["inputs"]) for a in others)
    money = sum(costs.billing({r})[r]["usd"] for a in got for r in assets._ledger_refs(a))
    assert money <= costs.summary(project_slug=slug)["usd"] + 1e-6
    for a in got:                                                                # the charge is noted before the send
        assert [h["event"] for h in a["history"]][:1] == ["charge"], a["history"]


# ------------------------------------------------------------------ identity and history

def test_ids_and_metadata_survive_reloads_and_shot_ids_do_not_define_them(studio, net):
    slug = project()
    with assets.about(shot="1a", scene=1):
        draw(slug)
    first = only(slug, state="available")
    assert assets.load(slug) == assets.load(slug) and first["shot"] == "1a"
    with assets.about(shot="1a", scene=1):                      # replanned: same shot id, another picture
        draw(slug, prompt="a different well")
    now = assets.load(slug)
    assert [a["shot"] for a in now] == ["1a", "1a"] and now[0]["id"] == first["id"] != now[1]["id"]
    assert [a["state"] for a in now] == ["replaced", "available"] and now[0]["prompt"] == "an old well"
    assert now[0]["sha256"] == first["sha256"]


def test_a_rejected_picture_keeps_its_record(studio, net):
    slug = project()
    out = draw(slug)
    jobs.delete_rejected(slug, "images/a.png", "picture")
    a = only(slug, type="picture")
    assert not out.exists() and a["state"] == "removed" and a["decision"]["status"] == "rejected"
    assert a["billing"]["status"] == "confirmed"


def test_a_rerecorded_line_leaves_the_earlier_take_on_record(studio, net):
    slug = project()
    for fresh in (False, True):
        voice._tts(slug, "पुराना कुआँ", "Kore", storage.project_dir(slug) / "work" / "a.wav", fresh)
    takes = assets.load(slug)
    assert [a["state"] for a in takes] == ["replaced", "available"] and takes[0]["path"] == takes[1]["path"]
    assert takes[0]["path"].startswith("audio/lines/") and takes[0]["sha256"] != takes[1]["sha256"]
    voice._tts(slug, "पुराना कुआँ", "Kore", storage.project_dir(slug) / "work" / "b.wav", False)      # from the line cache
    assert len(assets.load(slug)) == 2 and len(net.sent) == 2


def test_a_reused_result_is_recorded_once_and_costs_nothing(studio, net):
    slug = project()
    draw(slug)
    other = project("second")
    for _ in range(3):
        draw(other)                                            # the same request: picture memory, no network
    a = only(other, type="picture")
    assert len(net.sent) == 1 and a["operation"]["kind"] == "reuse" and a["billing"] == {"status": "none", "usd": 0.0}


def test_files_outside_a_project_are_not_recorded(studio, net, tmp_path):
    costs.project.set("other")
    gemini.tts("नमस्ते", "Kore", tmp_path / "sample.wav")
    assert (tmp_path / "sample.wav").exists() and not list(tmp_path.rglob(assets.FILE))


# ------------------------------------------------------------------ clips

def clip_project(net, monkeypatch):
    monkeypatch.setattr(config, "STILLS_MODE", False)
    monkeypatch.setattr(gemini, "VEO_MODEL", "gemini-omni-test")
    slug = project("clip")
    start = draw(slug, "scene-001-part-001.png")
    return slug, start


def test_a_clip_record_and_its_kept_copy(studio, net, monkeypatch):
    slug, start = clip_project(net, monkeypatch)
    out = storage.project_dir(slug) / "video" / "c.mp4"
    with assets.about(scene=1):
        gemini.video("slow push in", start, 4, out, shot_id="1a")
    a = only(slug, type="clip")
    assert a["shot"] == "1a" and a["state"] == "available" and a["settings"]["seconds"] == 4 and a["prompt"] == "slow push in"
    assert a["settings"]["inputs"][0]["asset"] == only(slug, type="picture")["id"]          # where it came from
    assert a["billing"]["status"] == "confirmed" and a["billing"]["usd"] == pytest.approx(4 * config.VEO_PRICE_PER_SECOND)
    jobs.keep_clip(slug, out)
    assert only(slug, type="clip")["path"] == "video/c.mp4"            # still the one in use until it is made over
    out.write_bytes(b"another take over it")
    kept = only(slug, type="clip")
    assert kept["id"] == a["id"] and kept["path"].startswith("video/kept/") and kept["state"] == "available"
    assert kept["made_at_path"] == "video/c.mp4"


def test_a_lost_answer_is_recorded_as_uncertain_until_you_reconcile_it(studio, net, monkeypatch):
    slug, start = clip_project(net, monkeypatch)
    net.fail = httpx.ReadTimeout
    with pytest.raises(Exception):
        gemini.video("push", start, 4, storage.project_dir(slug) / "video" / "c.mp4", shot_id="1a")
    a = only(slug, type="clip")
    assert a["state"] == "failed" and a["billing"]["status"] == "uncertain" and a["billing"]["usd"] > 0
    costs.reconcile_charge(next(u["id"] for u in costs.uncertain()), 0)
    assert only(slug, type="clip")["billing"] == {"status": "not charged", "usd": 0.0}


def test_a_refused_picture_is_recorded_as_not_charged(studio, net):
    slug = project()
    net.fail = 400
    with pytest.raises(Exception):
        draw(slug)
    a = only(slug, type="picture")
    assert a["state"] == "failed" and a["billing"]["status"] == "not charged" and a["failed"]


# ------------------------------------------------------------------ batches

def test_batch_pictures_are_recorded_once_however_often_they_are_collected(studio, google, drawn, monkeypatch):
    from app.pipeline import economy
    slug, ids = waiting(studio, google, drawn)
    real, calls = economy._mark, []

    def die(*a):
        calls.append(1)
        if len(calls) == 2:
            raise Killed()
        real(*a)
    monkeypatch.setattr(economy, "_mark", die)
    resume(slug)
    monkeypatch.setattr(economy, "_mark", real)
    from app import main
    main.recover_interrupted_jobs()
    resume(slug)
    got = [a for a in assets.load(slug) if a["operation"]["kind"] == "batch"]
    assert sorted(a["shot"] for a in got) == sorted(ids) and len({a["operation"]["id"] for a in got}) == len(ids)
    for a in got:
        assert a["state"] == "available" and a["prompt"] and a["operation"]["batch"] == "batches/1"
        assert a["billing"]["status"] == "confirmed" and a["billing"]["share_of"] == len(ids) and a["billing"]["usd"] > 0
    total = sum(a["billing"]["usd"] for a in got)
    assert total == pytest.approx(len(ids) * costs.price("image", 100, 1000) * 0.5, abs=1e-5)


def test_pictures_of_a_failed_batch_stay_uncertain(studio, google, drawn):
    slug, ids = waiting(studio, google, drawn)
    google.state, google.partial = "JOB_STATE_FAILED", True
    resume(slug)
    got = [a for a in assets.load(slug) if a["operation"]["kind"] == "batch"]
    assert len(got) == len(ids) and {a["billing"]["status"] for a in got} == {"uncertain"}


# ------------------------------------------------------------------ old and damaged records

def old_project():
    slug = project("old")
    storage.update(slug, lambda d: d.update(stage="images", settings={"duration_min": 1, "genre": "educational"}, job={"state": "idle"},
                                            script={"title_hi": "x", "scenes": [{"id": 1, "narration_hi": "x", "shots": [
                                                {"id": "1a", "scene": 1, "part": 1, "image": "images/x.png", "image_status": "done",
                                                 "duration": 4}]}]}))
    Image.new("RGB", (16, 9)).save(storage.project_dir(slug) / "images" / "x.png")
    return slug


def snapshot(slug):
    return {p.relative_to(storage.project_dir(slug)).as_posix(): p.read_bytes() for p in storage.project_dir(slug).rglob("*") if p.is_file()}


def test_an_older_project_opens_exactly_as_before(studio, web):
    slug = old_project()
    before = snapshot(slug)
    for url in (f"/api/projects/{slug}", "/api/projects", f"/api/projects/{slug}/storage", f"/api/projects/{slug}/estimate"):
        assert web.get(url).status_code == 200, url
    assert assets.load(slug) == [] and assets.records(slug) == []
    assets.approved(slug, "images")
    assets.rejected(storage.project_dir(slug) / "images" / "x.png")
    assert snapshot(slug) == before and assets.FILE not in before


def test_new_records_in_an_old_project_leave_its_files_and_record_alone(studio, net):
    slug = old_project()
    before = snapshot(slug)
    draw(slug, "new.png")
    after = snapshot(slug)
    assert after["project.json"] == before["project.json"] and after["images/x.png"] == before["images/x.png"]
    assert [a["path"] for a in assets.load(slug)] == ["images/new.png"]          # nothing back-filled


def test_damaged_and_incomplete_lines_are_skipped_not_fatal(studio, net):
    slug = project()
    path = storage.project_dir(slug) / assets.FILE
    path.write_text('not json\n{"no": "id"}\n{"event": "made", "id": "a_unknown"}\n{"event": "approved"\n[1]\n{"event":"cre')
    draw(slug)
    assert only(slug, type="picture")["state"] == "available" and path.read_text().startswith("not json\n")


# ------------------------------------------------------------------ failures and restarts

def test_if_the_record_cannot_be_written_nothing_is_sent(studio, net):
    slug = project()
    (storage.project_dir(slug) / assets.FILE).mkdir()           # the file cannot be opened
    with pytest.raises(OSError):
        draw(slug)
    assert net.sent == [] and costs.summary(project_slug=slug)["usd"] == 0


def test_a_failure_after_the_picture_exists_keeps_the_picture_and_the_record(studio, net, monkeypatch):
    slug = project()
    real = assets._append

    def full(f, event):
        if event["event"] == "made":
            raise OSError("disk full")
        real(f, event)
    monkeypatch.setattr(assets, "_append", full)
    out = draw(slug)
    a = only(slug, type="picture")
    assert out.exists() and a["state"] == "unconfirmed" and a["path"] == "images/a.png" and a["prompt"] == "an old well"
    assert a["billing"]["status"] == "confirmed" and a["billing"]["usd"] > 0


def test_a_studio_killed_mid_generation_leaves_a_record(studio, net, monkeypatch):
    slug = project()

    def die(*a):
        raise Killed()
    monkeypatch.setattr(gemini, "_draw_image", die)
    with pytest.raises(Killed):
        draw(slug)
    assert only(slug, type="picture")["state"] == "failed"
    path = storage.project_dir(slug) / assets.FILE
    path.write_bytes(path.read_bytes().split(b"\n")[0] + b"\n")         # a kill can leave only the first line
    assert only(slug, type="picture")["state"] == "not made"


# ------------------------------------------------------------------ concurrency and duplicates

def test_many_threads_record_without_loss_or_mixing(studio, net):
    slug = project()
    out = [storage.project_dir(slug) / "images" / f"{i}.png" for i in range(24)]
    for p in out:
        Image.new("RGB", (8, 8), (int(p.stem), 0, 0)).save(p)
    ops = [(p, {"id": f"op-{i % 12}", "kind": "batch"}) for i, p in enumerate(out)]     # each operation twice

    def one(item):
        assets.recorded("picture", item[0], item[1], "p" * 4000, "m")
    threads = [threading.Thread(target=one, args=(x,)) for x in ops]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    got = assets.records(slug)
    assert len(got) == 12 and len({a["id"] for a in got}) == 12 and all(a["made"] for a in got)
    for line in (storage.project_dir(slug) / assets.FILE).read_text().splitlines():
        json.loads(line)


def test_two_processes_writing_at_once_make_no_duplicates(studio):
    slug = project()
    picture = storage.project_dir(slug) / "images" / "x.png"
    Image.new("RGB", (8, 8)).save(picture)
    go = storage.PROJECTS_DIR / "go"
    code = ("import sys, time\nfrom pathlib import Path\nfrom app.studio import assets, storage\n"
            "storage.PROJECTS_DIR = Path(sys.argv[1])\n"
            "while not (storage.PROJECTS_DIR / 'go').exists(): time.sleep(0.01)\n"
            "for i in range(60): assets.recorded('picture', Path(sys.argv[2]), {'id': f'op-{i}', 'kind': 'batch'}, 'y' * 5000, 'm')\n")
    procs = [subprocess.Popen([sys.executable, "-B", "-c", code, str(storage.PROJECTS_DIR), str(picture)], cwd=ROOT) for _ in range(4)]
    threading.Timer(1.5, go.write_text, ("",)).start()                 # all start together
    assert [p.wait(120) for p in procs] == [0, 0, 0, 0]
    got = assets.records(slug)                                         # the same 60 operations, asked for four times
    assert len(got) == 60 and len({a["operation"]["id"] for a in got}) == 60
    assert all(a["made"] and len(a["prompt"]) == 5000 for a in got)


# ------------------------------------------------------------------ the file beside the project

def test_the_record_file_travels_with_the_project_and_is_protected(studio, web, net, tmp_path):
    slug = project()
    draw(slug)
    before = assets.records(slug)
    listed = web.get("/api/library/files").json()
    assert assets.FILE not in json.dumps(listed)
    r = web.post("/api/library/files/delete", json={"files": [{"type": "project", "id": slug, "path": assets.FILE}]})
    assert (storage.project_dir(slug) / assets.FILE).exists(), r.json()
    made = backup.make()
    import zipfile
    with zipfile.ZipFile(Path(config.BACKUP_DIR) / made["name"]) as z:
        assert any(n.endswith(f"{slug}/{assets.FILE}") for n in z.namelist())
    tid = trash.move(slug)
    assert trash.restore(tid) == slug and assets.records(slug) == before


def test_retries_of_one_generation_make_one_record_with_every_charge(studio, net):
    slug = project()
    net.fail = 503                                   # Google's billing of it is unknown, so it is sent again
    draw(slug)
    a = only(slug, type="picture")
    assert len(net.sent) == 2 and a["state"] == "available" and len(assets._ledger_refs(a)) == 2
    assert a["billing"]["status"] == "uncertain"                # one of the two charges is still unknown


def test_a_rejected_clip_keeps_its_record_at_its_new_place(studio, net, monkeypatch):
    slug, start = clip_project(net, monkeypatch)
    gemini.video("push", start, 4, storage.project_dir(slug) / "video" / "c.mp4", shot_id="1a")
    kept = jobs.delete_rejected(slug, "video/c.mp4", "clip of shot 1a")
    a = only(slug, type="clip")
    assert a["path"] == kept and a["state"] == "available" and a["decision"]["status"] == "rejected"
