"""Pacing is learned only from enough videos; one unusual video can't steer it."""
import pytest

from app.studio import attention, trends


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(trends, "demand", lambda: {})
    monkeypatch.setattr(attention, "_own_videos", lambda g, *a: [])


def _rows(videos, short=(15, 10, 2.0), long=(55, 18, 9.0), scenes=3):
    """`videos` videos, each with a few scenes of two lengths: short ones hold viewers, long ones lose them."""
    return [{"video_id": f"v{v}", "duration_s": d, "avg_shot_s": shot, "loss_per_min": loss}
            for v in range(videos) for d, shot, loss in (short, long) for _ in range(scenes)]


def _compute(monkeypatch, rows, genre="horror"):
    monkeypatch.setattr(attention, "_scene_rows", lambda g, *a: rows)
    return attention.compute(genre)


@pytest.mark.parametrize("videos, status, confidence", [
    (0, "default - not enough videos", "low"),
    (4, "default - not enough videos", "low"),
    (5, "provisional", "low"),
    (9, "provisional", "low"),
    (10, "measured", "medium"),
    (19, "measured", "medium"),
    (20, "measured", "high"),
])
def test_thresholds(quiet, monkeypatch, videos, status, confidence):
    default = _compute(monkeypatch, [])
    m = _compute(monkeypatch, _rows(videos, scenes=40))      # many scenes never stand in for videos
    p = m["evidence"]["pacing"]
    assert (p["status"], p["confidence"], p["videos"], p["scenes"]) == (status, confidence, videos, videos * 80)
    if videos < 5:
        assert (m["scene_s"], m["picture_s"]) == (default["scene_s"], default["picture_s"]) == (28, 15)
    else:
        assert m["scene_s"] < 28 and m["picture_s"] < 15
    assert f"{videos} video(s)" in m["evidence"]["reasoning"] and confidence in m["evidence"]["reasoning"]


def test_more_videos_move_pacing_further(quiet, monkeypatch):
    five, ten, forty = (_compute(monkeypatch, _rows(n))["scene_s"] for n in (5, 10, 40))
    assert 28 > five > ten > forty >= 10


def test_one_unusual_video_does_not_decide(quiet, monkeypatch):
    normal = _rows(6, short=(15, 10, 8.0), long=(55, 18, 3.0))                  # long scenes hold better
    wild = [{"video_id": "wild", "duration_s": d, "avg_shot_s": s, "loss_per_min": loss}
            for d, s, loss in ((15, 10, -500.0), (55, 18, 900.0)) for _ in range(200)]   # one video says the opposite, loudly
    assert _compute(monkeypatch, normal + wild)["scene_s"] == _compute(monkeypatch, _rows(7, (15, 10, 8.0), (55, 18, 3.0)))["scene_s"] > 28


def test_nothing_to_compare_or_too_few_in_a_bucket_keeps_the_default(quiet, monkeypatch):
    one_length = [{"video_id": f"v{v}", "duration_s": 15, "avg_shot_s": 10, "loss_per_min": 1.0} for v in range(12)]
    m = _compute(monkeypatch, one_length)
    assert m["scene_s"] == 28 and m["evidence"]["pacing"]["status"] == "default - no clear difference yet"
    thin = one_length + [{"video_id": f"v{v}", "duration_s": 55, "avg_shot_s": 18, "loss_per_min": 0.0} for v in range(2)]
    assert _compute(monkeypatch, thin)["scene_s"] == 28                          # only 2 videos in the other bucket


def test_unusable_rows_do_not_count(quiet, monkeypatch):
    bad = [{"video_id": "a", "duration_s": 0, "avg_shot_s": None, "loss_per_min": 1.0},
           {"video_id": "b", "duration_s": 20, "avg_shot_s": 10, "loss_per_min": None},
           {"video_id": "c", "duration_s": 20, "avg_shot_s": 10, "loss_per_min": float("nan")},
           {"video_id": None, "duration_s": 20, "avg_shot_s": 10, "loss_per_min": 1.0}]
    m = _compute(monkeypatch, _rows(4) + bad)
    assert m["evidence"]["pacing"]["videos"] == 4 and m["scene_s"] == 28
    no_shots = [{**r, "avg_shot_s": None} for r in _rows(8)]                      # scene time learned, picture time not
    m = _compute(monkeypatch, no_shots)
    assert m["scene_s"] < 28 and m["picture_s"] == 15 and m["evidence"]["pacing"]["picture_videos"] == 0


def test_the_prompt_says_how_sure_it_is(quiet, monkeypatch):
    m = _compute(monkeypatch, _rows(6))
    monkeypatch.setattr(attention, "cached", lambda g, p=None, *a: m)
    line = attention.for_prompt("horror", None)
    assert "provisional, 6 video(s), low confidence" in line and "0 of your videos" in line
