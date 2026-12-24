"""The December 2026 performance and safety pass: each change keeps what the studio did, only faster or safer."""
import contextvars
import importlib
import json
import re
import shutil
import subprocess
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app.ai import gemini
from app.core import cancel, config, costs, remote
from app.media import ffmpeg as media
from app.media import frame
from app.studio import storage

assemble = importlib.import_module("app.pipeline.assemble")      # (app.pipeline.assemble is also a function)


# ---------------------------------------------------------------- the page loads as two files

@pytest.fixture
def client(studio):
    import app.main as m
    return TestClient(m.app, base_url="http://127.0.0.1:8000")


def test_the_page_loads_one_stylesheet_and_one_script_in_the_listed_order(client):
    from app.core import ui_bundle
    page = client.get("/").text
    assert page.count("<script src=") == 1 and page.count('rel="stylesheet"') == 1
    assert "localStorage.getItem(\"theme\")" in page                        # the inline theme script stays first
    listed = ui_bundle._listed((ui_bundle.STATIC / "index.html").read_text(encoding="utf-8"))[1]
    js = client.get("/static/bundle.js", headers={"Accept-Encoding": "identity"}).text
    at = [js.index(f"/* ---- /static/{rel} ---- */") for rel in listed]
    assert at == sorted(at) and len(listed) > 40
    for rel in listed:
        assert (ui_bundle.STATIC / rel).read_text(encoding="utf-8") in js


def test_the_bundles_are_kept_for_good_only_under_their_own_version(client):
    from app.core import ui_bundle
    v = ui_bundle.current().version
    r = client.get(f"/static/bundle.js?v={v}", headers={"Accept-Encoding": "gzip"})
    assert r.headers["cache-control"] == ui_bundle.IMMUTABLE and r.headers["content-encoding"] == "gzip"
    assert r.text == ui_bundle.current().js.decode()                       # (the client unpacks it)
    assert client.get("/static/bundle.css?v=old").headers["cache-control"] == "no-cache"
    assert client.get("/static/js/core.js").headers["cache-control"] == "no-cache"       # the separate files: as before
    assert client.get("/").headers["cache-control"] == "no-cache"


def test_a_changed_file_makes_a_new_version(tmp_path, monkeypatch):
    from app.core import ui_bundle
    (tmp_path / "js").mkdir()
    (tmp_path / "index.html").write_text('<head>\n  <link rel="stylesheet" href="/static/a.css" />\n</head><body>\n'
                                         '  <script src="/static/js/a.js"></script>\n  <script src="/static/js/b.js"></script>\n'
                                         '</body>\n')
    (tmp_path / "a.css").write_text("b{}")
    (tmp_path / "js" / "a.js").write_text("const a = 1")
    (tmp_path / "js" / "b.js").write_text("const b = a + 1;")
    monkeypatch.setattr(ui_bundle, "STATIC", tmp_path)
    monkeypatch.setattr(ui_bundle, "_built", None)
    first = ui_bundle.current()
    assert first is ui_bundle.current()                                    # nothing changed: not rebuilt
    assert first.js.index(b"const a = 1\n;") < first.js.index(b"const b")  # a last line without ";" is ended
    (tmp_path / "js" / "b.js").write_text("const b = a + 2;")
    assert ui_bundle.current().version != first.version
    assert ui_bundle.current().index.decode().count("<script") == 1


@pytest.mark.skipif(not shutil.which("node"), reason="node checks the bundle's syntax")
def test_the_bundle_is_valid_javascript_with_no_name_declared_twice(tmp_path):
    from app.core import ui_bundle
    js = tmp_path / "bundle.js"
    js.write_bytes(ui_bundle.current().js)
    p = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr[-800:]       # one script now: a name declared twice would stop every page


# ---------------------------------------------------------------- FFmpeg: Stop, hang, reuse

LONG = ["-re", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "600", "-f", "null", "-"]     # 10 minutes, in real time


def _in_job(slug: str, fn):
    """Run fn as a job of `slug` would (with its stop token)."""
    ctx = contextvars.copy_context()
    ctx.run(cancel.token.set, (slug, cancel.epoch(slug)))
    return ctx.run(fn)


def test_stop_ends_a_running_ffmpeg_at_once():
    out = {}

    def go():
        t = time.time()
        try:
            _in_job("stop-me", lambda: media.run(LONG))
        except cancel.Stopped:
            out["stopped_after"] = time.time() - t
    th = threading.Thread(target=go)
    th.start()
    time.sleep(0.6)
    cancel.stop("stop-me")
    th.join(10)
    assert out.get("stopped_after", 99) < 3


