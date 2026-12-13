"""Grow: YouTube data → linked studio videos → retention mapped to scenes → analysis → playbook → every AI step."""
import json

from pathlib import Path

import pytest

from app.api import grow, projects
from app.api.schemas import NewProject
from app.pipeline.jobs import _channel_brief
from app.studio import growth, playbook, storage, youtube


@pytest.fixture
def yt(tmp_path, monkeypatch):
    monkeypatch.setattr(youtube, "DIR", tmp_path / "_yt")
    monkeypatch.setattr(growth, "DIR", tmp_path / "_growth")
    return tmp_path


def _finished(studio, topic="उल्लू"):
    slug = projects.create(NewProject(topic=topic, duration_min=0.5, research=False))["slug"]
    studio.to_review(slug)
    return studio.finish(slug)


def test_client_validation_and_status(yt):
    with pytest.raises(ValueError):
        youtube.save_client({"client_id": "nope", "client_secret": "x"})
    youtube.save_client({"installed": {"client_id": "123-abc.apps.googleusercontent.com", "client_secret": "GOCSPX-secret123"}})
    st = youtube.status()
    assert st["client"] and not st["connected"]
    assert "secret" not in json.dumps(st).lower()                       # the secret never reaches the page
    assert oct((yt / "_yt" / "client.json").stat().st_mode)[-3:] == "600"  # readable only by you
    url = youtube.auth_url("http://127.0.0.1:8000/api/youtube/callback")
    assert url.startswith("https://accounts.google.com/") and "code_challenge" in url and "readonly" in url


def test_link_retention_to_scenes_and_analysis(studio, yt, monkeypatch):
    d = _finished(studio)
    title = d["final"]["youtube"]["title"]
    dur = int(sum(s["scene_duration"] for s in d["script"]["scenes"]))
    curve = [[i / 100, round(1 - 0.5 * i / 100, 3), 0.6] for i in range(1, 101)]
    youtube._write("data.json", {"synced_at": 1, "channel": {"title": "My Channel", "subscribers": 100},
                                 "videos": [{"id": "vid1", "title": title, "published": "2026-11-01", "duration": dur,
                                             "short": False, "views": 500, "likes": 20, "comments": 3,
                                             "a": {"views": 500, "minutes": 900, "avg_view_s": 60, "avg_pct": 42.0,
                                                   "subs": 5, "shares": 1},
                                             "retention": curve, "reach": {"impressions": 4000, "ctr": 0.061}}]})
    monkeypatch.setattr(youtube, "connected", lambda: True)
    assert growth.video_rows()[0]["slug"] is None and not storage.load(d["slug"]).get("youtube_id")   # never guessed
    [suggested] = growth.link_suggestions()
    assert suggested["slug"] == d["slug"] and suggested["why"] == "title"
    growth.link(d["slug"], "vid1")                                           # the creator confirms
    rows = growth.video_rows()
    assert rows[0]["slug"] == d["slug"]
    r = rows[0]["retention"]
    assert r["at_half"] == 75 and r["worst_scenes"] and r["worst_scenes"][0]["scene"] in [s["id"] for s in d["script"]["scenes"]]

    from app.ai import llm
    calls = []

    def fake_json(system, user, schema, effort="high", max_tokens=0):
        calls.append(system[:30])
        if "retention analyst" in system:
            return {"verdict": "ok", "hook": "fine", "biggest_drop": "scene 1",
                    "lessons": [{"area": "hook", "lesson": "Open on the scariest moment", "confidence": 0.7}]}
        return {"health": {"score": 60, "trend": "up", "summary": "growing"}, "working": [], "not_working": [],
                "lessons": [{"area": "title", "lesson": "Put the number in the title", "evidence": "vid1", "confidence": 0.6}],
                "next_videos": [{"topic_hi": "कुआँ", "title_hi": "कुएँ का रहस्य", "genre": "horror", "minutes": 8,
                                 "hook": "a cry", "why": "search demand", "signal": "search: kuan", "potential": "high"}],
                "fixes": [], "experiments": []}
    monkeypatch.setattr(llm, "_json", fake_json)
    monkeypatch.setattr(growth, "scout", lambda g: [{"topic": "Diwali ghost stories", "why_now": "festival", "evidence": "x", "genre": "horror"}])
    monkeypatch.setattr(growth.time, "strftime", lambda fmt, *a: "2026-12-30")   # the video is old enough for a post-mortem
    res = growth.analyze()
    assert res["next_videos"][0]["genre"] == "horror" and res["trends"]
    assert not storage.load(d["slug"]).get("postmortem") and not any("retention analyst" in c for c in calls)   # not by itself
    assert len(growth.due_reviews()) == 1
    assert growth.run_reviews(1) == "1 of 1 videos reviewed"                 # only when asked
    assert storage.load(d["slug"])["postmortem"]["real_avg_pct"] == 42.0 and not growth.due_reviews()
    lessons = [x["lesson"] for x in playbook.active(None)]
    assert "Put the number in the title" in lessons and "Open on the scariest moment" in lessons
    assert "Put the number in the title" in _channel_brief(storage.load(d["slug"]))   # every AI step now knows it


