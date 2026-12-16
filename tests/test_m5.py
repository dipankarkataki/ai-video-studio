"""M5: prediction against outcome, evidence-backed instruction changes, knowledge search and the gated ranking model.
Every AI call, YouTube figure and database is faked."""
import json
import random

import pytest

from app import db
from app.ai import llm
from app.intelligence import amendments, calibration, evaluate, models, retrieval
from app.pipeline import script as script_step
from app.studio import growth, guidelines, storage, youtube
from test_pe31 import web  # noqa: F401 - a pytest fixture
# ruff: noqa: F811

CASES = json.loads((evaluate.DIR / "retrieval" / "cases.json").read_text(encoding="utf-8"))


def channel(monkeypatch, misses, predicted=50.0):
    """Linked videos whose measured share watched is the prediction plus each miss."""
    videos = []
    for i, miss in enumerate(misses):
        slug = f"v{i:03d}"
        storage.create_project(slug, {"topic": slug, "stage": "done", "settings": {"genre": "horror"}})
        storage.update(slug, lambda d, i=i: d.update(youtube_id=f"y{i}", prediction={"avg_view_percent": predicted, "frozen": True},
                                                     final={"duration": 300, "video": "publish/v.mp4"}))
        videos.append({"id": f"y{i}", "published": f"2026-01-{i % 27 + 1:02d}", "a": {"avg_pct": predicted + miss}})
    monkeypatch.setattr(youtube, "data", lambda: {"videos": videos})


# ------------------------------------------------------------------ T26

def test_too_few_videos_show_the_error_but_correct_nothing(studio, monkeypatch):
    channel(monkeypatch, [-10] * (calibration.EARLY - 1))
    got = calibration.report()
    assert got["videos"] == 2 and got["error"] == 10 and got["shift"] is None and got["state"] == "not enough videos"
    assert calibration.correct(50, got) is None and calibration.raise_concern(got) is False


def test_a_steady_miss_is_corrected_shown_with_its_sample_and_raised(studio, monkeypatch, web):
    channel(monkeypatch, [-10, -12, -8, -10, -11, -9, -10, -10, -12, -8])
    got = web.get("/api/calibration").json()
    assert got["videos"] == 10 and got["shift"] == -10 and got["corrected_error"] < got["error"]
    assert calibration.correct(45, got) == 35 and got["genres"][0]["videos"] == 10
    web.get("/api/calibration")
    concerns = guidelines.detail("script.reviewer")["concerns"]
    assert len(concerns) == 1 and concerns[0]["count"] == 1 and "higher" in concerns[0]["concern"] and "10 videos" in concerns[0]["evidence"]
    assert guidelines.version("script.reviewer") == 0                    # noted, not changed
    assert storage.load("v000")["prediction"]["avg_view_percent"] == 50  # what was predicted stays


def test_a_few_videos_give_an_early_estimate_that_is_not_raised_yet(studio, monkeypatch):
    channel(monkeypatch, [-27, -15, -14])
    got = calibration.report()
    assert got["state"] == "early estimate" and got["shift"] == -15 and calibration.correct(54, got) == 39
    assert calibration.raise_concern(got) is False and growth.report_card()["prediction_bias"] == -18.7
    text = script_step._calibration({"settings": {}})
    assert "15 points too high" in text and "stricter" in text and "corrects that number itself" in text


def test_videos_hardly_anyone_saw_do_not_count_and_a_new_channel_borrows(studio, monkeypatch):
    channel(monkeypatch, [-10, -10, -10, -40])
    seen = youtube.data()["videos"]
    for v, views in zip(seen, (600, 90, 75, 3)):
        v["a"]["views"] = views
    for i in range(4):
        storage.update(f"v{i:03d}", lambda d: d["settings"].__setitem__("channel_id", "old"))
    got = calibration.report("new")
    assert got["videos"] == 3 and got["all_channels"] and got["shift"] == -10


def test_the_checker_is_told_to_flag_what_loses_viewers():
    assert "ALSO FLAG WHAT LOSES VIEWERS" in llm.REVIEW_SYSTEM and "overall score is below 75" in llm.REVIEW_SYSTEM


def test_a_correction_that_would_not_help_is_not_offered(studio, monkeypatch):
    channel(monkeypatch, [-20, 20, -18, 18, -22, 22, -20, 20, -19, 19])
    got = calibration.report()
    assert got["state"] == "a correction would not help" and got["shift"] is None


# ------------------------------------------------------------------ T27

GID = "youtube.titles"
NEW = "Write five Hindi titles under {max_chars} characters. Name the place in each one."


@pytest.fixture
def asked(monkeypatch):
    seen = []

    def titles(script):
        text = guidelines.get(GID)
        seen.append(text)
        return [{"title_hi": "कुआँ" if text == NEW else "x" * 200, "why": "w", "style": "s"}]
    monkeypatch.setattr(llm, "title_ideas", titles)
    monkeypatch.setattr(evaluate, "problems", lambda kind, answer, case: [] if len(answer["titles"][0]["title_hi"]) < 100 else ["too long"])
    return seen