def test_clean_up_after_a_stop_still_runs_ffmpeg(tmp_path):
    cancel.stop("already")
    ctx = contextvars.copy_context()
    ctx.run(cancel.token.set, ("already", cancel.epoch("already") - 1))      # stale from the start
    dst = tmp_path / "x.wav"
    ctx.run(media.run, ["-f", "lavfi", "-i", "anullsrc", "-t", "0.2", str(dst)])
    assert dst.exists()


def test_a_hung_ffmpeg_is_ended(monkeypatch):
    with pytest.raises(RuntimeError, match="did not finish"):
        media.run(LONG, timeout=0.5)


def test_an_unchanged_clip_is_not_rendered_again(tmp_path, monkeypatch):
    from PIL import Image
    img = tmp_path / "a.png"
    Image.new("RGB", (64, 36), "red").save(img)
    calls = []
    real = media.run
    monkeypatch.setattr(media, "run", lambda cmd, *a, **k: (calls.append(cmd), real(cmd, *a, **k)))
    media.still_to_clip(img, 0.4, tmp_path / "c.mp4")
    media.still_to_clip(img, 0.4, tmp_path / "c.mp4")
    assert len(calls) == 1
    media.still_to_clip(img, 0.4, tmp_path / "c.mp4", motion="out")         # another move: made again
    Image.new("RGB", (64, 36), "blue").save(img)                            # a new picture: made again
    media.still_to_clip(img, 0.4, tmp_path / "c.mp4", motion="out")
    assert len(calls) == 3


def test_a_half_made_clip_is_never_taken_for_a_finished_one(tmp_path, monkeypatch):
    from PIL import Image
    img = tmp_path / "a.png"
    Image.new("RGB", (64, 36), "red").save(img)
    media.still_to_clip(img, 0.4, tmp_path / "c.mp4")

    def dies(cmd, *a, **k):
        (tmp_path / "c.mp4").write_bytes(b"half")
        raise RuntimeError("killed")
    monkeypatch.setattr(media, "run", dies)
    with pytest.raises(RuntimeError):
        media.still_to_clip(img, 0.4, tmp_path / "c.mp4", motion="out")
    with pytest.raises(RuntimeError):                                       # the old key is gone: tried again
        media.still_to_clip(img, 0.4, tmp_path / "c.mp4")


def test_music_and_levelling_in_one_pass_sound_as_loud_as_two(tmp_path):
    video, music = tmp_path / "v.mp4", tmp_path / "m.wav"
    media.run(["-f", "lavfi", "-i", "color=black:s=64x36:r=25:d=6", "-f", "lavfi", "-i",
               "sine=frequency=300:duration=6", "-shortest", *media.V_ENC, *media.A_ENC, str(video)])
    media.run(["-f", "lavfi", "-i", "sine=frequency=700:duration=6", str(music)])
    media.mix_music(video, music, tmp_path / "mixed.mp4")
    media.master(tmp_path / "mixed.mp4", tmp_path / "two.mp4")
    media.mix_music(video, music, tmp_path / "one.mp4", mastered=True)

    def lufs(f):
        p = subprocess.run([config.FFMPEG, "-hide_banner", "-nostats", "-i", str(f), "-af", "ebur128", "-f", "null", "-"],
                           capture_output=True, text=True)
        return float(p.stderr.rsplit("I:", 1)[1].split("LUFS")[0])
    assert abs(lufs(tmp_path / "one.mp4") - lufs(tmp_path / "two.mp4")) < 0.5


# ---------------------------------------------------------------- renders side by side

def test_parallel_renders_keep_their_order_and_the_jobs_context():
    def job(n):
        def run():
            time.sleep(0.05 * (5 - n))                       # the later ones finish first
            return (n, frame.vertical(), cancel.token.get())
        return run
    with frame.use(frame.VERTICAL):
        cancel.token.set(("p", 0))
        out = assemble._in_parallel([job(n) for n in range(5)])
    assert out == [(n, True, ("p", 0)) for n in range(5)]


def test_the_first_failure_is_raised_and_nothing_new_starts():
    started = []

    def ok(n):
        return lambda: (started.append(n), time.sleep(0.2), n)[2]

    def bad():
        raise ValueError("render failed")
    with pytest.raises(ValueError, match="render failed"):
        assemble._in_parallel([bad, *[ok(n) for n in range(20)]])
    assert len(started) < 20


# ---------------------------------------------------------------- the listing, the ledger, the devices

