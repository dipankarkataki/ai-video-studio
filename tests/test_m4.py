"""M4: fuller YouTube figures, repeatable sync with retry, video autopsy, command centre line, packaging lab, series
ideas and dated official guidance. YouTube and the picture model are faked."""
import datetime

import pytest

from app.ai import llm
from app.api import approvals
from app.intelligence import autopsy, knowledge, packaging
from app.studio import monitor, storage, warehouse, youtube
from conftest import IMAGE_CALLS, fake_youtube
from test_pe31 import web  # noqa: F401 - a pytest fixture
from test_pe51 import voiced  # noqa: F401 - a pytest fixture
# ruff: noqa: F811


@pytest.fixture
def yt(studio, monkeypatch, tmp_path):
    """A faked channel: two videos, every report answered and counted."""
    asked = []
    monkeypatch.setattr(youtube, "DIR", tmp_path / "_yt")
    monkeypatch.setattr(youtube, "channel_info", lambda: {"id": "UC1", "uploads": "UU1"})
    monkeypatch.setattr(youtube, "_videos", lambda uploads, limit=200, own=False: [
        {"id": v, "title": v, "published": datetime.date.today().isoformat(), "duration": 100, "short": False} for v in ("aaa", "bbb")])
    monkeypatch.setattr(youtube, "_reach", lambda old: {})
    monkeypatch.setattr(youtube, "competitors", lambda: [])

    def report(metrics, dimensions="", start="", end=None, filters="", sort="", max_results=0):
        asked.append((metrics, dimensions, filters))
        if dimensions == "video":
            return [{"video": v, "views": 1000, "estimatedMinutesWatched": 10, "averageViewDuration": 30, "averageViewPercentage": 41,
                     "likes": 1, "subscribersGained": 9, "subscribersLost": 2, "shares": 0, "comments": 0} for v in ("aaa", "bbb")]
        if dimensions == "insightTrafficSourceType" and filters:
            return [{"insightTrafficSourceType": "YT_SEARCH", "views": 700}, {"insightTrafficSourceType": "SUBSCRIBER", "views": 300}]
        if dimensions == "subscribedStatus":
            return [{"subscribedStatus": "SUBSCRIBED", "views": 250}, {"subscribedStatus": "UNSUBSCRIBED", "views": 750}]
        return []
    monkeypatch.setattr(youtube, "_report", report)
    return asked


def per_video(asked):
    return [a for a in asked if a[2].startswith("video==") and a[1] in ("insightTrafficSourceType", "subscribedStatus")]


# ------------------------------------------------------------------ T19, T20

def test_the_fuller_figures_are_collected_with_their_definitions(yt):
    data = youtube.sync()
    v = data["videos"][0]
    assert v["a"]["subs_lost"] == 2 and v["traffic"] == [["YT_SEARCH", 700], ["SUBSCRIBER", 300]]
    assert v["subscribed"] == {"SUBSCRIBED": 250, "UNSUBSCRIBED": 750} and set(youtube.DEFINITIONS) == {"subs_lost", "traffic", "subscribed"}


def test_a_repeat_sync_asks_nothing_again_and_changes_nothing(yt):
    first = youtube.sync()
    n = len(per_video(yt))
    second = youtube.sync()
    assert n == 4 and len(per_video(yt)) == n
    assert [(v["traffic"], v["subscribed"], v["extra_at"]) for v in second["videos"]] == \
        [(v["traffic"], v["subscribed"], v["extra_at"]) for v in first["videos"]]


def test_a_report_youtube_will_not_give_is_left_out_not_invented(yt, monkeypatch):
    real = youtube._report

    def refuses(metrics, dimensions="", start="", end=None, filters="", sort="", max_results=0):
        if dimensions == "subscribedStatus":
            raise RuntimeError("YouTube API 403: not allowed")
        return real(metrics, dimensions, start, end, filters, sort, max_results)
    monkeypatch.setattr(youtube, "_report", refuses)
    data = youtube.sync()
    assert "subscribed" not in data["videos"][0] and data["videos"][0]["traffic"]
    assert any("subscribed" in p["report"] for p in data["problems"])


