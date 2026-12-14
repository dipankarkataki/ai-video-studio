"""Faults found by A1, the whole-production rehearsal."""
import importlib

import pytest

from app import pipeline
from app.api import projects
from app.api.schemas import NewProject
from app.studio import storage

resume_module = importlib.import_module("app.pipeline.resume")     # the package also has a function of this name


@pytest.mark.parametrize("research", [False, True])
def test_resume_before_the_first_script_keeps_your_research_choice(studio, monkeypatch, research):
    """A video made with research off waits at the research stage until its first script is written. Resume there ran
    the research you had turned off - a paid call, also when the studio resumed by itself."""
    queued = []
    monkeypatch.setattr(resume_module, "submit", lambda slug, name, fn: queued.append(name))
    monkeypatch.setattr(pipeline, "submit", lambda slug, name, fn: True)      # creating: nothing runs yet, as if cut off
    slug = projects.create(NewProject(topic="a story", duration_min=0.5, research=research))["slug"]
    assert storage.load(slug)["stage"] == "research"
    resume_module.resume(slug)
    assert queued == (["research"] if research else ["script"])


def test_the_monitor_never_asks_you_to_approve_research_you_turned_off(studio):
    from app.studio import monitor
    skipped = {"stage": "research", "research": {"skipped": True}, "job": {"state": "done"}}
    assert monitor.state_of(skipped)[0] == "waiting"
    assert monitor.state_of({**skipped, "research": {"facts": []}})[0] == "needs you"


@pytest.mark.parametrize("job, queued", [("complete video", ["complete video"]), ("thumbnail", []), (None, [])])
def test_resume_on_a_long_video_only_finishes_the_merge(studio, monkeypatch, job, queued):
    """Resume on the whole-video container wrote a script for it (paid) and left the long video at the script stage."""
    got = []
    monkeypatch.setattr(resume_module, "submit", lambda slug, name, fn: got.append(name))
    storage.create_project("long", {"topic": "x", "kind": "series", "stage": "parts", "settings": {}, "series": {"parts": []},
                                    "job": {"name": job, "state": "error", "interrupted": True}})
    resume_module.resume("long")
    assert got == queued and storage.load("long")["stage"] == "parts"
