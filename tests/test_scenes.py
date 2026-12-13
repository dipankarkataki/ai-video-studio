"""Editing, adding and removing scenes after the video is made."""
import pytest
from fastapi import HTTPException

from app.api import editing, projects
from app.api.schemas import NewProject

from conftest import project_dir


def order(d):
    return [s["id"] for s in d["script"]["scenes"]]


def test_scene_editing(studio, confirms):
    slug = projects.create(NewProject(topic="owls", duration_min=0.5, research=False))["slug"]
    d = studio.to_review(slug)
    assert order(d) == [1, 2, 3]

    # narration changed → voice re-recorded, images kept, final video marked out of date
    s1 = d["script"]["scenes"][0]
    imgs = [s["image"] for s in s1["shots"]]
    editing.change_scene(slug, 1, editing.SceneEdit(narration_hi="नई कहानी शुरू होती है। " * 4))
    d = studio.wait(slug)
    s1b = d["script"]["scenes"][0]
    assert s1b["audio_v"] != s1["audio_v"] and [s["image"] for s in s1b["shots"]] == imgs and d["final"]["stale"]

    # a new scene after scene 1
    r = editing.new_scene(slug, editing.NewScene(after_id=1, narration_hi="बीच में नया दृश्य। " * 3, visual_en="owl"))
    d = studio.wait(slug)
    assert order(d)[1] == r["id"]
    new = next(s for s in d["script"]["scenes"] if s["id"] == r["id"])
    assert new.get("audio") and all(sh["image_status"] == "done" for sh in new["shots"])

    # remove scene 3 → its files go
    editing.remove_scene(slug, 3)
    d = studio.wait(slug)
    assert 3 not in order(d) and not (project_dir(slug) / "audio/scene-003.wav").exists()

    for bad in (lambda: editing.change_scene(slug, 99, editing.SceneEdit(narration_hi="x")),
                lambda: editing.change_scene(slug, 1, editing.SceneEdit(narration_hi="  "))):
        with pytest.raises(HTTPException):
            bad()

    editing.assemble(slug, replace=True)
    d = studio.wait(slug)
    expect = sum(s["scene_duration"] for s in d["script"]["scenes"]) + float(d["final"].get("intro_seconds") or 0) \
        + float(d["final"].get("outro_seconds") or 0)
    assert abs(d["final"]["duration"] - expect) < 1.5 and not d["final"].get("stale")
    assert studio.finish(slug)["stage"] == "done"
