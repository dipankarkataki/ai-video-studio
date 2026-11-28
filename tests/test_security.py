"""Loophole checks: each test proves a guard is in place."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.ai import gemini
from app.bhim import sandbox
from app.core import config
from app.core.security import valid_slug
from app.studio import storage


@pytest.fixture
def client(studio):
    import app.main as m
    with TestClient(m.app, base_url="http://127.0.0.1:8000") as c:
        yield c


def test_only_local_host_is_served(client):
    assert client.get("/api/projects").status_code == 200
    assert client.get("/api/projects", headers={"host": "evil.example"}).status_code == 403  # DNS rebinding


def test_cross_site_changes_are_refused(client):
    r = client.post("/api/bhim/sessions", headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert client.post("/api/bhim/sessions", headers={"origin": "http://127.0.0.1:8000"}).status_code == 200


@pytest.mark.parametrize("bad", ["..", "../x", "a/b", ".trash", "_voice_previews", "", "A" * 5, "x" * 200])
def test_project_ids_cannot_escape_the_projects_folder(bad):
    assert not valid_slug(bad)
    with pytest.raises(FileNotFoundError):
        storage.project_dir(bad)


def test_traversal_through_the_api_is_404(client):
    assert client.get("/api/projects/..%2F..%2Fetc").status_code == 404
    assert client.delete("/api/projects/.trash").status_code == 404


def _req(url, key=True):
    u = SimpleNamespace(scheme=url.split(":")[0], host=url.split("/")[2], query="")
    return SimpleNamespace(url=u, headers={"x-goog-api-key": "k"} if key else {})


def test_gemini_key_only_goes_to_google():
    gemini._guard(_req("https://generativelanguage.googleapis.com/v1"))  # allowed
    for bad in ("https://evil.example/v1", "http://generativelanguage.googleapis.com/v1"):
        with pytest.raises(gemini.KeyLeakBlocked):
            gemini._guard(_req(bad))
    gemini._guard(_req("https://anything.example/", key=False))  # no key → not our concern


def test_code_never_runs_without_a_sandbox(monkeypatch, tmp_path):
    monkeypatch.setattr(sandbox, "_AVAILABLE", False)
    out = sandbox.run("print('hi')", tmp_path)
    assert not out["ok"] and "sandbox" in out["stderr"]


def test_secrets_are_ignored_by_git():
    ignored = (config.ROOT / ".gitignore").read_text().split()
    for p in (".env", "projects/", "workspace/", "logs/"):
        assert p in ignored, p


def test_errors_show_an_id_not_a_traceback(client, monkeypatch):
    from app.api import projects
    monkeypatch.setattr(projects.storage, "list_projects", lambda: 1 / 0)
    r = client.get("/api/projects")
    assert r.status_code == 500
    assert "error" in r.json()["detail"] and "Traceback" not in r.text and "ZeroDivision" not in r.text


def test_a_second_copy_cannot_run_on_the_same_projects(tmp_path):
    import subprocess
    import sys
    from app.core import instance
    instance.acquire(tmp_path)
    try:  # another process tries to take the same folder
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, '.'); from pathlib import Path; "
                            "from app.core import instance; instance.acquire(Path(sys.argv[1]))", str(tmp_path)],
                           capture_output=True, text=True, cwd=config.ROOT)
        assert r.returncode != 0 and "already running" in r.stderr
    finally:
        instance.release()


def test_sound_downloads_only_from_allowed_sites():
    from app.media import sfx
    for bad in ("http://freesound.org/x", "https://evil.example/x", "https://freesound.org.evil.example/x",
                "file:///etc/passwd"):
        with pytest.raises(ValueError):
            sfx._get(bad)
    assert sfx._allowed("upload.wikimedia.org") and not sfx._allowed("wikimedia.org.evil.example")


def test_xml_bombs_are_refused():
    from app.bhim import docs
    bomb = ('<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
            '<svg xmlns="http://www.w3.org/2000/svg">&b;</svg>')
    with pytest.raises(Exception):
        docs.write_svg(bomb, config.ROOT / "never-written.svg")
    assert not (config.ROOT / "never-written.svg").exists()