def test_the_listing_reads_a_project_again_only_when_it_changed(studio, monkeypatch):
    for slug in ("one", "two"):
        storage.create_project(slug, {"topic": slug})
    storage.list_projects()
    loads = []
    real = storage.load
    monkeypatch.setattr(storage, "load", lambda s: (loads.append(s), real(s))[1])
    first = storage.list_projects()
    assert loads == []
    first[0]["queue"].append("changed by a caller")                       # a caller's copy: the next listing is clean
    storage.update("two", lambda d: d.__setitem__("stage", "script"))
    loads.clear()
    now = {p["slug"]: p for p in storage.list_projects()}
    assert loads == ["two"] and now["two"]["stage"] == "script" and now[first[0]["slug"]]["queue"] == []


def test_a_save_leaves_no_temporary_files(studio):
    storage.create_project("tidy", {"topic": "x"})
    storage.update("tidy", lambda d: d.__setitem__("stage", "script"))
    assert not [f for f in storage.project_dir("tidy").iterdir() if f.name.endswith(".tmp")]


def test_the_ledger_reads_only_what_was_added_and_hands_out_copies(tmp_path, monkeypatch):
    f = tmp_path / "2026-12.jsonl"
    f.write_text('{"usd": 1}\n\n{"usd": 2}\n')
    assert [e["usd"] for _, e in costs._lines(f)] == [1, 2]
    parsed = []
    real = costs._parse
    monkeypatch.setattr(costs, "_parse", lambda text, first: (parsed.append(text), real(text, first))[1])
    with f.open("a") as h:
        h.write('{"usd": 3}\n{"usd": 4')                                    # the last line is still being written
    assert [(n, e and e["usd"]) for n, e in costs._lines(f)] == [(1, 1), (3, 2), (4, 3), (5, None)]   # as before: unreadable yet
    assert parsed == ['{"usd": 3}', '{"usd": 4']
    next(costs._lines(f))[1]["usd"] = 99
    assert next(costs._lines(f))[1]["usd"] == 1
    f.write_text('{"usd": 7}\n')                                             # rewritten: read again in full
    assert [e["usd"] for _, e in costs._lines(f)] == [7]


def test_a_device_seen_while_being_revoked_stays_revoked(studio):
    remote._write("devices.json", [{"id": "d1", "key": "k", "last_seen": 0, "revoked": None}])
    assert remote.get_device("d1")["revoked"] is None
    real = remote.devices
    gate = threading.Event()

    def slow_devices(*a, **k):            # _touch reads, then waits: a revoke in the meantime must not be undone
        rows = real(*a, **k)
        if threading.current_thread().name == "toucher":
            gate.wait(0.5)
        return rows
    remote.devices = slow_devices
    try:
        t = threading.Thread(target=remote._touch, args=("d1",), name="toucher")
        t.start()
        time.sleep(0.1)
        threading.Thread(target=lambda: (remote.revoke("d1"), gate.set())).start()
        t.join(5)
        time.sleep(0.3)
    finally:
        remote.devices = real
    assert remote.get_device("d1")["revoked"]


def test_the_device_list_is_cached_but_never_shared(studio):
    remote._write("devices.json", [{"id": "d1", "key": "k", "revoked": None}])
    remote.devices()[0]["revoked"] = 1
    assert remote.get_device("d1")["revoked"] is None


# ---------------------------------------------------------------- database, Gemini client, retries, sandbox, probes

def test_a_database_that_starts_later_is_found_without_a_restart(monkeypatch):
    import psycopg

    from app import db
    monkeypatch.setenv("DATABASE_URL", "postgresql://nowhere/x")
    db.reset()
    up = {"now": False}

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def connect(*a, **k):
        if not up["now"]:
            raise psycopg.OperationalError("down")
        return Conn()
    monkeypatch.setattr(psycopg, "connect", connect)
    assert db.enabled() is False
    up["now"] = True
    assert db.enabled() is False                                            # not asked again at once
    monkeypatch.setattr(db, "_checked_at", time.monotonic() - db.RETRY_AFTER - 1)
    assert db.enabled() is True
    db.reset()


