"""What each video cost and why: per-video and total cost, the breakdown by step, what to keep and avoid, and the one-click
fix that turns real numbers into permanent rules for the agents (with undo)."""
from fastapi.testclient import TestClient

from app.core import costs
from app.studio import cost_review as cr
from app.studio import playbook, storage


def _spend(slug, step, kind, usd, n=1, note=""):
    costs.project.set(slug)
    costs.step.set(step)
    model = {"image": "gemini-3.1-flash-image", "text": "gemini-text", "voice": "gemini-tts"}[kind]
    for _ in range(n):
        costs.record(model, 100, 100, usd=usd, note=note)


def _video(slug, redrawn=4, pictures=10, drafts=3, minutes=2.0, channel="", stage="done"):
    shots = [{"id": f"1{chr(97 + i)}", "image_status": "done",
              "qa": {"ok": True, **({"auto_fixed": "duplicate person: twice"} if i < redrawn else {})}} for i in range(pictures)]
    storage.create_project(slug, {"stage": stage, "topic": slug, "settings": {"channel_id": channel} if channel else {},
                                  "script_version": drafts, "final": {"duration": minutes * 60, "video": "x.mp4"},
                                  "script": {"title_en": slug, "title_hi": slug, "characters": [{"id": "a"}],
                                             "scenes": [{"id": 1, "shots": shots}]}})


def test_the_cost_of_a_video_is_split_by_step_and_totalled(studio):
    _video("v1")
    _spend("v1", "script", "text", 0.30, n=3)
    _spend("v1", "images", "image", 0.07, n=12)
    _spend("v1", "voice", "voice", 0.10)
    _spend("other-video", "images", "image", 5.0)               # another project's money is not counted here
    b = cr.brief(storage.load("v1"))
    assert b["usd"] == round(0.9 + 0.84 + 0.10, 4) and b["calls"] == 16 and b["minutes"] == 2.0
    assert b["per_minute"] == round(b["usd"] / 2, 3)
    r = cr.review("v1")
    assert [s["label"] for s in r["steps"]] == ["Script", "Pictures", "Voice recording"]
    assert abs(sum(s["share"] for s in r["steps"]) - 1) < 0.01 and r["by_kind"]["image"] == 0.84


def test_what_to_avoid_and_keep_comes_from_the_videos_own_numbers(studio):
    _video("v1", redrawn=4, pictures=10, drafts=3)
    _spend("v1", "script", "text", 0.30, n=3)
    _spend("v1", "images", "image", 0.07, n=12)
    _spend("v1", "images", "image", 0.035, n=3, note="economy batch")
    r = cr.review("v1")
    avoid = {t["title"] for t in r["tips"] if t["kind"] == "avoid"}
    assert any("4 of 10 pictures were drawn twice" in t for t in avoid) and any("took 3 drafts" in t for t in avoid)
    twice = next(t for t in r["tips"] if "drawn twice" in t["title"])
    assert twice["usd"] > 0 and "duplicate person" in twice["detail"]
    draft = next(t for t in r["tips"] if "3 drafts" in t["title"])
    assert draft["usd"] == round(0.9 * 2 / 3, 2)
    assert any(t["kind"] == "keep" and "half price" in t["title"] for t in r["tips"])
    _video("clean", redrawn=0, pictures=10, drafts=1)
    keep = {t["title"] for t in cr.review("clean")["tips"] if t["kind"] == "keep"}
    assert "No picture needed a redraw" in keep and "The script was right in one draft" in keep


