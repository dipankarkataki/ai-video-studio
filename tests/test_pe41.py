"""PE4.1: queued steps are saved and survive a kill. Each waiting step runs once; a stopped one stays stopped.

The kill is real: a child process queues the steps and exits with os._exit, so nothing is cleaned up."""
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app import main, pipeline
from app.core import costs
from app.pipeline import jobs, saved
from app.studio import prefs, revive, storage

ROOT = Path(__file__).resolve().parents[1]

CHILD = """
import os, sys, time
from pathlib import Path
home, names = Path(sys.argv[1]), sys.argv[2].split(",")
os.environ["DATABASE_URL"] = ""
from app.core import config, costs
from app.studio import prefs, storage, tracking
storage.PROJECTS_DIR = config.PROJECTS_DIR = home
costs.DIR, prefs.FILE = home / "_costs", home / "_settings.json"
tracking.SPOOL = home / "_tracking" / "spool.jsonl"     # the runs this child starts must never reach the real spool
from app import pipeline

def mark(slug, tag):
    with open(home / "ran.txt", "a") as f:
        f.write(tag + "\\n")

def forever(slug, tag):
    mark(slug, tag)
    time.sleep(600)
pipeline.mark, pipeline.forever = mark, forever
storage.create_project("v", {"topic": "x", "stage": "review", "settings": {}})
pipeline.submit("v", names[0], pipeline.Call("forever", "v", "first"))
for i, name in enumerate(names[1:], 1):
    pipeline.submit("v", name, pipeline.Call("mark", "v", f"waiting-{i}"))
if os.environ.get("ALSO_UNSAVED"):
    pipeline.submit("v", "upload", lambda: mark("v", "upload"))
for _ in range(200):
    if (home / "ran.txt").exists() and (storage.load("v").get("job") or {}).get("state") == "running":
        break
    time.sleep(0.05)
os._exit(9)
"""


@pytest.fixture
def home(studio, tmp_path, monkeypatch):
    def mark(slug, tag):
        with open(tmp_path / "ran.txt", "a") as f:
            f.write(tag + "\n")
    monkeypatch.setattr(pipeline, "mark", mark, raising=False)
    monkeypatch.setattr(pipeline, "forever", mark, raising=False)
    return tmp_path


def killed(home, names="one,two,three,four", **env):
    r = subprocess.run([sys.executable, "-B", "-c", CHILD, str(home), names], cwd=ROOT, capture_output=True, text=True, timeout=120,
                       env={**os.environ, "PYTHONPATH": str(ROOT), **env})
    assert r.returncode == 9, r.stderr[-2000:]


def ran(home):
    return (home / "ran.txt").read_text().split()


def restart(studio):
    main.recover_interrupted_jobs()
    revive.videos()
    studio.wait("v")


def test_what_is_saved_for_each_step(home):
    killed(home)
    rows = saved.entries("v")
    assert [(e["name"], e["state"], e["attempts"]) for e in rows] == [
        ("one", "running", 1), ("two", "queued", 0), ("three", "queued", 0), ("four", "queued", 0)]
    assert rows[1]["op"] == "app.pipeline:mark" and rows[1]["args"] == ["v", "waiting-1"] and rows[1]["priority"] == 0
    assert [e["after"] for e in rows] == [None, rows[0]["id"], rows[1]["id"], rows[2]["id"]]


def test_after_a_kill_each_waiting_step_runs_once_in_order(studio, home):
    killed(home)
    assert ran(home) == ["first"]
    restart(studio)
    assert ran(home) == ["first", "waiting-1", "waiting-2", "waiting-3"] and saved.entries("v") == []
    restart(studio)                                   # a second restart repeats nothing
    assert ran(home) == ["first", "waiting-1", "waiting-2", "waiting-3"]


def test_the_step_that_was_cut_off_resumes_from_its_checkpoint_first(studio, home, monkeypatch):
    order = []
    monkeypatch.setattr(pipeline, "resume", lambda slug: order.append("resume"))
    real = jobs.requeue
    monkeypatch.setattr(jobs, "requeue", lambda *a: order.append("requeue") or real(*a))
    killed(home, "images,two")
    restart(studio)
    assert order == ["resume", "requeue"] and ran(home) == ["first", "waiting-1"]


