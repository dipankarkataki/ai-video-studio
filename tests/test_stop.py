"""Stop: halts the running step before the next paid AI call, drops queued steps, keeps finished work."""
import threading
import time

import pytest

from app.ai import gemini
from app.api import projects
from app.api.schemas import NewProject
from app.bhim import orchestrator
from app.core import cancel
from app.pipeline import jobs
from app.studio import storage


def _state(slug):
    return (storage.load(slug).get("job") or {}).get("state")


def _until(cond, timeout=10):
    t = time.time()
    while time.time() - t < timeout:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_stop_running_and_queued_jobs(studio):
    slug = projects.create(NewProject(topic="A haunted well", genre="horror", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    paid, started, ran_second = [], threading.Event(), []

    def long_step():
        started.set()
        for i in range(200):          # e.g. drawing 200 images, each a paid call
            gemini._retry(lambda: paid.append(i))
            time.sleep(0.02)

    jobs.submit(slug, "images", long_step)
    jobs.submit(slug, "assemble", lambda: ran_second.append(1))
    assert started.wait(5)
    r = projects.stop(slug)
    assert r["stopped"] and r["projects"][slug]["queued"] == ["assemble"]
    assert _until(lambda: _state(slug) == "stopped")
    n = len(paid)
    time.sleep(0.3)
    assert len(paid) == n < 200          # no paid call after Stop
    assert not ran_second                 # the queued step never started
    d = storage.load(slug)
    assert d["queue"] == [] and "STOPPED" in d["log"][-1]["event"]

    # a new step after Stop runs normally
    jobs.submit(slug, "again", lambda: gemini._retry(lambda: paid.append("x")))
    assert _until(lambda: _state(slug) == "done") and paid[-1] == "x"


def test_retry_outside_a_job_is_unaffected():
    assert gemini._retry(lambda: 7) == 7
    cancel.token.set(("x", cancel.epoch("x")))
    cancel.stop("x")
    with pytest.raises(cancel.Stopped):
        gemini._retry(lambda: 1)
    assert gemini._retry(lambda: 2, stoppable=False) == 2   # collecting a clip already being rendered
    cancel.token.set(None)


def test_bhim_quick_stop_words():
    for t in ("stop", "Stop it", "please stop now", "रोको", "रोक दो", "band karo", "cancel the video", "stop all"):
        assert orchestrator._STOP_WORDS.match(t), t
    for t in ("stop motion video about owls", "how do I stop a video?", "make a story called stop"):
        assert not orchestrator._STOP_WORDS.match(t), t