def test_playbook_api_and_inspector_rules(studio, yt):
    item = grow.add_lesson(grow.Lesson(area="hook", lesson="Ask a question in the first line"))
    grow.edit_lesson(item["id"], grow.Lesson(active=False))
    assert playbook.load(None)["lessons"][0]["active"] is False
    assert playbook.load(None)["lessons"][0]["area"] == "hook"                 # toggling keeps the area
    growth.learn_from_inspector([{"kind": "out_of_place", "detail": "lantern inside a car"}])
    growth.learn_from_inspector([{"kind": "out_of_place", "detail": "candle inside a car"}])
    rule = next(x for x in playbook.load(None)["lessons"] if x["source"] == "inspector")
    assert "lanterns in cars" in rule["lesson"] and rule["confidence"] > 0.4    # repeated → stronger
    assert grow.overview()["youtube"]["connected"] is False


def test_launch_check_redraws_a_weak_thumbnail_once(studio, monkeypatch):
    from app.ai import gemini, inspect
    scores = iter([3, 8])
    monkeypatch.setattr(inspect, "thumbnail_check", lambda img, titles, promise="": {
        "score": next(scores), "readable_small": True, "issues": ["face too small"], "fix_prompt": "bigger face",
        "best_title": titles[-1], "titles": []})
    drawn = []
    real = gemini.image
    monkeypatch.setattr(gemini, "image", lambda prompt, out, **k: (drawn.append(prompt), real(prompt, out, **k)))
    d = _finished(studio, "थंबनेल")
    launch = d["final"]["launch"]
    assert launch["score"] == 8 and launch["redrawn_from"] == 3 and launch["best_title"]
    assert any("bigger face" in p for p in drawn)


def test_profile_switcher_keeps_channels_apart(studio, yt, monkeypatch):
    from app.studio import channels
    monkeypatch.setattr(channels, "DIR", yt / "_channels")
    channels.DIR.mkdir()
    a, b = channels.save({"name": "Gyan Hi Moksh"}), channels.save({"name": "Hindi Short Videos"})
    for cid, title in (("UCa", "GyanHiMoksh"), ("UCb", "Hindi Short Videos")):
        youtube._write(f"accounts/{cid}.json", {"refresh_token": "r", "channel_id": cid, "title": title,
                                                 "scope": youtube.UPLOAD_SCOPE}, private=True)
    channels.set_youtube(a["id"], "UCa")
    channels.set_youtube(b["id"], "UCb")
    with youtube.use("UCa"):
        youtube._write(youtube._data_name(), {"channel": {"title": "GyanHiMoksh"}, "videos": []})
    with youtube.use("UCb"):
        youtube._write(youtube._data_name(), {"channel": {"title": "Hindi Short Videos"}, "videos": []})

    _pick(b["id"])
    g = grow.overview()
    assert g["channel"]["title"] == "Hindi Short Videos" and g["profile"]["name"] == "Hindi Short Videos"
    _pick(a["id"])
    assert grow.overview()["channel"]["title"] == "GyanHiMoksh"

    with growth.scope(b["id"]):                       # insights and lessons are kept per channel too
        growth._write(growth._ins_name(), {"health": {"summary": "shorts channel"}})
    with growth.scope(a["id"]):
        assert growth.insights() == {}
    assert grow.get_active()["name"] == "Gyan Hi Moksh"
    _pick(None)
    assert grow.get_active()["channel_id"] is None


