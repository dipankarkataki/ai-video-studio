"""Gemini spend: draw only the pictures the video shows, and use the cheap model where it is enough."""
from app.core import config, costs
from app.pipeline import jobs


def test_stills_one_picture_per_14s(monkeypatch):
    monkeypatch.setattr(config, "STILLS_MODE", True)
    assert jobs.shots_for(40, {})[0] == 3                 # was 5 at the 8 s video-clip limit
    assert jobs.shots_for(5, {})[0] == 1
    assert jobs.shots_for(40, {"still_seconds": 20})[0] == 2
    n, per = jobs.shots_for(70, {"still_seconds": 99})   # clamped: no picture longer than 20 s
    assert per <= 20 and n == 4
    total = sum(jobs.shots_for(s, {})[0] for s in [39] * 34)   # a 22-minute part: 34 scenes of ~39 s
    assert total <= 34 * 3                                  # ~100 pictures instead of ~170


def test_ai_video_keeps_the_8s_clip_limit(monkeypatch):
    monkeypatch.setattr(config, "STILLS_MODE", False)
    n, clip = jobs.shots_for(40, {})
    assert n == 5 and clip == 8


def test_fast_model_priced_lower(monkeypatch, tmp_path):
    monkeypatch.setattr(costs, "DIR", tmp_path)
    monkeypatch.setattr(config, "GEMINI_FAST_MODEL", "flash-x")
    monkeypatch.setattr(config, "GEMINI_TEXT_MODEL", "big-y")
    fast = costs.record("flash-x", 100_000, 10_000)["usd"]
    big = costs.record("big-y", 100_000, 10_000)["usd"]
    assert fast < big / 3
