"""T09: what was predicted for a video is kept as it stood when the video was published."""
import json

from app import db
from app.ai import llm
from app.api import projects
from app.api.schemas import NewProject
from app.intelligence import predictions
from app.studio import growth, storage, warehouse


def review(avg):
    return lambda *a, **k: {"summary": "fine", "issues": [], "flags": [],
                            "impact": {"overall": 70, "hook": 8, "retention_30s": 60, "avg_view_percent": avg}}


def made(studio, monkeypatch, avg=41):
    monkeypatch.setattr(llm, "review_script", review(avg))
    slug = projects.create(NewProject(topic="a story", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    return slug


def again(studio, slug, monkeypatch, avg):
    from app import pipeline
    monkeypatch.setattr(llm, "review_script", review(avg))
    pipeline.review_script(slug)


def test_a_later_draft_replaces_the_prediction_until_publication(studio, monkeypatch):
    slug = made(studio, monkeypatch)
    got = storage.load(slug)["prediction"]
    assert got["avg_view_percent"] == 41 and got["confidence"] == "uncalibrated" and got["model"] and not got["frozen"]
    assert got["reviewer_version"] == 0 and got["script_version"] == 1
    again(studio, slug, monkeypatch, 45)
    assert storage.load(slug)["prediction"]["avg_view_percent"] == 45


def test_once_published_it_never_changes_also_when_the_link_is_removed(studio, monkeypatch):
    slug = made(studio, monkeypatch)
    growth.link(slug, "abcdefghijk")
    assert storage.load(slug)["prediction"]["frozen"]
    again(studio, slug, monkeypatch, 99)
    d = storage.load(slug)
    assert d["prediction"]["avg_view_percent"] == 41 and d["review"]["impact"]["avg_view_percent"] == 99
    assert predictions.of(d)["avg_view_percent"] == 41                   # results are compared with what was kept
    growth.link(slug, "")
    again(studio, slug, monkeypatch, 99)
    assert storage.load(slug)["prediction"]["avg_view_percent"] == 41


def test_an_uploaded_video_is_published_too(studio, monkeypatch):
    slug = made(studio, monkeypatch)
    storage.update(slug, lambda d: d.__setitem__("uploads", {"main": {"video_id": "abc"}}))
    assert predictions.record(slug, {"avg_view_percent": 99}) is None
    assert storage.load(slug)["prediction"]["avg_view_percent"] == 41


def test_an_older_video_falls_back_to_its_review():
    assert predictions.of({"review": {"impact": {"avg_view_percent": 30}}})["avg_view_percent"] == 30
    assert predictions.of({}) == {}


def test_the_database_keeps_one_row_and_never_changes_a_frozen_one(studio, monkeypatch):
    slug = made(studio, monkeypatch)
    assert warehouse.ingest_predictions() == 0                           # no database: the video's file is the record
    seen = []
    monkeypatch.setattr(db, "enabled", lambda: True)
    monkeypatch.setattr(db, "executemany", lambda sql, rows: seen.append((sql, rows)) or len(rows))
    assert warehouse.ingest_predictions() == 1
    sql, rows = seen[0]
    assert "ON CONFLICT (project) DO UPDATE" in sql and "WHERE NOT predictions.frozen" in sql
    assert rows[0][0] == slug and rows[0][4] == 41 and json.loads(rows[0][-1])["overall"] == 70
    migration = (db.MIGRATIONS / "005_predictions.sql").read_text()
    assert "CREATE TABLE IF NOT EXISTS predictions" in migration and "DROP" not in migration.upper()
