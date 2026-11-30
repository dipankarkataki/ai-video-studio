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


def test_library_delete_is_safe_and_restorable(studio, client):
    slug = projects.create(NewProject(topic="owls", duration_min=0.5, research=False))["slug"]
    studio.to_review(slug)
    studio.finish(slug)
    pdir = storage.project_dir(slug)
    video = storage.load(slug)["final"]["video"].split("?")[0]
    r = client.post("/api/library/delete", json={"items": [
        {"type": "project", "id": slug, "path": "publish/youtube-metadata.md"},   # not used by the project → deleted
        {"type": "project", "id": slug, "path": video},                          # the final video → refused
        {"type": "project", "id": slug, "path": "project.json"},                 # the record → refused
        {"type": "project", "id": slug, "path": "../../etc/passwd"},             # outside → refused
    ]}).json()
    assert [d["path"] for d in r["deleted"]] == ["publish/youtube-metadata.md"]
    assert {x["path"] for x in r["refused"]} == {video, "project.json", "../../etc/passwd"}
    assert not (pdir / "publish/youtube-metadata.md").exists() and (pdir / video).exists()
    items = client.get("/api/library/trash").json()["items"]
    assert len(items) == 1
    assert client.post(f"/api/library/trash/{items[0]['id']}/restore").status_code == 200
    assert (pdir / "publish/youtube-metadata.md").exists()
    assert client.get("/api/library/trash").json()["items"] == []


def test_version_says_when_a_restart_is_needed(client, monkeypatch):
    from app.api import system
    assert client.get("/api/version").json() == {"restart_needed": False}
    monkeypatch.setattr(system, "LOADED_STAMP", 0.0)   # as if the code changed after the server started
    assert client.get("/api/version").json() == {"restart_needed": True}


def test_own_sounds_upload_choose_delete_restore(client, monkeypatch, tmp_path):
    from conftest import ff
    from app.media import sfx, sounds
    from app.core import config
    for name, d in (("LIB_DIR", tmp_path / "snd"), ("MUSIC", tmp_path / "music"), ("SFX", tmp_path / "sfx")):
        d.mkdir()
    monkeypatch.setattr(sounds, "LIB_DIR", tmp_path / "snd")
    monkeypatch.setattr(config, "MUSIC_DIR", tmp_path / "music")
    monkeypatch.setattr(sfx, "LIB", tmp_path / "sfx")
    wav = tmp_path / "rain.wav"
    ff("-f", "lavfi", "-i", "anoisesrc=d=1", str(wav))
    r = client.post("/api/library/sounds", data={"area": "ambience", "folder": "rain"}, files={"file": ("heavy rain.wav", wav.read_bytes())})
    assert r.status_code == 200 and r.json()["path"] == "rain/heavy rain.wav"
    assert any(s["id"] == "lib:rain/heavy rain.wav" for s in sounds.library())          # the AI can now use it
    assert client.post("/api/library/sounds", data={"area": "sfx"}, files={"file": ("x.mp3", b"not audio")}).status_code == 400
    assert client.post("/api/library/sounds", data={"area": "sfx"}, files={"file": ("x.exe", b"MZ")}).status_code == 400
    m = client.post("/api/library/sounds", data={"area": "music"}, files={"file": ("calm.wav", wav.read_bytes())}).json()
    assert client.put("/api/library/music-default", json={"file": m["path"]}).json()["music_file"] == "calm.wav"
    assert client.get("/api/library/sounds").json()["music_default"] == "calm.wav"
    assert client.post("/api/library/sounds/delete", json={"area": "ambience", "path": "../rain.wav"}).status_code == 404
    assert client.post("/api/library/sounds/delete", json={"area": "ambience", "path": "rain/heavy rain.wav"}).status_code == 200
    assert not sounds.library()
    tid = client.get("/api/library/trash").json()["items"][0]["id"]
    assert client.post(f"/api/library/trash/{tid}/restore").status_code == 200
    assert sounds.library()


def test_settings_page_saves_validates_and_snapshots(studio):
    from app.api import workspace
    from app.api.schemas import NewProject
    from app.studio import prefs, storage
    from app.api import projects
    groups = workspace.get_settings()["groups"]
    assert {g["id"] for g in groups} >= {"video", "cost", "models", "engine", "growth", "storage"}
    workspace.put_settings(workspace.SettingsBody(changes={"VIDEO_TARGET_MIN": 10, "AUTO_SCRIPT_REVIEW": False,
                                                           "PRICE_IMAGE": [0.5, 50]}))
    from app.core import config
    from app.studio import series
    assert prefs.value("VIDEO_TARGET_MIN") == 10 and series.PART_TARGET_MIN == 10.0       # applied live
    assert config.PRICES["image"] == (0.5, 50.0)
    slug = projects.create(NewProject(topic="snapshot", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    assert storage.load(slug)["settings"]["studio"]["AUTO_SCRIPT_REVIEW"] is False          # the video keeps it
    workspace.put_settings(workspace.SettingsBody(changes={"AUTO_SCRIPT_REVIEW": True}))
    assert prefs.for_video(storage.load(slug), "AUTO_SCRIPT_REVIEW") is False                 # later change doesn't touch it
    import pytest
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        workspace.put_settings(workspace.SettingsBody(changes={"VIDEO_TARGET_MIN": 99}))     # out of range
    workspace.put_settings(workspace.SettingsBody(changes={"VIDEO_TARGET_MIN": None, "PRICE_IMAGE": None}))   # back to defaults
    assert prefs.value("VIDEO_TARGET_MIN") == 15.0