def test_the_fix_adds_permanent_rules_with_evidence_and_undo_removes_exactly_those(studio):
    _video("v1", redrawn=4, pictures=10, drafts=4, channel="chan123456")
    _spend("v1", "script", "text", 0.30, n=4)
    _spend("v1", "images", "image", 0.07, n=12)
    r = cr.review("v1")
    plan = r["fix"]["plan"]
    assert r["fix"]["can_apply"] and {x["area"] for x in plan} == {"visuals", "length"}
    assert "4 of 10 pictures redrawn" in plan[0]["evidence"]
    pre = len(playbook.load("chan123456")["lessons"])
    rec = cr.apply("v1")
    lessons = playbook.load("chan123456")["lessons"]
    assert len(lessons) == pre + 2 and all(x["source"] == "fix" and x.get("pinned") for x in lessons[-2:])
    assert "Draw each picture right the first time" in playbook.for_prompt("chan123456")     # every AI step now reads it
    assert storage.load("v1")["cost_fix"]["rules"] == rec["rules"] and not cr.review("v1")["fix"]["can_apply"]
    try:
        cr.apply("v1")
        raise AssertionError("applying twice must be refused")
    except ValueError:
        pass
    cr.undo("v1")
    assert len(playbook.load("chan123456")["lessons"]) == pre and "cost_fix" not in storage.load("v1")


def test_a_video_with_nothing_wasted_has_nothing_to_fix(studio):
    _video("clean", redrawn=0, pictures=10, drafts=1)
    _spend("clean", "images", "image", 0.07, n=12)
    assert cr.review("clean")["fix"]["plan"] == []
    try:
        cr.apply("clean")
        raise AssertionError("nothing to fix")
    except ValueError:
        pass


def test_a_long_videos_parts_are_added_to_it_and_the_totals_are_honest(studio):
    storage.create_project("main", {"stage": "done", "topic": "main", "settings": {}, "final": {"duration": 0, "video": "x.mp4"},
                                    "series": {"parts": [{"slug": "main-part-1"}, {"slug": "main-part-2"}]}})
    for i in (1, 2):
        storage.create_project(f"main-part-{i}", {"stage": "done", "topic": "p", "settings": {}, "part_of": {"id": "main"},
                                                  "final": {"duration": 300, "video": "x.mp4"}})
        _spend(f"main-part-{i}", "images", "image", 0.5)
    _spend("main", "script", "text", 1.0)
    _video("solo", minutes=4.0)
    _spend("solo", "script", "text", 2.0)
    _spend("gone-video", "script", "text", 0.7)                 # a deleted video's spend still counts, shown apart
    _spend("other", "ideas", "text", 0.2)
    _spend("bhim:chat1", "BHIM", "text", 0.3)
    assert cr.brief(storage.load("main")) == {"usd": 2.0, "calls": 3, "minutes": 10.0, "per_minute": 0.2}
    o = cr.overview()
    assert o["videos_usd"] == 4.0 and o["videos"] == 2 and o["finished"] == 2
    assert o["other_usd"] == 1.2 and o["deleted_videos_usd"] == 0.7        # other = ideas + chats + the deleted video
    assert o["per_finished_video"] == 2.0 and o["per_finished_minute"] == round(4.0 / 14.0, 3)


def test_the_publish_page_and_the_api_carry_the_costs(studio):
    import app.main as m
    _video("v1", redrawn=4, pictures=10, drafts=3)
    storage.update("v1", lambda x: x.update(stage="review", final={"duration": 120, "video": "x.mp4", "youtube": {"title": "T"}}))
    _spend("v1", "script", "text", 0.30, n=3)
    with TestClient(m.app, base_url="http://127.0.0.1:8000") as c:
        pub = c.get("/api/publish").json()
        item = next(x for x in pub["almost"] if x["slug"] == "v1")
        assert item["cost"]["usd"] == 0.9 and pub["cost_total"]["videos_usd"] == 0.9
        rv = c.get("/api/projects/v1/cost-review").json()
        assert rv["usd"] == 0.9 and rv["fix"]["can_apply"]
        assert c.post("/api/projects/v1/cost-review/fix").json()["fix"]["applied"]["rules"]
        assert c.post("/api/projects/v1/cost-review/fix").status_code == 409
        assert not c.post("/api/projects/v1/cost-review/undo").json()["fix"]["applied"]
        assert c.post("/api/projects/v1/cost-review/undo").status_code == 409
        assert c.get("/api/projects/nope/cost-review").status_code == 404
