"""PE4.2: pause, continue, cancel one step, no step queued twice, and no paid work repeated across a kill."""
import contextvars
import threading
import time

import pytest

from app import pipeline
from app.pipeline import jobs, saved
from app.studio import revive, storage
from conftest import IMAGE_CALLS
from test_pe31 import web  # noqa: F401 - a pytest fixture
from test_pe41 import home, killed, ran, restart  # noqa: F401 - helpers and fixtures
# ruff: noqa: F811


@pytest.fixture
def held(studio, home, monkeypatch):
    """A video whose first step is running until `go` is set."""
    go, running = threading.Event(), threading.Event()
    storage.create_project("v", {"topic": "x", "stage": "review", "settings": {}})
    monkeypatch.setattr(pipeline, "hold", lambda slug: (running.set(), go.wait(30)), raising=False)
    assert pipeline.submit("v", "one", pipeline.Call("hold", "v"))
    assert running.wait(20)
    yield go
    go.set()


def settle():
    for _ in range(300):
        if not jobs.busy("v"):
            return
        time.sleep(0.05)
    raise TimeoutError


def mark(tag):
    return pipeline.submit("v", "two", pipeline.Call("mark", "v", tag))


def test_the_very_same_step_is_not_queued_twice(held, home):
    assert mark("a") is True and mark("a") is False and mark("b") is True
    assert pipeline.submit("v", "one", pipeline.Call("hold", "v")) is False          # it is running now
    assert [e["name"] for e in saved.entries("v")] == ["one", "two", "two"] and storage.load("v")["queue"] == ["two", "two"]
    held.set()
    settle()
    assert ran(home) == ["a", "b"]
    assert mark("a") is True                                    # done: asking again is a new request
    settle()
    assert ran(home) == ["a", "b", "a"]


def test_a_follow_up_may_queue_the_step_that_just_finished(studio, home, monkeypatch):
    storage.create_project("v", {"topic": "x", "stage": "review", "settings": {}})
    again = []
    monkeypatch.setattr(jobs, "AFTER_STEP", [lambda slug: not again and again.append(mark("a"))])
    mark("a")
    settle()
    assert again == [True] and ran(home) == ["a", "a"]


def test_pause_holds_what_waits_and_continue_runs_it(web, held, home):
    mark("a")
    mark("b")
    r = web.post("/api/projects/v/queue/pause").json()
    assert r["paused"] and [s["state"] for s in r["steps"]] == ["running", "queued", "queued"]
    held.set()
    settle()
    assert not (home / "ran.txt").exists() and storage.load("v")["queue"] == []
    assert [s["state"] for s in web.get("/api/projects/v/queue").json()["steps"]] == ["held", "held"]
    mark("c")                                                   # asked while paused: held too
    settle()
    r = web.post("/api/projects/v/queue/continue").json()
    assert not r["paused"] and len(r["queued"]) == 3
    settle()
    assert ran(home) == ["a", "b", "c"] and saved.entries("v") == []


def test_a_paused_queue_stays_paused_after_a_restart(held, home):
    mark("a")
    pipeline.pause_queue("v")
    held.set()
    settle()
    revive.videos()
    time.sleep(0.3)
    assert not (home / "ran.txt").exists() and [e["state"] for e in saved.entries("v")] == ["held"]
    assert not any("Queued again" in x["event"] for x in storage.load("v")["log"])      # not even put back to be held


def test_one_waiting_step_can_be_removed_but_not_the_running_one(web, held, home):
    mark("a")
    mark("b")
    steps = web.get("/api/projects/v/queue").json()["steps"]
    assert web.delete(f"/api/projects/v/queue/{steps[0]['id']}").status_code == 409
    r = web.delete(f"/api/projects/v/queue/{steps[1]['id']}")
    assert r.status_code == 200 and len(r.json()["steps"]) == 2
    assert web.delete(f"/api/projects/v/queue/{steps[1]['id']}").status_code == 409
    assert storage.load("v")["queue"] == ["two"]
    held.set()
    settle()
    assert ran(home) == ["b"]


def test_stop_also_ends_a_pause(held, home):
    mark("a")
    pipeline.pause_queue("v")
    jobs.stop("v")
    held.set()
    settle()
    assert not storage.load("v").get("queue_paused") and saved.entries("v") == []


def test_a_left_over_step_from_before_a_restart_is_replaced_not_doubled(studio, home):
    storage.create_project("v", {"topic": "x", "stage": "review", "settings": {}})
    saved.add("v", "two", saved.Call("mark", "v", "a"), 0)
    assert mark("a") is True
    settle()
    assert ran(home) == ["a"] and saved.entries("v") == []


def test_no_picture_is_paid_for_twice_when_the_same_step_waited_through_a_kill(studio):
    from app.api import approvals, projects
    from app.api.schemas import NewProject
    slug = projects.create(NewProject(topic="a story", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    for step in (approvals.approve_script, approvals.approve_voice, approvals.approve_test_image):
        step(slug)
        studio.wait(slug)
    shots = storage.all_shots(storage.load(slug))
    ids = [s["id"] for s in shots]
    drawn = len(IMAGE_CALLS)
    assert pipeline.submit(slug, "images", pipeline.Call("generate_images", slug, ids))
    assert pipeline.submit(slug, "images", pipeline.Call("generate_images", slug, ids)) is False
    studio.wait(slug)
    after = len(IMAGE_CALLS)
    saved.add(slug, "images", saved.Call("generate_images", slug, ids), 0)        # as left by a kill before it started
    revive.videos()
    studio.wait(slug)
    assert len(IMAGE_CALLS) == after and after - drawn <= len(ids)
    assert any("nothing left to do" in x["event"] for x in storage.load(slug)["log"])
    storage.update(slug, lambda d: (storage.find_shot(d, ids[0]).update(image_status="pending", image=None), None)[1])
    saved.add(slug, "images", saved.Call("generate_images", slug, ids), 0)        # one picture is still missing
    revive.videos()
    studio.wait(slug)
    assert len(IMAGE_CALLS) == after + 1


def test_a_cut_step_and_the_same_step_waiting_behind_it_run_once(studio, home, monkeypatch):
    calls = []
    monkeypatch.setattr(pipeline, "resume", lambda slug: calls.append("resumed"))
    killed(home, "images,two")
    restart(studio)
    assert calls == ["resumed"] and ran(home) == ["first", "waiting-1"]


def test_queueing_the_waiting_steps_again_never_takes_the_step_just_resumed(studio, home, monkeypatch):
    """Under load the resumed step had not started yet when the waiting ones were queued again: it was swept up with
    them and dropped, so the interrupted work silently never ran."""
    held_back = []
    monkeypatch.setattr(jobs.QUEUE, "submit", lambda key, fn: held_back.append(fn))      # nothing starts until we say
    monkeypatch.setattr(pipeline, "resume", lambda slug: pipeline.submit(slug, "assemble", lambda: (home / "resumed").touch()))
    storage.create_project("v", {"topic": "x", "stage": "review", "settings": {},
                                 "job": {"state": "error", "interrupted": True, "name": "assemble", "updated_at": time.time()}})
    saved.add("v", "two", saved.Call("mark", "v", "waiting"), 0)
    assert revive.videos() == ["v"]
    for step in held_back:
        contextvars.copy_context().run(step)      # as the pool does: a step's Stop token never leaks out of it
    assert (home / "resumed").exists() and ran(home) == ["waiting"] and saved.entries("v") == []
    assert storage.load("v")["queue"] == []
