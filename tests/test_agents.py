"""Agents work side by side (one never blocks another; the same data takes turns; asking twice joins), Fix next and
Channel health fix things for good (with Undo), and the Studio Doctor repairs safe problems by itself."""
import threading
import time

import pytest

from app.api import grow
from app.core import tasks
from app.studio import doctor, growth, playbook, prefs, storage, youtube


@pytest.fixture
def yt(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, "DIR", tmp_path / "_yt")
    monkeypatch.setattr(growth, "DIR", tmp_path / "_growth")
    return tmp_path


def test_agents_run_side_by_side_and_share_data_safely():
    gate, order = threading.Event(), []

    def slow(name):
        def fn(say):
            say(f"{name} working")
            order.append(f"{name}-start")
            gate.wait(5)
            order.append(f"{name}-end")
        return fn

    a = tasks.submit("sync", "Sync A", slow("A"), scope="t1", locks=["yt:t1"])
    b = tasks.submit("stories", "Stories", slow("S"), scope="t1", locks=["stories:t1"])   # other data: starts at once
    c = tasks.submit("analyze", "Analysis", slow("C"), scope="t1", locks=["yt:t1"], key="analyze:t1-own")
    again = tasks.submit("sync", "Sync A again", slow("X"), scope="t1", locks=["yt:t1"])
    joined = tasks.submit("analyze", "Analysis", slow("Y"), scope="t1", joins=["sync:t1"])
    assert again["id"] == a["id"] and joined["id"] == a["id"]          # asked twice → the same task, never paid twice
    end = time.time() + 3
    while time.time() < end and not ({"A-start", "S-start"} <= set(order)):
        time.sleep(0.01)
    assert {"A-start", "S-start"} <= set(order) and "C-start" not in order   # A and S together; C waits for A's data
    assert tasks.get(c["id"])["state"] == "queued" and "waiting" in tasks.get(c["id"])["message"].lower()
    gate.set()
    for t in (a, b, c):
        assert tasks.wait(t["id"], 5)["state"] == "done"
    assert order.index("C-start") > order.index("A-end")              # the same channel's data: one after the other
    rows = {t["id"] for t in tasks.listing("t1")}
    assert {a["id"], b["id"], c["id"]} <= rows


def test_a_failing_agent_is_reported_and_quiet_checks_leave_no_noise():
    def broken(say):
        raise RuntimeError("quota gone")
    bad = tasks.submit("selfcheck", "Self-check", broken, scope="t2")
    assert tasks.wait(bad["id"], 5)["state"] == "error" and "quota gone" in tasks.get(bad["id"])["error"]
    q = tasks.submit("doctor", "Doctor", lambda say: None, key="doc-test", quiet=True)
    time.sleep(0.2)
    assert tasks.get(q["id"]) is None                                  # nothing to report → not kept
    q2 = tasks.submit("doctor", "Doctor", lambda say: "fixed 1 thing", key="doc-test2", quiet=True)
    assert tasks.wait(q2["id"], 5)["result"] == "fixed 1 thing"


