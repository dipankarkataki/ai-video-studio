"""Vertical and horizontal videos are learned apart: a Short is watched very differently from a long video."""
import pytest

from app.intelligence import calibration
from app.studio import attention, growth, playbook, storage, youtube


def _videos(monkeypatch, *rows):
    """rows: (shape, predicted, real). Each becomes a published project and its synced YouTube video."""
    videos = []
    for i, (shape, predicted, real) in enumerate(rows):
        slug = f"s{i:02d}"
        storage.create_project(slug, {"topic": slug, "stage": "done", "settings": {"genre": "horror", "orientation": shape}})
        storage.update(slug, lambda d, i=i, p=predicted: d.update(youtube_id=f"y{i}", prediction={"avg_view_percent": p, "frozen": True}))
        videos.append({"id": f"y{i}", "shape": shape, "short": shape == "vertical", "duration": 50 if shape == "vertical" else 400,
                       "published": "2026-12-01", "a": {"avg_pct": real, "avg_view_s": 30, "views": 500}})
    monkeypatch.setattr(youtube, "data", lambda: {"videos": videos})


def test_one_shapes_miss_never_corrects_the_other(studio, monkeypatch):
    _videos(monkeypatch, *[("horizontal", 50, 30)] * 3, *[("vertical", 50, 70)] * 3)
    assert calibration.report(shape="horizontal")["shift"] == -20
    assert calibration.report(shape="vertical")["shift"] == 20
    assert calibration.report(shape="vertical")["videos"] == 3


def test_the_other_shape_is_shown_only_while_this_one_has_no_results(studio, monkeypatch):
    _videos(monkeypatch, *[("horizontal", 50, 30)] * 3)
    assert calibration.shape_to_show(None, "vertical") == "horizontal"
    assert calibration.report(shape="vertical")["videos"] == 0       # asked for vertical: nothing borrowed


def test_attention_timing_learns_each_shape_from_its_own_videos(studio, monkeypatch):
    _videos(monkeypatch, *[("horizontal", 50, 40)] * 2, *[("vertical", 50, 60)] * 3)
    assert len(attention._own_videos("horror", "horizontal")) <= 2
    tall = attention.compute("horror", "vertical")
    assert tall["shape"] == "vertical" and tall["total_min"] <= 3
    wide = attention.compute("horror")
    assert wide["shape"] == "horizontal" and wide["total_min"] > tall["total_min"]


@pytest.mark.parametrize("area,carries", [("length", False), ("pacing", False), ("thumbnail", False),
                                          ("topic", True), ("hook", True), ("voice", True)])
def test_an_old_youtube_lesson_about_format_stays_with_horizontal(studio, tmp_path, monkeypatch, area, carries):
    monkeypatch.setattr(playbook, "DIR", tmp_path / "pb")
    playbook.add(None, area, f"a lesson about {area} of the videos", source="youtube")
    assert playbook.selection(None, "horizontal")["used"]
    assert bool(playbook.selection(None, "vertical")["used"]) == carries


def test_your_own_rules_and_lessons_seen_in_both_shapes_apply_everywhere(studio, tmp_path, monkeypatch):
    monkeypatch.setattr(playbook, "DIR", tmp_path / "pb")
    playbook.add(None, "length", "always keep it under two minutes", source="creator")
    playbook.add(None, "pacing", "cut on every spoken question", source="youtube", shape="vertical")
    assert len(playbook.selection(None, "vertical")["used"]) == 2
    assert len(playbook.selection(None, "horizontal")["used"]) == 1
    playbook.add(None, "pacing", "cut on every spoken question", source="youtube", shape="horizontal")
    assert len(playbook.selection(None, "horizontal")["used"]) == 2       # now seen in both


def test_a_vertical_video_up_to_three_minutes_is_a_short_and_can_still_be_linked(studio, monkeypatch):
    assert youtube._shape({"fileDetails": {"videoStreams": [{"widthPixels": 608, "heightPixels": 1080}]}}) == "vertical"
    assert youtube._shape({"fileDetails": {"videoStreams": [{"widthPixels": 1920, "heightPixels": 1080, "rotation": "clockwise"}]}}) == "vertical"
    assert youtube._shape({}) is None
    storage.create_project("tall", {"topic": "चंद्रताल की पुकार", "stage": "done", "settings": {"orientation": "vertical"}})
    monkeypatch.setattr(youtube, "data", lambda: {"videos": [{"id": "y1", "title": "चंद्रताल की पुकार", "short": True, "shape": "vertical"}]})
    assert [x["video_id"] for x in growth.link_suggestions()] == ["y1"]