def test_fix_next_keeps_status_and_evidence(studio, yt):
    ev = {"reasoning": "CTR 2.1% vs 4% median", "data": [{"metric": "CTR", "value": "2.1%", "source": "reach report"}], "confidence": "medium"}
    growth.merge_fixes([{"title": "Shorter titles", "detail": "d", "priority": "now", "steps": ["a"], "evidence": ev},
                        {"title": "Add end screens", "detail": "d", "priority": "later", "steps": []}])
    fx = growth.fixes()
    assert [f["title"] for f in fx] == ["Shorter titles", "Add end screens"] and fx[0]["evidence"]["data"][0]["value"] == "2.1%"
    grow.fix_status(fx[0]["id"], grow.FixStatus(status="fixed"))
    growth.merge_fixes([{"title": "Shorter titles", "detail": "again", "priority": "now"}])   # a fixed one doesn't come back
    assert [f["title"] for f in growth.fixes() if f["status"] == "open"] == ["Add end screens"]
    assert grow.overview()["fixes"][0]["title"] == "Add end screens"


def test_demand_map_numbers():
    from app.studio import trends
    now = [{"views": v, "per_day": v // 10, "short": i % 2 == 0, "minutes": 8} for i, v in enumerate([500_000, 200_000, 150_000, 120_000, 9_000])]
    prev = [{"views": 1, "per_day": 5_000, "short": False, "minutes": 8}]
    s = trends._stats(now, prev)
    assert s["big_videos_30d"] == 4 and s["median_per_day"] == 15_000 and s["top3_share"] > 0.8
    assert s["momentum"] == 3.0 and s["shorts_share"] == 0.6


def _pick(cid):
    """What the channel switcher does: saves the choice and sets this browser's cookie."""
    from fastapi import Response
    from starlette.requests import Request
    req = Request({"type": "http", "method": "POST", "path": "/", "headers": [], "scheme": "http", "server": ("127.0.0.1", 8000)})
    grow.set_active(grow.ActiveBody(channel_id=cid), req, Response())
    growth._browser.set("__saved__")        # a test has no browser: later reads use the saved choice


def test_each_channel_keeps_its_own_google_client(tmp_path, monkeypatch):
    """Two Google logins: each channel renews with the client it signed in with; a dead one is flagged, alone."""
    monkeypatch.setattr(youtube, "DIR", tmp_path)

    def client(n):
        return {"client_id": f"{n}-x.apps.googleusercontent.com", "client_secret": f"GOCSPX-secret-{n}"}

    youtube.save_client(client(1))
    old = {"refresh_token": "r1", "access_token": "a", "expires": 0, "channel_id": "UC1", "title": "One"}
    youtube._write("accounts/UC1.json", old)          # connected before channels kept their client
    youtube._write("token.json", old)
    youtube.save_client(client(2))                    # a second login's client is added
    youtube._write("accounts/UC2.json", {**old, "refresh_token": "r2", "channel_id": "UC2", "title": "Two",
                                         "client": client(2)})
    used, dead = {}, set()

    class Reply:
        def __init__(self, code, body):
            self.status_code, self.body = code, body

        def json(self):
            return self.body

    def post(url, data=None, **kw):
        used[data["refresh_token"]] = data["client_id"]
        if data["refresh_token"] in dead:
            return Reply(400, {"error": "invalid_grant"})
        return Reply(200, {"access_token": "new", "expires_in": 3600})

    monkeypatch.setattr(youtube.requests, "post", post)
    assert youtube._access("UC1") == "new" and youtube._access("UC2") == "new"
    assert used == {"r1": client(1)["client_id"], "r2": client(2)["client_id"]}
    assert client(1)["client_id"] in youtube.auth_url("http://127.0.0.1:8000/cb", "UC1")
    assert client(2)["client_id"] in youtube.auth_url("http://127.0.0.1:8000/cb")

    dead.add("r1")
    youtube._write("token.json", {**youtube._read("token.json"), "expires": 0})
    with pytest.raises(youtube.NotConnected, match="One"):
        youtube._access()                             # found through the analytics copy
    assert {a["id"]: a["needs_reconnect"] for a in youtube.accounts()} == {"UC1": True, "UC2": False}
    assert "secret" not in str(youtube.status())


def test_after_restart_settings_use_the_saved_choice(tmp_path):
    """The video engine chosen on the Settings page must be what the studio runs with after a restart."""
    import os
    import subprocess
    import sys

    saved = tmp_path / "settings.json"
    saved.write_text('{"VIDEO_MODE": "ai"}', encoding="utf-8")
    code = "from app.core import config; from app.studio import prefs; prefs.startup(); " \
           "print(config.STILLS_MODE, prefs.default('VIDEO_MODE'))"
    env = {**os.environ, "STUDIO_SETTINGS_FILE": str(saved), "VIDEO_MODE": "stills", "DATABASE_URL": ""}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True,
                         cwd=Path(__file__).parent.parent).stdout.split()
    assert out[-2:] == ["False", "stills"]