def test_a_passing_failure_is_retried_and_others_are_not(monkeypatch):
    waits, answers = [], []

    class Reply:
        def __init__(self, code):
            self.status_code, self.text = code, "x"

        def json(self):
            return {"error": {"message": "busy"}} if self.status_code != 200 else {"ok": True}
    monkeypatch.setattr(youtube, "_access", lambda cid=None: "t")
    monkeypatch.setattr(youtube.time, "sleep", waits.append)
    monkeypatch.setattr(youtube.requests, "get", lambda *a, **k: Reply(answers.pop(0)))
    answers[:] = [503, 429, 200]
    assert youtube._get("u") == {"ok": True} and waits == [1.0, 4.0]
    waits.clear()
    answers[:] = [503, 503, 503]
    with pytest.raises(RuntimeError, match="503"):
        youtube._get("u")
    assert waits == [1.0, 4.0]
    waits.clear()
    answers[:] = [403]
    with pytest.raises(RuntimeError, match="403"):
        youtube._get("u")
    assert waits == []


def test_the_database_copy_is_additive_and_repeatable(yt, monkeypatch):
    youtube.sync()
    ran = []
    monkeypatch.setattr(warehouse.db, "enabled", lambda: True)
    monkeypatch.setattr(warehouse.db, "executemany", lambda sql, rows: ran.append((sql, rows)) or len(rows))
    monkeypatch.setattr(youtube, "connected", lambda: True)
    monkeypatch.setattr(warehouse, "_scene_retention", lambda *a: None)
    warehouse.ingest_channel()
    lost = next(rows for sql, rows in ran if "subs_lost" in sql)
    sources = next((sql, rows) for sql, rows in ran if "yt_video_sources" in sql)
    assert lost[0][0] == 2 and "ON CONFLICT (video_id, day, kind, name) DO UPDATE" in sources[0] and len(sources[1]) == 8
    migration = (warehouse.db.MIGRATIONS / "006_youtube_more.sql").read_text()
    assert "IF NOT EXISTS" in migration and "DROP" not in migration.upper()


# ------------------------------------------------------------------ T21

def data(monkeypatch, videos):
    monkeypatch.setattr(youtube, "data", lambda: {"videos": videos, "synced_at": 1})


def video(vid, pct, views=1000, **kw):
    return {"id": vid, "title": vid, "published": "2026-12-01", "short": False, "duration": 100, "a": {"avg_pct": pct, "views": views, "subs": 5}, **kw}


def test_every_claim_carries_its_number_and_comparison(studio, monkeypatch):
    data(monkeypatch, [video("me", 60, reach={"ctr": 0.02}), video("a", 40, reach={"ctr": 0.05}), video("b", 41, reach={"ctr": 0.05}),
                       video("c", 42, reach={"ctr": 0.05}), {**video("s", 99), "short": True}])
    got = {c["key"]: c for c in autopsy.build("me")["claims"]}
    assert got["avg_pct"] == {"key": "avg_pct", "label": "Average watched", "value": 60, "unit": "%", "usual": 41, "compared_with": 3,
                              "verdict": "above your usual"}                       # the Short is not compared with
    assert got["ctr"]["verdict"] == "below your usual" and got["ctr"]["value"] == 2.0
    assert got["views"]["verdict"] == "about your usual"
    assert got["new_viewers"]["value"] is None and got["new_viewers"]["verdict"] == "not available"
    with pytest.raises(KeyError):
        autopsy.build("nope")


def test_too_few_videos_means_no_comparison(studio, monkeypatch, web):
    data(monkeypatch, [video("me", 60, traffic=[["YT_SEARCH", 3], ["EXT_URL", 1]]), video("a", 40), video("b", 41)])
    got = autopsy.build("me")
    assert {c["key"]: c["verdict"] for c in got["claims"]}["avg_pct"] == "too few videos to compare"
    assert got["traffic"][0] == {"source": "YT_SEARCH", "views": 3, "share": 75.0} and got["drops"] == [] and got["slug"] is None
    assert web.get("/api/autopsy/me").status_code == 200 and web.get("/api/autopsy/zzz").status_code == 404


# ------------------------------------------------------------------ T22

def test_the_command_centre_line_shows_real_figures_and_their_age(studio, monkeypatch, web):
    import time
    storage.create_project("p", {"topic": "p", "stage": "done", "settings": {}})
    monkeypatch.setattr(youtube, "data", lambda: {"synced_at": time.time() - 7200, "videos": [], "problems": [{}],
                                                  "daily": [{"views": 10, "subscribersGained": 1}, {"views": 5, "subscribersGained": 0}]})
    got = web.get("/api/monitor").json()["channel"]
    assert got["age_hours"] == 2.0 and got["views_28d"] == 15 and got["subs_28d"] == 1 and got["problems"] == 1 and got["ready_to_upload"] == 1
    monkeypatch.setattr(youtube, "data", dict)
    empty = monitor.overview()["channel"]
    assert empty["synced_at"] is None and empty["views_28d"] is None


