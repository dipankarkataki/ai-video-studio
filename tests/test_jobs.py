"""Background steps: a project removed while a step runs ends quietly, real failures are still recorded, and the
live queue counts as busy (so a project can't be deleted under a step about to start)."""
import logging
import shutil
import threading

from app.api import deps
from app.pipeline import jobs
from app.studio import storage


def _project(slug="gone"):
    storage.create_project(slug, {"title_en": "t"})
    return slug


def _run(slug, fn):
    done = threading.Event()

    def step():
        try:
            fn()
        finally:
            done.set()
    jobs.submit(slug, "assemble", step)
    assert done.wait(10)
    while jobs.busy(slug):   # the wrapper's own bookkeeping finishes right after the step
        pass


def test_project_removed_mid_step_is_not_an_error(studio, caplog):
    slug = _project()

    def step():
        shutil.rmtree(storage.project_dir(slug))
        jobs._progress(slug, 1, 2, "Assembling scene 1/2")   # the step's next save finds no project
    with caplog.at_level(logging.INFO):
        _run(slug, step)
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert any("project removed" in r.getMessage() for r in caplog.records)


def test_real_failure_is_still_recorded(studio, caplog):
    slug = _project("fails")

    def step():
        raise FileNotFoundError("missing picture")   # the project still exists: a genuine failure
    with caplog.at_level(logging.INFO):
        _run(slug, step)
    assert storage.load(slug)["job"]["state"] == "error"
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_live_queue_counts_as_busy(studio):
    slug = _project("live")
    release = threading.Event()
    jobs.QUEUE.submit(slug, release.wait)     # occupies the project's queue without a saved record
    try:
        assert deps._busy(storage.load(slug))
    finally:
        release.set()


def test_any_error_after_removal_is_not_a_failure(studio, caplog):
    slug = _project("gone2")

    def step():
        shutil.rmtree(storage.project_dir(slug))
        raise RuntimeError("ffmpeg failed: Error opening input")   # what a render reports when its files vanish
    with caplog.at_level(logging.INFO):
        _run(slug, step)
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