def test_an_upload_is_never_repeated_by_itself(studio, home):
    killed(home, "one,two", ALSO_UNSAVED="1")
    restart(studio)
    assert ran(home) == ["first", "waiting-1"]
    assert any("is not repeated by itself" in x["event"] for x in storage.load("v")["log"])


def test_waiting_steps_respect_your_auto_resume_setting(studio, home, monkeypatch):
    killed(home, "one,two")
    main.recover_interrupted_jobs()
    monkeypatch.setattr(prefs, "value", lambda k, real=prefs.value: False if k == "AUTO_RESUME" else real(k))
    revive.run("a restart")
    time.sleep(0.3)
    assert ran(home) == ["first"] and [e["name"] for e in saved.entries("v")] == ["two"]     # kept, not run


def test_what_runs_by_itself_cannot_buy_paid_video(studio, home, monkeypatch):
    seen = []
    killed(home, "one,two")
    monkeypatch.setattr(pipeline, "mark", lambda slug, tag: seen.append(costs.automatic.get()), raising=False)
    restart(studio)
    assert seen == [True]


def test_stopped_stays_stopped(studio, home, monkeypatch):
    go, running = threading.Event(), threading.Event()
    storage.create_project("v", {"topic": "x", "stage": "review", "settings": {}})
    monkeypatch.setattr(pipeline, "hold", lambda slug: (running.set(), go.wait(20)), raising=False)
    pipeline.submit("v", "one", pipeline.Call("hold", "v"))
    pipeline.submit("v", "two", pipeline.Call("mark", "v", "never"))
    assert running.wait(20)
    jobs.stop("v")
    assert saved.entries("v") == []
    go.set()
    for _ in range(200):
        if not jobs.busy("v"):
            break
        time.sleep(0.05)
    main.recover_interrupted_jobs()
    assert revive.videos() == [] and not jobs.busy("v")
    assert not (home / "ran.txt").exists() and storage.load("v")["job"]["state"] == "stopped"


def test_a_step_that_ends_leaves_nothing_saved(studio, home, monkeypatch):
    storage.create_project("v", {"topic": "x", "stage": "review", "settings": {}})

    def boom(slug):
        raise RuntimeError("no")
    monkeypatch.setattr(pipeline, "boom", boom, raising=False)
    pipeline.submit("v", "one", pipeline.Call("mark", "v", "a"))
    pipeline.submit("v", "two", pipeline.Call("boom", "v"))
    for _ in range(200):
        if not jobs.busy("v"):
            break
        time.sleep(0.05)
    assert saved.entries("v") == [] and ran(home) == ["a"]


@pytest.mark.parametrize("op", ["os:system", "app.core.config:load", "app.pipeline:_private", "app.studio.uploader:upload",
                                "app.pipeline:x.y"])
def test_only_the_studios_own_steps_can_be_saved(op):
    with pytest.raises(ValueError):
        saved.Call(op, "x")
    assert saved.rebuild({"op": op, "args": ["x"], "kwargs": {}}) is None


def test_every_queued_step_in_the_app_can_be_saved():
    """A step queued as a bare lambda is lost in a restart. Only these may be."""
    allowed = {("app/api/grow.py", "upload")}                    # publishing is never repeated by itself
    found = set()
    for f in (ROOT / "app").rglob("*.py"):
        for name in re.findall(r"pipeline\.submit\([^\n]*?, \"?([\w ]+)\"?, lambda", f.read_text(encoding="utf-8")):
            found.add((f.relative_to(ROOT).as_posix(), name))
    assert found == allowed, found
    steps = json.dumps([m for f in (ROOT / "app").rglob("*.py")
                        for m in re.findall(r"pipeline\.Call\(\"([\w.:]+)\"", f.read_text(encoding="utf-8"))])
    for op in json.loads(steps):
        call = saved.Call(op)
        module, _, name = call.op.partition(":")
        assert callable(getattr(__import__(module, fromlist=[name]), name)), op


def test_waiting_steps_with_nothing_cut_off_also_run_as_the_studios_own(studio, home, monkeypatch):
    seen = []
    monkeypatch.setattr(pipeline, "mark", lambda slug, tag: seen.append(costs.automatic.get()), raising=False)
    storage.create_project("v", {"topic": "x", "stage": "review", "settings": {}, "job": {"state": "done"}})
    saved.add("v", "two", saved.Call("mark", "v", "a"), 0)          # saved, never started
    revive.videos()
    studio.wait("v")
    assert seen == [True] and saved.entries("v") == []
