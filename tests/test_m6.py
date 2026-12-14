"""M6: the content calendar, other channels over time, and the advisor that cites stored records. YouTube and the AI
are faked."""
import datetime
import json

import pytest

from app.ai import llm
from app.intelligence import advisor, evaluate, graph, planner, retrieval
from app.studio import guidelines, ideas, storage, youtube
from test_pe31 import web  # noqa: F401 - a pytest fixture
# ruff: noqa: F811

TODAY = datetime.date(2026, 12, 14)


@pytest.fixture
def cal(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(planner, "DIR", tmp_path / "_cal")
    return planner


# ------------------------------------------------------------------ T30

def test_the_plan_is_added_changed_and_removed(cal, web):
    assert web.post("/api/calendar", json={"date": "tomorrow", "title": "x"}).status_code == 422
    assert web.post("/api/calendar", json={"date": "2027-01-05", "title": "  "}).status_code == 422
    assert web.post("/api/calendar", json={"title": "no date"}).status_code == 422
    e = web.post("/api/calendar", json={"date": "2027-01-05", "title": "कुआँ"}).json()["entries"][0]
    got = web.patch(f"/api/calendar/{e['id']}", json={"date": "2027-02-01", "note": "moved"}).json()["entries"][0]
    assert got["date"] == "2027-02-01" and got["title"] == "कुआँ" and got["note"] == "moved" and got["status"] == "planned"
    assert web.patch(f"/api/calendar/{e['id']}", json={"slug": "nope"}).status_code == 422
    assert web.patch("/api/calendar/zzz", json={"title": "y"}).status_code == 404
    assert web.delete(f"/api/calendar/{e['id']}").json()["entries"] == [] and web.delete(f"/api/calendar/{e['id']}").status_code == 404


def test_the_status_follows_the_linked_video(cal):
    storage.create_project("vid", {"topic": "v", "settings": {}})
    e = planner.add(None, {"date": "2026-12-20", "title": "a", "slug": "vid"})
    planner.add(None, {"date": "2026-12-01", "title": "missed"})
    status = lambda: {x["title"]: x["status"] for x in planner.view(None, TODAY)}
    assert status() == {"missed": "late", "a": "making"}
    storage.update("vid", lambda d: d.__setitem__("stage", "done"))
    assert status()["a"] == "ready"
    storage.update("vid", lambda d: d.__setitem__("youtube_id", "y"))
    planner.update(None, e["id"], {"date": "2026-12-02"})
    assert status()["a"] == "published"                        # published is never "late"


def test_suggestions_take_the_best_found_stories_on_free_dates_once(cal, monkeypatch):
    found = [{"id": "1", "title_hi": "कमज़ोर", "genre": "horror", "crowding": {"level": "crowded"}},
             {"id": "2", "title_hi": "मज़बूत", "genre": "horror", "crowding": {"level": "open"}}]
    monkeypatch.setattr(ideas, "load", lambda cid: {"ideas": found})
    planner.add(None, {"date": "2026-12-21", "title": "taken"})
    got = planner.suggest(None, today=TODAY)
    assert [(x["title"], x["date"]) for x in got] == [("मज़बूत", "2026-12-22"), ("कमज़ोर", "2026-12-29")]
    assert planner.suggest(None, today=TODAY) == []
    planner.update(None, got[0]["id"], {"title": "your own wording"})
    assert planner.suggest(None, today=TODAY) == []             # still the same story


# ------------------------------------------------------------------ T31

def channel_api(monkeypatch, tmp_path, subs, fail=()):
    monkeypatch.setattr(youtube, "DIR", tmp_path / "_yt")
    asked = []

    def get(url, **params):
        asked.append(params.get("forHandle"))
        h = params.get("forHandle")
        if h in fail:
            raise RuntimeError("YouTube API 403")
        return {"items": [{"snippet": {"title": h}, "contentDetails": {"relatedPlaylists": {"uploads": "U"}},
                           "statistics": {"subscriberCount": str(subs[0]), "viewCount": "900", "videoCount": "3"}}]}
    monkeypatch.setattr(youtube, "_get", get)
    monkeypatch.setattr(youtube, "_videos", lambda uploads, limit=25: [
        {"id": "v1", "title": "t", "published": datetime.date.today().isoformat(), "duration": 100, "short": False, "views": 50, "thumb": ""}])
    return asked


def test_watched_channels_are_asked_once_and_their_change_is_shown(studio, monkeypatch, tmp_path):
    subs = [1000]
    asked = channel_api(monkeypatch, tmp_path, subs)
    youtube.set_competitors(["@one"])
    youtube._market()
    youtube._market()
    assert asked == ["@one"]                                    # still fresh: no quota spent again
    saved = youtube._read(youtube._comp_name())
    saved["history"]["@one"][0]["date"] = (datetime.date.today() - datetime.timedelta(days=20)).isoformat()
    saved["fetched_at"] = 0
    youtube._write(youtube._comp_name(), saved)
    subs[0] = 1100
    youtube._market()
    got = youtube.competitor_tracking()[0]
    assert got["subs"] == 1100 and got["change"]["subs"] == 100 and got["uploads_28d"] == 1
    youtube.set_competitors(["@one", "@two"])                   # editing the list keeps what was recorded
    assert len(youtube._read(youtube._comp_name())["history"]["@one"]) == 2
    youtube._market()
    assert asked[-2:] == ["@one", "@two"]


def test_one_unreadable_channel_does_not_lose_the_others(studio, monkeypatch, tmp_path):
    channel_api(monkeypatch, tmp_path, [5], fail=("@bad",))
    youtube.set_competitors(["@good", "@bad"])
    missing: list = []
    token = youtube._missing.set(missing)
    try:
        assert [x["channel"] for x in youtube._market()] == ["@good"]
    finally:
        youtube._missing.reset(token)
    assert "@bad" in missing[0]["error"] and youtube._read(youtube._comp_name())["fetched_at"] == 0


# ------------------------------------------------------------------ T32

DOCS = [{"id": "genre:horror", "kind": "genre figures", "title": "horror genre results", "text": "6 videos, average 52% watched", "source": "counted"},
        {"id": "video:well", "kind": "your video", "title": "the old well", "text": "9 minutes, 2000 views", "source": "records", "links": ["genre:horror"]},
        {"id": "lesson:a", "kind": "channel lesson", "title": "hook", "text": "open on the sound", "source": "post-mortem: the old well"}]


@pytest.fixture
def said(monkeypatch):
    calls = []
    monkeypatch.setattr(retrieval, "documents", lambda cid=None: DOCS)

    def reply(system, user, schema, effort="high", max_tokens=0):
        calls.append(json.loads(user))
        return {"points": [{"text": "horror has held viewers", "cites": ["genre:horror"]}, {"text": "made up", "cites": ["video:invented"]},
                           {"text": "no source", "cites": []}], "not_in_records": "nothing about revenue"}
    monkeypatch.setattr(llm, "_json", reply)
    return calls


def test_linked_records_come_along_with_what_was_found(studio):
    g = graph.build(DOCS)
    assert ("video:well", "genre:horror", "about") in g["edges"] and ("lesson:a", "video:well", "learned from") in g["edges"]
    assert [n["id"] for n in graph.neighbours(g, ["video:well"])] == ["genre:horror", "lesson:a"]


def test_only_points_that_cite_a_given_record_are_shown(studio, said, web):
    got = web.post("/api/strategy/ask", json={"question": "how has horror done?"}).json()
    assert [p["text"] for p in got["points"]] == ["horror has held viewers"] and got["dropped"] == 2
    assert got["points"][0]["sources"][0]["source"] == "counted" and got["not_in_records"] == "nothing about revenue"
    assert {r["id"] for r in said[0]["records"]} == {"genre:horror", "video:well"}       # the genre came through the graph


def test_nothing_stored_means_no_paid_call(studio, said, web):
    got = web.post("/api/strategy/ask", json={"question": "zebra spaceships?"}).json()
    assert said == [] and got["asked_ai"] is False and got["points"] == []
    assert web.post("/api/strategy/ask", json={"question": "a"}).status_code == 422


def test_the_earlier_question_keeps_a_follow_up_on_its_subject(studio, said):
    advisor.ask("and how long should it be?", earlier="how has horror done?")
    assert said[0]["previous_question"] == "how has horror done?" and said[0]["records"]


def test_the_advisor_has_its_instruction_and_evaluation_case(studio):
    assert guidelines.get("strategy.advisor") == advisor.SYSTEM and evaluate.EXERCISES["strategy.advisor"] == "advisor"
    case = json.loads((evaluate.DIR / "advisor.json").read_text(encoding="utf-8"))
    assert evaluate.problems("advisor", case["answer"], case["case"]) == []
    bad = {"points": [{"text": "guaranteed to go viral", "cites": ["x"]}], "not_in_records": ""}
    assert len(evaluate.problems("advisor", bad, case["case"])) == 3
