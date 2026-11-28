"""Workspace pages: overview + attention, runs, library, YouTube edits, attached scripts, settings."""
import io

import pytest
from fastapi.testclient import TestClient

from app.api import approvals, projects
from app.api.schemas import NewProject
from app.studio import storage


@pytest.fixture
def client(studio):
    import app.main as m
    with TestClient(m.app, base_url="http://127.0.0.1:8000") as c:
        yield c


def test_attention_and_runs_point_to_the_next_action(studio, client):
    slug = projects.create(NewProject(topic="owls", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    o = client.get("/api/overview").json()
    item = next(a for a in o["attention"] if a["slug"] == slug)
    assert item["text"].startswith("Script is ready") and item["action"]["open"] == slug
    r = client.get("/api/runs").json()
    assert r["count"]["waiting"] == 1 and r["rows"][0]["id"] == slug


def test_youtube_kit_can_be_edited(studio, client):
    slug = projects.create(NewProject(topic="owls", duration_min=0.5, research=False))["slug"]
    studio.to_review(slug)
    studio.finish(slug)
    r = client.patch(f"/api/projects/{slug}/youtube", json={"title": "नया शीर्षक", "tags": ["a", "b"]})
    assert r.status_code == 200 and r.json()["title"] == "नया शीर्षक"
    assert "नया शीर्षक" in (storage.project_dir(slug) / "publish/youtube-metadata.md").read_text()
    lib = client.get("/api/library").json()
    assert any(f["name"].endswith(".mp4") for p in lib["projects"] for f in p["files"])


def test_attached_script_files_are_read(client):
    import docx
    buf = io.BytesIO()
    doc = docx.Document()
    doc.add_paragraph("पहला अनुच्छेद।")
    doc.add_paragraph("दूसरा अनुच्छेद।")
    doc.save(buf)
    r = client.post("/api/extract-text", files={"file": ("s.docx", buf.getvalue())})
    assert r.status_code == 200 and "दूसरा" in r.json()["text"]
    assert client.post("/api/extract-text", files={"file": ("x.exe", b"MZ")}).status_code == 400


def test_budget_setting_is_soft(client, monkeypatch, tmp_path):
    from app.studio import prefs
    monkeypatch.setattr(prefs, "FILE", tmp_path / "settings.json")
    assert client.put("/api/settings", json={"monthly_budget_usd": 25}).status_code == 200
    assert client.get("/api/settings").json()["effective_budget"] == 25
    assert client.get("/api/spend").json()["budget_usd"] == 25


def test_series_attention_offers_start_and_merge(studio, client, monkeypatch):
    from test_series import SCRIPT, adapt
    from app.ai import llm
    monkeypatch.setattr(llm, "adapt_script", adapt)
    main = projects.create(NewProject(topic="राजा", script_text=SCRIPT, genre="devotional"))["slug"]
    p1 = storage.load(main)["series"]["parts"][0]["slug"]
    studio.wait(p1)
    approvals.approve_script(p1)
    studio.wait(p1)
    o = client.get("/api/overview").json()
    a = next(x for x in o["attention"] if x["slug"] == main)
    assert a["kind"] == "start" and a["action"]["url"].endswith("/parts/2/start")
