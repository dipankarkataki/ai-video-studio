"""A whole video from topic to final approval, plus research choices and the trash."""
import time

import pytest

from app.api import approvals, projects
from app.api.schemas import NewProject
from app.studio import storage, trash
from conftest import project_dir


def new(**kw):
    kw.setdefault("topic", "उल्लू क्यों जागते हैं")
    kw.setdefault("duration_min", 0.5)
    kw.setdefault("research", False)
    return projects.create(NewProject(**kw))["slug"]


@pytest.mark.fullsize      # one whole video at the real size in every full run
def test_full_video(studio):
    slug = new()
    d = studio.to_review(slug)
    assert d["final"]["duration"] > 1
    d = studio.finish(slug)
    assert d["stage"] == "done"
    pub = sorted(p.name for p in (project_dir(slug) / "publish").iterdir())
    assert any(n.endswith(".mp4") for n in pub) and any(n.endswith(".srt") for n in pub)
    assert d["final"]["youtube"]["title"]
    assert (project_dir(slug) / "images").exists()   # working files are kept after approval (re-editable)


def test_reopen_an_approved_video(studio):
    import pytest
    from fastapi import HTTPException
    from app.api import editing
    slug = new()
    studio.to_review(slug)
    with pytest.raises(HTTPException):
        projects.reopen(slug)                        # not approved yet: already editable
    studio.finish(slug)
    projects.reopen(slug)
    d = storage.load(slug)
    assert d["stage"] == "review" and "final" not in d["approvals"]
    editing.assemble(slug, replace=True)             # edit → re-assemble → approve again
    studio.wait(slug)
    d = studio.finish(slug)
    assert d["stage"] == "done" and d["final"]["youtube"]["title"]

    storage.update(slug, lambda x: x.__setitem__("cleaned", True))   # approved under the old rule: files gone
    with pytest.raises(HTTPException) as e:
        projects.reopen(slug)
    assert "before working files were kept" in e.value.detail


def test_research_off_goes_straight_to_script(studio):
    d = studio.wait(new(research=False))
    assert d["stage"] == "script" and d["research"]["skipped"]


def test_skip_research_after_it_finished(studio):
    slug = new(research=True, genre="educational")
    d = studio.wait(slug)
    assert d["research"].get("facts")
    approvals.skip_research(slug)
    d = studio.wait(slug)
    assert d["stage"] == "script" and d["research"] == {"skipped": True}


def test_skip_research_while_running(studio, monkeypatch):
    from app.ai import llm
    from conftest import fake_research

    def slow(*a, **k):
        time.sleep(1.5)
        return fake_research()
    monkeypatch.setattr(llm, "research", slow)
    slug = new(research=True, genre="educational")
    time.sleep(0.5)
    approvals.skip_research(slug)
    d = studio.wait(slug)
    assert d["stage"] == "script" and d["research"].get("skipped")
    assert not (project_dir(slug) / "research" / "sources.md").exists()  # the late result was discarded


def test_delete_goes_to_trash_and_restores(studio):
    slug = new()
    studio.wait(slug)
    r = projects.delete(slug)
    assert not project_dir(slug).exists()
    assert [i["slug"] for i in trash.items()] == [slug]
    assert trash.restore(r["trash_id"]) == slug
    assert storage.load(slug)["topic"]
    assert trash.items() == []


def test_skip_landing_while_research_saves_is_never_lost(studio, monkeypatch):
    """The Skip arrives in the moment between research finishing and its result being saved."""
    from app.pipeline import research
    real = research._progress

    def progress(slug, done, total, message):
        real(slug, done, total, message)
        if message.startswith("Saving"):                 # the creator presses Skip right now
            storage.update(slug, lambda x: x.update(research_skip=True, research={"skipped": True}))
    monkeypatch.setattr(research, "_progress", progress)
    slug = new(research=True, genre="educational")
    d = studio.wait(slug)
    assert d["research"] == {"skipped": True}
    assert not (project_dir(slug) / "research" / "sources.md").exists()


def test_final_approval_keeps_every_file(studio):
    """Files are deleted only when the project is deleted - never on approval."""
    slug = new()
    studio.to_review(slug)
    before = {p.relative_to(project_dir(slug)) for p in project_dir(slug).rglob("*")
              if p.is_file() and p.suffix in (".png", ".jpg", ".wav", ".mp3", ".mp4")}
    assert any(p.suffix == ".png" for p in before) and any(p.suffix == ".wav" for p in before)
    d = studio.finish(slug)
    assert d["stage"] == "done" and not d.get("cleaned")
    after = {p.relative_to(project_dir(slug)) for p in project_dir(slug).rglob("*") if p.is_file()}
    assert before <= after, sorted(map(str, before - after))[:5]


def test_a_stopped_test_picture_can_go_back_to_the_script(studio, confirms):
    from app.api import approvals as a
    from app.api.schemas import NewProject
    from app.api import projects
    from app.studio import storage

    slug = projects.create(NewProject(topic="owls at night", duration_min=1, research=True))["slug"]
    studio.wait(slug)
    a.approve_research(slug)
    studio.wait(slug)
    a.approve_script(slug)
    studio.wait(slug)
    a.approve_voice(slug)
    d = studio.wait(slug)
    assert d["stage"] == "test_image"
    storage.update(slug, lambda x: x.__setitem__("job", {"state": "stopped", "name": "test image"}))
    recorded = len(studio.tts_calls)

    a.back_to_script(slug)
    d = storage.load(slug)
    assert d["stage"] == "script" and d["job"] == {"state": "idle"} and d["test"] == {}
    assert "script" not in d["approvals"] and not any(sc.get("shots") or sc.get("audio") for sc in d["script"]["scenes"])
    assert (storage.project_dir(slug) / "audio" / "scene-001.wav").exists()

    a.approve_script(slug)
    studio.wait(slug)
    assert len(studio.tts_calls) == recorded      # nothing changed, so nothing was recorded again
    a.approve_voice(slug)
    assert studio.wait(slug)["test"]["image"]["status"] == "ready"
