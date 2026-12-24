"""Bounded learning inputs, explicitly authorized metadata changes and time-stamped measurements."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.core import costs
from app.db.autonomy import AutonomyStore
from app.intelligence import horizons, ingestion
from app.studio import autonomy, growth, paid_steps, prefs, storage, uploader, youtube


def test_comments_sync_samples_public_videos_without_authors(studio, tmp_path, monkeypatch):
    prefs.save({"YOUTUBE_COMMENT_MINING": True})
    store = AutonomyStore(tmp_path / "phase2.db")
    monkeypatch.setattr(ingestion, "AutonomyStore", lambda: store)
    monkeypatch.setattr(youtube, "channel_info", lambda: {"id": "channel", "uploads": "playlist"})
    monkeypatch.setattr(youtube, "_videos", lambda *a, **k: [
        {"id": vid, "privacy": privacy, "published": "2026-01-01", "title": vid}
        for vid, privacy in (("disabled", "public"), ("owned", "public"), ("draft", "private"))])
    monkeypatch.setattr(youtube, "_report", lambda *a, **k: [])
    monkeypatch.setattr(youtube, "_reach", lambda old: {})
    asked = []

    def get(url, **params):
        asked.append(params["videoId"])
        assert url.endswith("/commentThreads") and params["maxResults"] == 20
        if params["videoId"] == "disabled":
            raise RuntimeError("YouTube API 403: commentsDisabled")
        return {"items": [{"snippet": {"topLevelComment": {"id": "message", "snippet": {
            "textDisplay": "Please cover owls? The intro is too slow.", "authorDisplayName": "unused", "likeCount": 2}}}}]}

    monkeypatch.setattr(youtube, "_get", get)
    videos = youtube.sync()["videos"]
    assert asked == ["disabled", "owned"]
    assert "comment_sample" not in videos[0] and "comment_sample" not in videos[2]
    assert "authorDisplayName" not in videos[1]["comment_sample"][0]
    assert growth.extract_comment_signals([]) == []
    signals = growth.extract_comment_signals(videos + videos)
    assert [(s["video_id"], s["kinds"]) for s in signals] == [("owned", ["topic_request", "pacing", "question"])]
    rows = store.list("ingestion_items", source="youtube_comment")
    assert len(rows) == 1 and rows[0]["metadata_json"]["signals"] == signals[0]["kinds"]
    youtube.sync()
    assert len(store.list("ingestion_items")) == 1


def test_packaging_updates_preserve_snippet_and_check_channel(studio, tmp_path, monkeypatch):
    with pytest.raises(RuntimeError, match="disabled"):
        uploader.update_video_metadata("own", "vid", title="New")
    prefs.save({"YOUTUBE_PACKAGING_EDITS": True})
    thumb = tmp_path / "cover.png"
    thumb.write_bytes(b"fake image for request")
    monkeypatch.setattr(youtube, "_access", lambda cid: cid)
    snippet = {"channelId": "own", "title": "Old", "description": "Context", "categoryId": "24",
               "tags": ["kept"], "defaultLanguage": "hi", "publishedAt": "kept read-only"}

    def get(url, **kwargs):
        assert url == uploader.VIDEO_URL and kwargs["params"]["id"] == "vid"
        return SimpleNamespace(status_code=200, json=lambda: {"items": [{"id": "vid", "snippet": snippet}]})

    monkeypatch.setattr(uploader.requests, "get", get)
    written = []

    def put(url, **kwargs):
        assert url == uploader.VIDEO_URL and kwargs["params"] == {"part": "snippet"}
        written.append(kwargs["json"])
        return SimpleNamespace(status_code=200, json=lambda: {"id": "vid"})

    def post(url, **kwargs):
        assert url == uploader.THUMB_URL and kwargs["data"] == thumb.read_bytes()
        assert kwargs["headers"]["Content-Type"] == "image/png"
        return SimpleNamespace(status_code=200, json=lambda: {"items": [{"url": "thumb"}]})

    monkeypatch.setattr(uploader.requests, "put", put)
    monkeypatch.setattr(uploader.requests, "post", post)
    assert uploader.update_video_metadata("own", "vid", title="New") == {"id": "vid"}
    assert written[0]["snippet"] == {k: v for k, v in (snippet | {"title": "New"}).items()
                                     if k not in ("channelId", "publishedAt")}
    assert uploader.set_video_thumbnail("own", "vid", thumb)["items"]
    with pytest.raises(ValueError, match="does not belong"):
        uploader.update_video_metadata("other", "vid", tags=[])
    with pytest.raises(ValueError, match="at least one"):
        uploader.update_video_metadata("own", "vid")
    with pytest.raises(ValueError, match="JPG or PNG"):
        uploader.set_video_thumbnail("own", "vid", tmp_path / "missing.png")


def test_ingestion_deduplicates_feed_items_and_scores_actual_age(studio, tmp_path, monkeypatch):
    now = datetime(2026, 1, 8, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(ingestion.time, "time", lambda: now)
    monkeypatch.setattr(ingestion.trends, "demand", lambda: {})
    monkeypatch.setattr(ingestion, "_fetch", lambda url: b"<rss><channel><item><guid>item</guid>"
                        b"<title>Owls</title><link>/story</link><description>Story</description>"
                        b"<pubDate>Thu, 01 Jan 2026 00:00:00 GMT</pubDate></item></channel></rss>"
                        if url.endswith("feed") else b"<!DOCTYPE rss><rss/>")
    store = AutonomyStore(tmp_path / "phase2.db")
    service = ingestion.IngestionService(store, ["https://example.org/feed", "https://example.org/bad"])
    assert service.public_sources() == 1
    assert service.public_sources() == 0
    row, = store.list("ingestion_items")
    assert (row["external_id"], row["url"], row["freshness_score"]) == ("item", "https://example.org/story", 0.5)
    assert ingestion.freshness_score(0, now) == 0
    assert ingestion.freshness_score(now + 60, now) == 1
    atom = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>id</id><title>News</title><link href="/news"/></entry></feed>'
    assert ingestion._feed_items("https://example.org", atom)[0]["url"] == "https://example.org/news"


def test_feed_refuses_non_https_or_private_dns(monkeypatch):
    monkeypatch.setattr(ingestion.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("127.0.0.1", 443))])
    with pytest.raises(ValueError, match="public HTTPS"):
        ingestion._fetch("http://example.org")
    with pytest.raises(ValueError, match="only to public"):
        ingestion._fetch("https://example.org")


def test_youtube_utc_timestamp_works_with_python_310_iso_parser(monkeypatch):
    class LegacyDatetime:
        @staticmethod
        def fromisoformat(value):
            if value.endswith("Z"):
                raise ValueError("trailing Z not supported")
            return datetime.fromisoformat(value)

    monkeypatch.setattr(ingestion, "datetime", LegacyDatetime)
    assert ingestion.timestamp("2026-01-01T00:00:00Z") == datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp()


def test_horizons_capture_once_only_in_window_and_run_guarded_review(studio, tmp_path, monkeypatch):
    tracker = horizons.HorizonTracker(AutonomyStore(tmp_path / "phase2.db"))
    published = datetime(2026, 1, 1, tzinfo=timezone.utc)
    start = published.timestamp()
    now = start + 169 * 3600
    storage.create_project("linked", {"topic": "Owls", "settings": {}})
    video = {"id": "v", "title": "Owls", "published_at": published.isoformat(), "privacy": "public",
             "views": 100, "duration": 30, "a": {"avg_pct": 24}, "retention": [[0, 1, 1], [1, 0.2, 1]]}
    old = {"channel": {"id": "c"}, "synced_at": now - 2 * 3600, "videos": [video]}
    assert tracker.needs_sync(old, now=now)
    assert tracker.capture(old, now=now) == 0
    fresh = {**old, "synced_at": now, "videos": [video, {**video, "id": "private", "privacy": "private"}]}
    assert tracker.capture(fresh, {"v": "linked"}, now=now) == 1
    assert tracker.capture(fresh, {"v": "linked"}, now=now) == 0
    row, = tracker.store.list("horizon_snapshots")
    assert (row["horizon_hours"], row["metrics_json"]["observed_age_hours"]) == (168, 169)
    assert tracker.postmortems("c") == 0
    checked = []

    def review(slug, metrics):
        assert costs.project.get() == slug == "linked" and costs.autonomy_spend.get()
        checked.append(metrics["horizon_hours"])

    monkeypatch.setattr(growth, "postmortem", review)
    autonomy.set_autonomy_enabled(True)
    assert tracker.postmortems("c") == 1 and tracker.postmortems("c") == 0
    assert checked == [168]


def test_measurement_captures_links_from_every_profile_on_shared_channel(studio, monkeypatch):
    from app.intelligence import experiments
    from app.studio import channels

    profiles = [{"id": "first"}, {"id": "second"}, {"id": "other"}]
    monkeypatch.setattr(channels, "list_all", lambda: profiles)
    monkeypatch.setattr(growth, "yt_for", lambda cid: "other-yt" if cid == "other" else "shared")
    monkeypatch.setattr(youtube, "connected", lambda: growth.studio_channel() != "other")
    monkeypatch.setattr(youtube, "data", lambda: {"channel": {"id": "shared"}, "synced_at": datetime.now().timestamp(),
                                                "videos": [{"id": v} for v in ("one", "two", "excluded", "ambiguous")]})
    for cid, video in (("first", "one"), ("second", "two"), ("other", "excluded"),
                       ("first", "ambiguous"), ("second", "ambiguous")):
        storage.create_project(f"{cid}-{video}", {"topic": video, "youtube_id": video, "settings": {"channel_id": cid}})
    captured = []
    monkeypatch.setattr(horizons, "HorizonTracker", lambda: SimpleNamespace(
        needs_sync=lambda data: False, capture=lambda data, links: captured.append(links), store=None,
        postmortems=lambda channel: None))
    monkeypatch.setattr(ingestion.IngestionService, "configured", lambda: SimpleNamespace(
        channel=lambda: None, public_sources=lambda: None))
    monkeypatch.setattr(experiments, "record_horizons", lambda *a, **k: None)
    monkeypatch.setattr(experiments, "rotate_enrolled", lambda *a, **k: None)
    monkeypatch.setattr(autonomy, "learn_from_measurement", lambda *a: None)
    autonomy.set_autonomy_enabled(True)
    growth.measurement_tick()
    assert captured == [{"one": "first-one", "two": "second-two"}]


@pytest.mark.parametrize("reserved", [False, True])
def test_blocked_horizon_review_is_only_retried_without_a_reservation(studio, tmp_path, monkeypatch, reserved):
    from app.core.errors import BudgetStop

    store = AutonomyStore(tmp_path / "reviews.db")
    tracker = horizons.HorizonTracker(store)
    storage.create_project("linked", {"topic": "Owls", "settings": {}})
    store.create("horizon_snapshots", record_id="due", channel_id="c", video_id="v", project_slug="linked",
                 horizon_hours=168, metrics_json={"avg_pct": 20, "retention": [1]}, captured_at=100)
    autonomy.set_autonomy_enabled(True)
    paid_steps.approve("linked", "horizon post-mortem", 1, confirm=True)     # the review itself is approved

    def review(*args):
        if reserved:
            costs.reserve("text", 0.01)
        raise BudgetStop("autonomy", "Paused")

    monkeypatch.setattr(growth, "postmortem", review)
    assert tracker.postmortems("c") == 0
    job = store.get("autonomy_jobs", "due")
    assert (job and job["status"]) == ("failed" if reserved else None)


@pytest.mark.parametrize(("at", "hint", "cause"), [
    (0.02, {}, "hook_mismatch"), (0.22, {}, "pacing_lull"),
    (0.22, {"visual_repetition": True}, "visual_repetition"),
    (0.22, {"audio_gap": True}, "audio_gap"),
    (0.22, {"midroll_seconds": [23]}, "midroll_drop"),
])
def test_scene_dropoffs_reports_hypotheses(at, hint, cause):
    scenes = [{"id": 1, "start": 0, "end": 15}, {"id": 2, "start": 15, "end": 100, **hint}]
    assert horizons.classify_scene_dropoffs([], scenes) == []
    assert horizons.classify_scene_dropoffs([[at, 0.9], [at + 0.02, 0.88]], scenes) == []
    row, = horizons.classify_scene_dropoffs([[at, 0.9], [at + 0.02, 0.65]], scenes)
    assert (row["likely_cause"], row["lost_pct"]) == (cause, 25.0)
    assert row["constraint"]


def test_a_review_waiting_for_your_yes_does_not_starve_older_ones(studio, tmp_path, monkeypatch):
    store = AutonomyStore(tmp_path / "reviews.db")
    for i, slug in enumerate(("approved", "waiting")):
        storage.create_project(slug, {"topic": "Owls", "settings": {}})
        store.create("horizon_snapshots", record_id=slug, channel_id="c", video_id=slug, project_slug=slug,
                     horizon_hours=168, metrics_json={"avg_pct": 20, "retention": [1]}, captured_at=100 + i)
    paid_steps.approve("approved", "horizon post-mortem", 1, confirm=True)
    autonomy.set_autonomy_enabled(True)
    reviewed = []

    def review(slug, metrics):
        costs.reserve("text", 0.01)
        reviewed.append(slug)

    monkeypatch.setattr(growth, "postmortem", review)
    assert horizons.HorizonTracker(store).postmortems("c", limit=1) == 1 and reviewed == ["approved"]
    assert store.get("autonomy_jobs", "waiting") is None
    assert storage.load("waiting")["approvals"]["paid_wait"]["step"] == "horizon post-mortem"
