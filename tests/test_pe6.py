"""PE6: how each video was made and how it did - nothing concluded from too few."""
import pytest

from app.core import costs
from app.intelligence import production
from app.studio import storage, youtube
from test_pe31 import web  # noqa: F401 - a pytest fixture
from test_pe51 import voiced  # noqa: F401 - a pytest fixture
# ruff: noqa: F811


def vids(*values, key="usd_per_minute"):
    return [{key: v, "approved_at": i} for i, v in enumerate(values)]


def test_under_five_videos_nothing_is_concluded():
    for n in range(production.MINIMUM):
        got = production.compare(vids(*[1.0] * n), "usd_per_minute", False)
        assert got == {"state": "not enough data", "videos": n, "needed": 5}
    assert production.compare(vids(1, 1, 1, 1, None, None), "usd_per_minute", False)["videos"] == 4     # missing is not zero


@pytest.mark.parametrize("values, higher_is_better, state", [
    ((10, 10, 10, 5, 5), False, "better"), ((10, 10, 10, 15, 15), False, "worse"), ((10, 10, 10, 10.2, 10.3), False, "no clear change"),
    ((40, 40, 40, 50, 50), True, "better"), ((40, 40, 40, 30, 30), True, "worse"),
    ((1, 100, 10, 10, 10), False, "no clear change")])                  # one odd early video does not make an improvement
def test_later_videos_must_beat_the_earlier_ones_clearly(values, higher_is_better, state):
    got = production.compare(vids(*values), "usd_per_minute", higher_is_better)
    assert got["state"] == state and got["videos"] == 5 and got["later_videos"] == 2, got


def test_a_finished_video_keeps_how_it_was_made(studio, voiced, web, monkeypatch):
    from app.ai import gemini
    from app.api import approvals
    from app.studio import assets
    draw = gemini.image

    def recorded(prompt, out, *a, **k):                    # as the real drawing does: every picture gets its record
        with assets.making("picture", out, prompt, "gemini-image-test", {}) as take:
            draw(prompt, take, *a, **k)
    monkeypatch.setattr(gemini, "image", recorded)
    for step in (approvals.approve_voice, approvals.approve_test_image, approvals.approve_images):
        step(voiced)
        studio.wait(voiced)
    if storage.load(voiced)["stage"] != "review":
        approvals.use_stills(voiced)
        studio.wait(voiced)
    assert production.facts(storage.load(voiced)) is None                  # not finished: nothing to count
    costs.project.set(voiced)
    costs.record("gemini-image-test", usd=0.30)
    costs.project.set(None)
    approvals.approve_final(voiced)
    studio.wait(voiced)
    got = storage.load(voiced)["production"]
    shots = storage.all_shots(storage.load(voiced))
    assert got["shots"] == len(shots) and got["inspected"] == got["passed"] == len(shots) and got["redrawn"] == 0
    assert got["takes"] >= len(shots) and got["takes_per_shot"] >= 1 and got["approved_by"] == "creator" and got["hours"] is not None
    assert abs(got["usd"] - costs.video_counted(voiced)) < 1e-6 and got["usd_per_minute"] > 0
    storage.update(voiced, lambda d: d.__setitem__("youtube_id", "abcdefghijk"))
    monkeypatch.setattr(youtube, "data", lambda: {"videos": [{"id": "abcdefghijk", "a": {"avg_pct": 47, "views": 120}}]})
    r = web.get("/api/production").json()
    mine = r["videos"][-1]
    assert mine["slug"] == voiced and mine["avg_pct"] == 47 and mine["views"] == 120 and r["count"] == 1
    assert all(c["state"] == "not enough data" for c in r["claims"])


def test_a_video_of_another_channel_is_not_counted(studio):
    for slug, cid in (("a", "one"), ("b", "two")):
        storage.create_project(slug, {"topic": slug, "stage": "done", "settings": {"channel_id": cid},
                                      "production": {"slug": slug, "approved_at": 1}})
    assert [r["slug"] for r in production.rows("one")] == ["a"] and len(production.rows(None)) == 2