def test_a_proposal_changes_nothing_until_approved_and_is_tried_before_and_after(studio, asked, web):
    old = guidelines.get(GID)
    url = f"/api/guidelines/{GID}/proposals"
    assert web.post(url, json={"text": NEW, "why": " "}).status_code == 422
    assert web.post(url, json={"text": old, "why": "same"}).status_code == 422
    p = web.post(url, json={"text": NEW, "why": "place names did better", "evidence": "3 videos"}).json()["proposals"][0]
    assert guidelines.get(GID) == old and asked == [] and p["testable"]
    tried = web.post(f"{url}/{p['id']}/test").json()["proposals"][0]["results"]
    assert asked == [old, NEW] and tried["before"] == ["too long"] and tried["after"] == []
    assert guidelines.get(GID) == old and guidelines.version(GID) == 0
    got = web.post(f"{url}/{p['id']}/approve").json()
    assert guidelines.get(GID) == NEW and got["version"] == 1 and got["proposals"] == []
    assert "1 before, 0 after" in got["history"][0]["evidence"]
    assert web.post(f"{url}/{p['id']}/approve").status_code == 404


def test_a_proposal_written_for_an_older_text_is_refused(studio, web):
    p = amendments.propose(GID, NEW, "why")
    guidelines.set_text(GID, NEW + " Keep it calm.")
    assert web.post(f"/api/guidelines/{GID}/proposals/{p['id']}/approve").status_code == 409
    assert web.delete(f"/api/guidelines/{GID}/proposals/{p['id']}").json()["proposals"] == []
    assert guidelines.get(GID) == NEW + " Keep it calm."


def test_a_hard_rule_still_needs_its_confirmation_and_an_untested_kind_says_so(studio, web):
    gid = "safety.untrusted_text"
    p = amendments.propose(gid, guidelines.get(gid) + " Also file names.", "why")
    assert not p["testable"] and web.post(f"/api/guidelines/{gid}/proposals/{p['id']}/test").status_code == 422
    assert web.post(f"/api/guidelines/{gid}/proposals/{p['id']}/approve").status_code == 403
    assert web.post(f"/api/guidelines/{gid}/proposals/{p['id']}/approve", json={"confirm": True}).status_code == 200


def test_other_changes_to_the_record_keep_the_proposals(studio):
    amendments.propose(GID, NEW, "why")
    guidelines.add_concern(GID, "Titles rarely name the place they are about")
    guidelines.set_text(GID, NEW + " Keep it calm.")
    assert len(guidelines.proposals(GID)) == 1


# ------------------------------------------------------------------ T28

def test_search_finds_the_wanted_item_far_more_often_than_no_search(studio, monkeypatch):
    monkeypatch.setattr(db, "enabled", lambda: False)
    docs = CASES["documents"]
    hit = sum(q["want"] in [i["id"] for i in retrieval.search(q["q"], 3, docs=docs)["items"]] for q in CASES["queries"])
    baseline = sum(q["want"] in [d["id"] for d in docs[:3]] for q in CASES["queries"])
    assert hit == len(CASES["queries"]) and baseline <= 3
    assert retrieval.search("zebra spaceship", docs=docs)["items"] == [] and retrieval.search("the and of", docs=docs)["items"] == []


def test_the_database_search_is_used_when_on_and_a_failure_falls_back(studio, monkeypatch, web):
    docs = CASES["documents"]
    ran = []
    monkeypatch.setattr(db, "enabled", lambda: True)
    monkeypatch.setattr(db, "query", lambda sql, params: ran.append((sql, params)) or [{"i": 1, "score": 0.5}])
    got = retrieval.search("chapters in a video", docs=docs)
    assert got["how"] == "postgres" and got["items"][0]["id"] == "guide:chapters" and ran[0][1][2] == "chapters | video"

    def broken(sql, params):
        raise RuntimeError("connection lost")
    monkeypatch.setattr(db, "query", broken)
    got = retrieval.search("how should chapters be written", docs=docs)
    assert got["how"] == "code" and got["items"][0]["id"] == "guide:chapters"
    assert web.get("/api/knowledge/search", params={"q": "chapters"}).json()["items"][0]["source"].startswith("https://")


def test_your_own_records_can_be_found_with_their_source(studio, monkeypatch):
    monkeypatch.setattr(db, "enabled", lambda: False)
    from app.studio import playbook
    playbook.add(None, "hook", "Open on the strangest sound", "post-mortem of the well video")
    got = retrieval.search("strangest sound")["items"][0]
    assert got["kind"] == "channel lesson" and got["source"] == "post-mortem of the well video"


# ------------------------------------------------------------------ T29 (made-up figures, only to test the maths)

def made_up(n, signal):
    r = random.Random(7)
    rows = []
    for i in range(n):
        genre, minutes = r.choice(["horror", "history"]), r.uniform(3, 15)
        real = (60 if genre == "horror" else 40) - minutes if signal else 45
        rows.append({"genre": genre, "minutes": minutes, "predicted": 50.0, "real": real + r.gauss(0, 2 if signal else 8), "published": f"{i:05d}"})
    return rows


def test_the_model_stays_off_under_a_hundred_linked_videos():
    got = models.build(made_up(models.MINIMUM - 1, True))
    assert got == {"active": False, "videos": 99, "needed": 100, "reason": "needs 100 linked videos, has 99"}


def test_it_is_used_only_when_it_beats_the_usual_figure_on_newer_videos():
    got = models.build(made_up(150, True))
    assert got["active"] and got["tested_on"] == 30 and got["error"] < got["baseline_error"] * 0.9
    assert [g["genre"] for g in got["genres"]] == ["horror", "history"]
    assert all(3 <= x["minutes"] <= 15 for g in got["genres"] for x in g["lengths"])
    noise = models.build(made_up(150, False))
    assert not noise["active"] and "does not beat" in noise["reason"] and "genres" not in noise


def test_the_newest_videos_are_kept_for_the_test():
    rows = made_up(150, False)
    for row in rows[-30:]:          # something only the newest videos show: a model that had seen them would look good
        row.update(genre="news", real=90.0)
    assert not models.build(rows)["active"]
