"""A whole video from topic to final approval, plus research choices and the trash."""
import time

from app.api import approvals, projects
from app.api.schemas import NewProject
from app.studio import storage, trash

from conftest import project_dir


def new(**kw):
    kw.setdefault("topic", "उल्लू क्यों जागते हैं")
    kw.setdefault("duration_min", 0.5)
    kw.setdefault("research", False)
    return projects.create(NewProject(**kw))["slug"]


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
    editing.assemble(slug)                           # edit → re-assemble → approve again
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