# ------------------------------------------------------------------ T23, T24

CONCEPTS = [{"prompt_en": f"a well, idea {i}", "text_hi": "कुआँ", "why": "w"} for i in (1, 2, 3)]


@pytest.fixture
def finished(studio, voiced, monkeypatch):
    monkeypatch.setattr(llm, "youtube_metadata", lambda *a, **k: {**fake_youtube(*a), "thumbnail_concepts": CONCEPTS,
                                                                  "next_videos": ["part two"], "call_to_action_hi": "बताइए",
                                                                  "shorts_ideas": ["the voice"]})
    for step in (approvals.approve_voice, approvals.approve_test_image, approvals.approve_images):
        step(voiced)
        studio.wait(voiced)
    if storage.load(voiced)["stage"] != "review":
        approvals.use_stills(voiced)
        studio.wait(voiced)
    approvals.approve_final(voiced)
    studio.wait(voiced)
    return voiced


def test_concepts_are_drawn_only_when_you_ask_and_nothing_is_lost(studio, finished, web):
    url = f"/api/projects/{finished}/packaging"
    before = len(IMAGE_CALLS)
    got = web.get(url).json()
    assert [c["n"] for c in got["concepts"]] == [1, 2, 3] and not any(c["image"] for c in got["concepts"]) and len(IMAGE_CALLS) == before
    assert web.post(f"{url}/1/use").status_code == 409 and web.post(f"{url}/9/draw").status_code == 404
    assert web.post(f"{url}/2/draw").status_code == 200
    studio.wait(finished)
    per = len(IMAGE_CALLS) - before                     # the fake never reads the lettering back right, so it retries
    assert per and "idea 2" in IMAGE_CALLS[-1]["prompt"]
    thumb = storage.project_dir(finished) / "publish" / "thumbnail-title.jpg"
    old = thumb.read_bytes()
    drawn = storage.project_dir(finished) / "publish" / "thumbnail-concept-2.jpg"
    from PIL import Image
    Image.new("RGB", (1280, 720), (1, 200, 3)).save(drawn)                # stands for the earlier paid drawing
    first = drawn.read_bytes()
    assert web.post(f"{url}/2/draw").status_code == 200
    studio.wait(finished)
    assert drawn.read_bytes() != first and any(f.read_bytes() == first for f in (storage.project_dir(finished) / "takes" / "publish").glob("thumbnail-concept-2-*.jpg"))
    assert web.post(f"{url}/2/use").status_code == 200
    assert thumb.read_bytes() == (storage.project_dir(finished) / "publish" / "thumbnail-concept-2.jpg").read_bytes() != old
    assert any(f.read_bytes() == old for f in (storage.project_dir(finished) / "takes" / "publish").glob("thumbnail-title-*.jpg"))
    history = web.get(url).json()["history"]
    assert history[-1]["why"] == "concept 2 put in use" and history[-1]["ctr"] is None and len(IMAGE_CALLS) == before + 2 * per


def test_the_figures_of_the_time_go_with_each_version(studio, finished, monkeypatch):
    storage.update(finished, lambda d: d.__setitem__("youtube_id", "me"))
    monkeypatch.setattr(youtube, "data", lambda: {"videos": [video("me", 50, views=321, reach={"ctr": 0.043})]})
    packaging.note(finished, "now")
    packaging.note(finished, "again, nothing changed")
    history = packaging.view(storage.load(finished))["history"]
    assert len(history) == 1 and history[0]["views"] == 321 and history[0]["ctr"] == 4.3


def test_the_kit_call_asks_for_concepts_and_series_ideas():
    props = llm.YOUTUBE_SCHEMA["properties"]
    for key in ("thumbnail_concepts", "next_videos", "call_to_action_hi", "shorts_ideas"):
        assert key in props and key in llm.YOUTUBE_SCHEMA["required"]


# ------------------------------------------------------------------ T25

def test_official_guidance_has_its_source_and_day_and_says_when_it_is_old(web):
    for item in knowledge.guidance(datetime.date(2026, 12, 14)):
        assert item["url"].startswith("https://support.google.com/youtube/answer/") and item["points"] and not item["due"]
        assert datetime.date.fromisoformat(item["checked"])
    assert all(i["due"] for i in knowledge.guidance(datetime.date(2027, 4, 1)))
    got = web.get("/api/guidance").json()
    assert len(got["items"]) == 6 and got["review_days"] == 90
