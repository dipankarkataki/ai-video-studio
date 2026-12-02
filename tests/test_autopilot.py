"""Autopilot: off by default, approves a clean step, waits for a person on a problem."""
import time

from app.api import autopilot
from app import pipeline
from app.api.schemas import NewProject
from app.pipeline import jobs
from app.studio import storage


def _project(slug, stage, **extra):
    storage.create_project(slug, {"topic": "t", "stage": stage, "approvals": {}, "job": {"state": "idle"},
                                  "settings": {"autopilot": True, "studio": {"AUTO_SCRIPT_REVIEW": True}}, **extra})


def test_off_by_default():
    assert NewProject(topic="a haunted fort").autopilot is False
    assert not autopilot.is_on({"settings": {}})


def test_it_approves_a_clean_step_and_says_who(studio, monkeypatch):
    sent = []
    monkeypatch.setattr(pipeline, "submit", lambda slug, name, fn: sent.append(name))
    _project("auto", "research", research={"facts": [{"id": "F1"}], "sufficient": True})
    autopilot.advance("auto")
    d = storage.load("auto")
    assert sent == ["script"] and d["approvals"]["research"]["by"] == "autopilot"
    assert any(e["event"].startswith("AUTOPILOT APPROVED") for e in d["log"]) and jobs.BY.get() == ""


def test_it_waits_for_a_person(studio, monkeypatch):
    sent = []
    monkeypatch.setattr(pipeline, "submit", lambda slug, name, fn: sent.append(name))
    _project("thin", "research", research={"facts": [{"id": "F1"}], "sufficient": False})
    autopilot.advance("thin")
    assert "evidence" in storage.load("thin")["autopilot_note"]
    _project("risky", "script", script={"scenes": []}, script_version=1,
             review={"version": 1, "issues": [{"severity": "important", "category": "youtube_policy"}]})
    autopilot.advance("risky")
    assert "YouTube-rule" in storage.load("risky")["autopilot_note"]
    _project("broken", "research", research={"facts": [{"id": "F1"}]})
    storage.update("broken", lambda x: x["job"].update(state="error"))
    autopilot.advance("broken")
    assert sent == []
    assert autopilot.blocker({"stage": "review", "settings": {}, "final": {"checks": [
        {"name": "No long frozen frames (>4s)", "ok": False}]}}) is None
    assert "failed" in autopilot.blocker({"stage": "review", "settings": {}, "final": {"checks": [
        {"name": "Plays / decodes", "ok": False}]}})


def test_missing_sounds_are_searched_once_and_the_final_video_waits_for_you(studio, monkeypatch):
    from app.media import sfx
    sent, asked = [], []
    monkeypatch.setattr(jobs, "submit", lambda slug, name, fn: (sent.append(name), fn()))
    monkeypatch.setattr(pipeline, "submit", lambda slug, name, fn: sent.append(name))
    monkeypatch.setattr(sfx, "resolve_many", lambda descs, **kw: asked.append(descs) or {})
    scene = {"id": 1, "audio": "a.wav", "beats": [{"kind": "sfx", "sound_en": "crowd gasp", "resolved": {"missing": True}}]}
    _project("quiet", "voice", script={"scenes": [scene]})
    autopilot.advance("quiet")
    assert sent == ["sounds"] and asked == [["crowd gasp"]]
    autopilot.advance("quiet")                                   # not found: the video goes on, no second search
    assert sent == ["sounds", "test image"] and len(asked) == 1
    _project("ready", "review", final={"video": "publish/v.mp4", "checks": []})
    autopilot.advance("ready")
    d = storage.load("ready")
    assert not autopilot.is_on(d) and "final" not in d["approvals"] and len(sent) == 2


def test_a_finished_step_starts_the_next_one_in_the_real_queue(studio, monkeypatch):
    ran = []
    monkeypatch.setattr(pipeline, "write_script", lambda slug, *a: ran.append(jobs.BY.get()))
    _project("live", "research", research={"facts": [{"id": "F1"}]})
    jobs.submit("live", "research", lambda: None)
    for _ in range(200):
        if ran and not jobs.busy("live"):
            break
        time.sleep(0.05)
    assert ran == [""] and storage.load("live")["approvals"]["research"]["by"] == "autopilot"      # once, not a loop
    assert "did not move on" in storage.load("live")["autopilot_note"]