def test_many_threads_asking_for_the_client_get_one(monkeypatch):
    made = []

    class Slow:
        def __init__(self, *a, **k):
            time.sleep(0.05)
            made.append(self)
    monkeypatch.setattr(gemini, "_client", None)
    monkeypatch.setattr(gemini, "GEMINI_API_KEY", "test")
    monkeypatch.setattr(gemini.genai, "Client", Slow)
    monkeypatch.setattr(gemini.costs, "wrap_client", lambda c, **k: None)
    monkeypatch.setattr(gemini, "_counting_http", lambda: None)
    got = []
    ts = [threading.Thread(target=lambda: got.append(gemini.client())) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(made) == 1 and all(g is made[0] for g in got)


def test_retries_wait_as_long_as_asked_and_briefly_after_a_dropped_connection():
    from google.genai import errors
    asked = errors.APIError(429, {"error": {"code": 429, "message": "slow down", "status": "RESOURCE_EXHAUSTED", "details": [
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "31s"}]}})
    assert 31 <= gemini._backoff(asked, 0, 8.0) <= 31 * 1.1
    assert 6.4 <= gemini._backoff(errors.APIError(429, {"error": {"code": 429, "message": "x"}}), 0, 8.0) <= 9.6
    assert 12.8 <= gemini._backoff(errors.APIError(503, {"error": {"code": 503, "message": "x"}}), 1, 8.0) <= 19.2
    assert gemini._backoff(errors.APIError(502, {"error": {"code": 502, "message": "x"}}), 0, 8.0) <= 2.4
    assert gemini._backoff(ConnectionResetError("reset"), 1, 8.0) <= 4.8
    assert gemini._backoff(errors.APIError(429, {"error": {"code": 429, "message": "x", "details": [
        {"retryDelay": "900s"}]}}), 0, 8.0) <= gemini.MAX_SERVER_WAIT * 1.1


def test_a_reference_picture_is_converted_once_until_it_changes(tmp_path):
    from PIL import Image
    p = tmp_path / "ref.png"
    Image.new("RGB", (300, 200), "red").save(p)
    gemini._ref_jpeg.cache_clear()
    a = gemini.ref_jpeg(p)
    assert gemini.ref_jpeg(p) is a
    time.sleep(0.01)
    Image.new("RGB", (300, 200), "blue").save(p)
    assert gemini.ref_jpeg(p) != a


def test_sandboxed_code_runs_under_limits_it_cannot_raise(tmp_path):
    from app.bhim import sandbox
    if sandbox.sandbox_backend() in ("unavailable", "linux-rlimit-fallback"):
        pytest.skip("no OS sandbox on this computer")
    r = sandbox.run("from __future__ import annotations\nimport resource\nprint(resource.getrlimit(resource.RLIMIT_CPU))\n"
                    "resource.setrlimit(resource.RLIMIT_CPU, (10000, 10000))\n", tmp_path)
    assert r["stdout"].strip() == f"({sandbox.CPU_SECONDS}, {sandbox.CPU_SECONDS})"
    assert "not allowed to raise maximum limit" in r["stderr"]
    assert re.search(r'\.bhim(?:_run|-run-[\w-]+)\.py", line 4\b', r["stderr"])


def test_ffmpeg_is_asked_for_its_filters_once(monkeypatch):
    calls = []
    real = subprocess.run
    monkeypatch.setattr(config.subprocess, "run", lambda cmd, *a, **k: (calls.append(cmd), real(cmd, *a, **k))[1])
    config._filters.cache_clear()
    config._has_filter(config.FFMPEG, "subtitles")
    config._has_filter(config.FFMPEG, "zoompan")
    assert len(calls) == 1


# ---------------------------------------------------------------- request middleware (plain ASGI now)

def test_an_unexpected_error_still_becomes_a_short_message_with_an_id(client, monkeypatch):
    from app.api import projects
    monkeypatch.setattr(projects.storage, "list_projects", lambda: 1 / 0)
    r = client.get("/api/projects")
    assert r.status_code == 500 and "Something went wrong (error " in r.json()["detail"]


def test_route_timings_are_still_kept(client):
    from app.core import metrics
    client.get("/api/projects")
    assert any(k == "GET /api/projects" for k in metrics._routes)


def test_the_channel_cookie_and_the_replace_yes_still_reach_the_route(client, monkeypatch):
    import app.main as m
    seen = {}

    @m.app.get("/api/_test_context")
    def probe():
        seen.update(channel=m.growth._browser.get(), yes=m.takes.CONFIRMED.get())
        return {}
    try:
        client.get("/api/_test_context?replace_approved=true", cookies={m.growth.COOKIE: "abc"})
        assert seen["yes"] is True
        client.get("/api/_test_context")
        assert seen["yes"] is False
    finally:
        m.app.router.routes = [r for r in m.app.router.routes if getattr(r, "path", "") != "/api/_test_context"]


def test_json_records_stay_json(client):
    assert json.loads(client.get("/api/projects").text) == []
