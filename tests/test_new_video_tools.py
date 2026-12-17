"""Creating a video: Suggest ideas works, the Advisor's script suggestions can be applied (one by one or all in one
revision), and fresh titles can be written for the script and for the YouTube upload kit."""
import pytest
from fastapi.testclient import TestClient

from app.ai import llm
from app.api import projects
from app.api.schemas import NewProject
from app.studio import advisor, genres, storage


@pytest.fixture
def client(studio):
    import app.main as m
    with TestClient(m.app, base_url="http://127.0.0.1:8000") as c:
        yield c


def test_suggest_ideas_reaches_the_ai_for_any_genre(monkeypatch):
    """It used to crash before the call: genres had no 'about' outside the public list."""
    seen = {}

    def fake_json(system, user, schema, **k):
        seen["user"] = user
        return {"ideas": [{"topic_hi": f"idea {i}", "why": "w"} for i in range(6)]}
    monkeypatch.setattr(llm, "_json", fake_json)
    for g in ("horror", "horror+mystery", "unknown-genre"):
        assert len(llm.suggest_ideas(g, "brief", "", ["past"])) == 5
    assert genres.get("horror+mystery")["about"] and "Genre:" in seen["user"]


def test_script_suggestions_can_be_applied(studio, client, monkeypatch):
    same = llm.revise_scenes

    def reworded(script, ids, feedback, **k):       # a real rewrite changes something; an unchanged one is not saved
        blocks = same(script, ids, feedback, **k)
        for beat in (b for block in blocks for sc in block["scenes"] for b in sc.get("beats") or []):
            beat["text_hi"] = f"{beat.get('text_hi', '')} अब।"
        return blocks
    monkeypatch.setattr(llm, "revise_scenes", reworded)
    slug = projects.create(NewProject(topic="owls", duration_min=0.5, research=False))["slug"]
    d = studio.wait(slug)
    issue = {"scene_id": 1, "severity": "warn", "category": "hook", "problem": "Slow start", "suggestion": "Open on the owl's cry"}
    storage.update(slug, lambda x: x.update(review={"version": x.get("script_version"), "issues": [
        issue, {**issue, "scene_id": 2, "problem": "Flat ending", "suggestion": "End on a twist"}]}))
    tips = {t["key"]: t for t in advisor.review(storage.load(slug))}
    one = tips["ai-0"]["action"]
    assert one["url"].endswith("/script/revise") and "Open on the owl's cry" in one["body"]["feedback"]
    both = tips["ai-all"]["action"]["body"]["feedback"]
    assert "Open on the owl's cry" in both and "End on a twist" in both       # one revision fixes them all
    assert client.post(one["url"], json=one["body"]).status_code == 200      # the button's request is valid
    d = studio.wait(slug)
    assert d["script_version"] == 2

    storage.update(slug, lambda x: x.update(stage="voice", review={**x["review"], "version": x["script_version"]}))
    tips = {t["key"]: t for t in advisor.review(storage.load(slug))}
    assert tips["ai-0"]["action"] is None and "ai-all" not in tips         # after approval the draft can't be revised


def test_new_titles_for_the_script_and_the_upload_kit(studio, client, monkeypatch):
    calls = []

    wishes = []

    def fake_titles(script, brief, promise, avoid, max_chars=70, n=5, wish=""):
        calls.append(avoid)
        wishes.append(wish)
        return [{"title_hi": f"नया शीर्षक {i}", "title_hinglish": f"naya {i}", "why": "w"} for i in range(5)]
    monkeypatch.setattr(llm, "title_ideas", fake_titles)
    slug = projects.create(NewProject(topic="owls", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    r = client.post(f"/api/projects/{slug}/titles", json={"target": "script"})
    assert r.status_code == 200 and len(r.json()["titles"]) == 5
    assert storage.load(slug)["script"]["title_hi"] in calls[0]              # never offers the current title again
    client.post(f"/api/projects/{slug}/titles", json={"target": "script", "wish": "about the statue"})
    assert wishes == ["", "about the statue"]                                # your own words reach the writer
    assert client.post(f"/api/projects/{slug}/titles", json={"target": "youtube"}).status_code == 409   # no kit yet
    assert client.post(f"/api/projects/{slug}/titles", json={"target": "other"}).status_code == 422

    studio.to_review(slug)
    studio.finish(slug)                                                     # the upload kit is made on approval
    r = client.post(f"/api/projects/{slug}/titles", json={"target": "youtube"})
    assert r.status_code == 200
    yt = storage.load(slug)["final"]["youtube"]
    assert "नया शीर्षक 0" in yt["title_options"]                              # kept as alternatives on the page
    assert yt["title"] != "नया शीर्षक 0"                                      # nothing changes until you pick and save
