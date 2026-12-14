"""PE4.3: the Monitor. Its numbers are the ledger's, its states are the videos', and reading it changes nothing."""
import threading

from app import pipeline
from app.core import costs
from app.studio import monitor, storage
from test_pe31 import web  # noqa: F401 - a pytest fixture
from test_takes import contents
# ruff: noqa: F811


def video(slug, **kw):
    storage.create_project(slug, {"topic": slug, "stage": "images", "settings": {}, "job": {"state": "done"}, **kw})


def shots(*status):
    return {"scenes": [{"id": 1, "audio": "audio/scene-001.wav", "shots": [
        {"id": f"1{chr(97 + i)}", "image_status": s, "clip_status": "pending", "error": "blocked" if s == "failed" else None}
        for i, s in enumerate(status)]}, {"id": 2, "shots": []}]}


def spend(slug, usd, outcome=None):
    costs.project.set(slug)
    if outcome:
        hold = costs.reserve("gemini-image-test", usd)
        if outcome != "reserved":
            costs.settle_hold(hold, outcome, usd if outcome == "charged" else None)
    else:
        costs.record("gemini-image-test", usd=usd)
    costs.project.set(None)


def card(slug):
    return next(v for v in monitor.overview()["videos"] if v["slug"] == slug)


def test_money_is_the_ledgers_and_includes_the_parts(studio, web):
    video("long", kind="series", series={"parts": [{"k": 1, "slug": "long-1"}, {"k": 2, "slug": None}]})
    video("long-1", part_of={"id": "long", "k": 1, "n": 2})
    video("short", approvals={"spend": {"max_usd": 5}})
    spend("long", 0.5)
    spend("long-1", 1.25)
    spend("short", 0.2)
    spend("short", 0.3, "uncertain")
    spend("short", 0.1, "charged")
    spend("short", 9.0, "released")                       # surely not charged
    got = web.get("/api/monitor").json()
    by = {v["slug"]: v for v in got["videos"]}
    assert set(by) == {"long", "short"}                   # a part is shown under its long video
    for slug in by:
        assert abs(by[slug]["money"]["spent"] - costs.video_counted(slug)) < 1e-6, slug
    assert by["long"]["money"]["spent"] == 1.75 and [p["slug"] for p in by["long"]["parts"]] == ["long-1"]
    assert by["short"]["money"] == {"spent": 0.6, "uncertain": 0.3, "uncertain_count": 1} and by["short"]["approved_usd"] == 5
    assert got["total"] == {"spent": 2.35, "uncertain": 0.3}


def test_states_counts_and_scene_detail(studio, web):
    video("a", script=shots("done", "failed", "running", "pending"), job={"state": "running", "message": "Drawing 2/4"})
    video("b", script=shots("done"))
    video("c", job={"state": "error", "message": "boom"})
    video("d", stage="done")
    video("e", queue=["images"], saved_queue=[{"id": "x1", "name": "images", "state": "queued"}])
    video("f", queue_paused=True, saved_queue=[{"id": "x2", "name": "images", "state": "held"}])
    video("g", job={"state": "stopped", "message": "Stopped by you"})
    got = monitor.overview()["videos"]
    assert {v["slug"]: v["state"] for v in got} == {"a": "running", "b": "needs you", "c": "failed", "d": "done", "e": "queued",
                                                   "f": "paused", "g": "stopped"}
    assert [v["slug"] for v in got][:3] == ["c", "a", "b"] and got[-1]["slug"] == "d"       # what needs you comes first
    assert card("a")["counts"] == {"scenes": 2, "voiced": 1, "shots": 4, "done": 1, "running": 1, "failed": 1, "waiting": 1}
    assert card("b")["message"] == "Needs your approval of the pictures"
    one = web.get("/api/monitor/a").json()
    assert [(h["id"], h["picture"]) for h in one["scenes"][0]["shots"]] == [("1a", "done"), ("1b", "failed"), ("1c", "running"),
                                                                             ("1d", "pending")]
    assert one["scenes"][0]["voice"] and not one["scenes"][1]["voice"] and one["scenes"][0]["shots"][1]["error"] == "blocked"
    assert web.get("/api/monitor/nope").status_code == 404


def test_reading_the_monitor_changes_nothing(studio, web):
    video("a", script=shots("done"))
    spend("a", 0.2)
    before, ledger = contents("a"), list(costs.lines())
    web.get("/api/monitor")
    web.get("/api/monitor/a")
    assert contents("a") == before and list(costs.lines()) == ledger


def test_a_waiting_step_can_be_removed_from_what_the_monitor_shows(studio, web, monkeypatch):
    go, running = threading.Event(), threading.Event()
    video("a")
    monkeypatch.setattr(pipeline, "hold", lambda slug: (running.set(), go.wait(20)), raising=False)
    monkeypatch.setattr(pipeline, "mark", lambda slug, t: None, raising=False)
    pipeline.submit("a", "one", pipeline.Call("hold", "a"))
    assert running.wait(10)
    pipeline.submit("a", "two", pipeline.Call("mark", "a", "x"))
    steps = card("a")["steps"]
    assert [s["name"] for s in steps] == ["one", "two"]
    assert web.delete(f"/api/projects/a/queue/{steps[1]['id']}").status_code == 200
    assert [s["name"] for s in card("a")["steps"]] == ["one"]
    go.set()
