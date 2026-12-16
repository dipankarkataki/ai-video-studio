"""Claude's tools (scripts/studio_mcp.py) against the real app, with the AI faked."""
import importlib.util
import json
from pathlib import Path

import pytest

from app.studio import storage
from test_pe31 import web  # noqa: F401 - a pytest fixture
# ruff: noqa: F811

pytest.importorskip("mcp")
spec = importlib.util.spec_from_file_location("studio_mcp", Path(__file__).parent.parent / "scripts" / "studio_mcp.py")
tools = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tools)


@pytest.fixture
def claude(web, monkeypatch):
    """The server's HTTP calls go to the app under test."""
    def request(method, url, timeout=None, allow_redirects=False, **kw):
        assert url.startswith(tools.URL)
        return web.request(method, url[len(tools.URL):], **kw)
    monkeypatch.setattr(tools.requests, "request", request)
    return tools


def test_make_a_video_and_approve_it_step_by_step(claude, studio):
    slug = json.loads(claude.studio_create_video("उल्लू", minutes=0.5, research=False))["slug"]
    studio.wait(slug)
    seen = json.loads(claude.studio_wait(slug))
    assert seen["still_running"] is False and seen["stage"] == "script" and seen["settings"]["orientation"] == "vertical"
    assert "दृश्य" in json.loads(claude.studio_video(slug, with_script=True))["script"][0]["narration_hi"]
    with pytest.raises(ValueError, match="is at 'script'"):
        claude.studio_approve(slug, "voice")                      # never approves a step that wasn't looked at
    assert storage.load(slug)["stage"] == "script"
    assert json.loads(claude.studio_approve(slug, "script"))["approved"] == "script"
    studio.wait(slug)
    assert storage.load(slug)["stage"] == "voice"
    assert slug in claude.studio_status()


def test_every_studio_feature_is_reachable(claude):
    found = json.loads(claude.studio_routes("earnings"))
    assert {"/api/earnings", "/api/earnings/refresh"} <= {r["path"] for r in found}
    assert "rules_checked" in claude.studio_get("/api/earnings")
    assert any(r["path"].endswith("/upload") for r in json.loads(claude.studio_routes("projects upload")))
    made = json.loads(claude.studio_call("POST", "/api/channels", {"name": "From Claude"}))
    assert made["name"] == "From Claude"
    assert claude._channel("from claude")["id"] == made["id"]
    claude.studio_call("DELETE", f"/api/channels/{made['id']}")


def test_the_studios_own_refusals_come_through(claude):
    with pytest.raises(RuntimeError, match="404"):
        claude.studio_get("/api/projects/nothing-here")


@pytest.mark.parametrize("path", ["http://example.com/api/x", "//example.com/api/x", "/files/x", "/api/../files/x", "api/x"])
def test_it_only_ever_talks_to_the_studio_on_this_computer(claude, path):
    with pytest.raises(ValueError):
        claude.studio_get(path)


def test_a_studio_that_is_not_running_says_how_to_start_it(monkeypatch):
    import requests

    def down(*a, **k):
        raise requests.ConnectionError()
    monkeypatch.setattr(tools.requests, "request", down)
    with pytest.raises(RuntimeError, match="run.sh"):
        tools.studio_status()