def test_grow_page_agents_never_refuse(studio, yt, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(growth, "analyze", lambda *a, **k: gate.wait(5))
    from app.studio import ideas
    monkeypatch.setattr(ideas, "discover", lambda say: gate.wait(5))
    r1 = grow.analyze()
    r2 = grow.stories_discover()                                       # used to be refused: "already working"
    r3 = grow.analyze()
    assert r1["task"]["id"] == r3["task"]["id"] and r2["task"]["id"] != r1["task"]["id"]
    view = grow.overview()["job"]
    assert view["state"] == "running" and {t["kind"] for t in view["tasks"]} >= {"analyze", "stories"}
    gate.set()
    tasks.wait(r1["task"]["id"], 5)
    tasks.wait(r2["task"]["id"], 5)


def test_fix_applies_for_good_and_undo_puts_it_back(studio, yt):
    prefs.save({"COLD_OPEN": False, "STILL_SECONDS": 14})
    growth.merge_fixes([{
        "title": "Rework the first 30 seconds", "detail": "57% leave in 30 s", "area": "hook", "priority": "now",
        "steps": ["Start with a sound"], "expected_impact": "60% at 30 s", "how_to_verify": "at_30s > 55%",
        "evidence": {"reasoning": "at_30s 43%", "data": [{"metric": "at_30s", "value": "43%", "source": "retention"}]},
        "auto": {"rules": [{"area": "hook", "rule": "Open at 0:00 with a sudden in-story sound"}],
                 "settings": [{"key": "COLD_OPEN", "value": "true"}, {"key": "STILL_SECONDS", "value": "99"},
                              {"key": "NOT_ALLOWED", "value": "x"}],
                 "manual": ["Update the channel banner"], "code": ""}},
        {"title": "Rename the channel", "detail": "d", "area": "channel", "priority": "soon", "steps": ["Rename it in YouTube Studio"]}])
    fx = {f["title"]: f for f in grow.overview()["fixes"]}
    hook, chan = fx["Rework the first 30 seconds"], fx["Rename the channel"]
    assert hook["plan"]["auto_fixable"] and hook["plan"]["settings"] == 1     # 99 s is out of range, unknown keys ignored
    assert not chan["plan"]["auto_fixable"]                                   # needs a person → Copy for Claude Code
    plan = grow.fix_plan(chan["id"])
    assert "Rename it in YouTube Studio" in plan["brief"] and plan["manual"] == ["Rename it in YouTube Studio"]
    with pytest.raises(Exception):
        grow.fix_apply(chan["id"], grow.FixApply())

    grow.fix_apply(hook["id"], grow.FixApply())
    assert prefs.value("COLD_OPEN") is True
    lessons = [x["lesson"] for x in playbook.load(None)["lessons"]]
    assert "Open at 0:00 with a sudden in-story sound" in lessons             # every future script reads it
    assert hook["id"] not in {f["id"] for f in grow.overview()["fixes"]}
    assert grow.overview()["fixed_recent"][0]["applied"]["settings"] == {"COLD_OPEN": [False, True]}

    grow.fix_undo(hook["id"])
    assert prefs.value("COLD_OPEN") is False
    assert "Open at 0:00 with a sudden in-story sound" not in [x["lesson"] for x in playbook.load(None)["lessons"]]
    assert hook["id"] in {f["id"] for f in grow.overview()["fixes"]}


def test_an_older_fix_and_a_health_point_can_be_fixed(studio, yt):
    growth.merge_fixes([{"title": "Faster pacing", "detail": "d", "area": "pacing", "priority": "now",
                         "steps": ["A new reveal every 45 s", "Pictures change every 5 s"]}])   # no `auto` (older analysis)
    f = growth.fixes()[0]
    assert len(growth.fix_plan(f)["rules"]) == 2
    growth._write(growth._ins_name(), {"not_working": [{"insight": "Long atmospheric intros lose viewers before 0:30",
                                                        "evidence": "at_30s 43%", "fix_title": ""}]})
    h = grow.health_fix("n", 0)
    assert h["plan"]["auto_fixable"] and h["plan"]["rules"][0]["area"] == "hook"
    grow.fix_apply(h["id"], grow.FixApply())
    assert any("atmospheric intros" in x["lesson"] for x in playbook.load(None)["lessons"])


def test_doctor_fixes_safe_problems_by_itself_and_respects_undo(studio, monkeypatch):
    storage.create_project("stuck", {"slug": "stuck", "topic": "t", "stage": "images", "settings": {},
                                     "job": {"state": "running", "name": "images", "message": "Drawing"}})
    def check_full_price_pictures(led):
        return [doctor._f("full-price-pictures", "cost", "medium", "Most pictures at full price", "d", ["e"],
                          {"kind": "setting", "changes": {"IMAGE_MODE_DEFAULT": "economy"}, "label": "Economy", "auto": True})]
    monkeypatch.setattr(doctor, "CHECKS", [check_full_price_pictures if c.__name__ == "check_full_price_pictures" else c
                                           for c in doctor.CHECKS])
    prefs.save({"IMAGE_MODE_DEFAULT": "now"})
    did = doctor.scan()
    assert did and "full price" in did and "busy" in did
    assert prefs.value("IMAGE_MODE_DEFAULT") == "economy"
    assert storage.load("stuck")["job"]["state"] == "stopped"                 # resumable, nothing lost
    rep = doctor.report()
    auto = [a for a in rep["applied"] if a["by"] == "doctor"]
    assert {a["id"] for a in auto} >= {"full-price-pictures", "stale-job-stuck"}

    setting = next(a for a in auto if a["id"] == "full-price-pictures")
    doctor.undo(setting["key"])            # two fixes in the same millisecond: undo picks the right one
    assert prefs.value("IMAGE_MODE_DEFAULT") == "now"
    doctor.scan()                                                              # undone by the creator → not again
    assert prefs.value("IMAGE_MODE_DEFAULT") == "now"

    prefs.save({"DOCTOR_AUTOFIX": False, "IMAGE_MODE_DEFAULT": "now"})
    assert doctor.scan() is None
