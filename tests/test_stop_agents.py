"""Stopping an agent task from Runs & queue: before its next paid call, also while it is still waiting its turn."""
import threading

from app.api import agents as api
from app.core import cancel, tasks


def test_a_running_task_stops_at_the_next_checkpoint_and_can_be_restarted():
    started, go, after = threading.Event(), threading.Event(), []

    def fn(say):
        started.set()
        go.wait(5)
        cancel.check()                      # what every paid AI call does first
        after.append(1)

    t = tasks.submit("t", "stop me", fn, key="stop-running")
    assert started.wait(5)
    assert api.stop_task(t["id"]) == {"stopped": True}
    assert "Stopping" in tasks.get(t["id"])["message"]
    go.set()
    done = tasks.wait(t["id"], 5)
    assert done["state"] == "stopped" and done["error"] is None and not after
    assert api.stop_task(t["id"]) == {"stopped": False}


def test_a_queued_task_stops_at_once_without_running_and_the_other_one_is_untouched():
    release, ran = threading.Event(), []
    first = tasks.submit("t", "holds the data", lambda say: release.wait(5) and "ok", key="q1", locks=["stop-test"])
    second = tasks.submit("t", "waits", lambda say: ran.append(1), key="q2", locks=["stop-test"])
    tasks.stop(second["id"])
    assert tasks.wait(second["id"], 5)["state"] == "stopped"
    release.set()
    assert tasks.wait(first["id"], 5)["state"] == "done" and not ran
