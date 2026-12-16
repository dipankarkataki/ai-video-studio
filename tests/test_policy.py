"""Content rules: story types, the safety gate, disclaimers after the intro and in the description."""
import pytest
from fastapi import HTTPException

from app.ai import strategist
from app.api import projects
from app.api.schemas import NewProject
from app.media import ffmpeg as media
from app.studio import policy, storage

from conftest import project_dir


def test_story_types_by_genre_and_kind():
    assert policy.default_mode("devotional") == "scripture"
    assert policy.default_mode("horror", "true_incident") == "inspired"
    assert policy.default_mode("horror") == "fiction" and policy.default_mode("educational") == "factual"
    assert policy.MODES["scripture"]["research"] and not policy.MODES["fiction"]["research"]
    d = {"settings": {"genre": "horror", "story_mode": "inspired"}, "review": {"flags": ["death"]}}
    t = policy.disclaimer(d)
    assert "सच्ची घटनाओं से प्रेरित" in t["hi"] and "अंधविश्वास" in t["hi"] and "विचलित" in t["hi"]
    assert "60%" in policy.MODES["inspired"]["rule"] and "CHANGE the names" in policy.MODES["inspired"]["rule"]


def test_refused_topic_is_never_made(studio, monkeypatch):
    with pytest.raises(HTTPException, match="content rules"):
        projects.create(NewProject(topic="election rally story", duration_min=0.5, research=False,
                                   brief={"promise": "x", "safety": {"verdict": "refuse", "issues": ["politics"], "how_to_make_safe": ""}}))
    plan = strategist.plan("x")   # (the fake plan) - now a refusal arrives with the normal plan, no extra call
    monkeypatch.setattr(strategist, "plan", lambda *a, **k: {**plan, "safety": {"verdict": "refuse", "issues": ["communal conflict"], "how_to_make_safe": ""}})
    slug = projects.create(NewProject(topic="a riot story", duration_min=0.5, research=False))["slug"]
    import time
    for _ in range(200):
        d = storage.load(slug)
        if (d.get("job") or {}).get("state") == "error":
            break
        time.sleep(0.05)
    assert not d.get("script") and "communal conflict" in d["job"]["message"]      # stopped before any script


def test_a_short_disclaimer_opens_the_video_and_the_full_one_is_in_the_description(studio):
    slug = projects.create(NewProject(topic="उल्लू", duration_min=0.5, research=False, story_mode="inspired", disclaimer=True))["slug"]
    studio.to_review(slug)
    d = storage.load(slug)
    assert d["settings"]["story_mode"] == "inspired"
    assert 2.4 <= d["final"]["intro_seconds"] <= 8                  # one short line, before the story
    assert (project_dir(slug) / "work" / "disclaimer.png").exists()
    assert media.duration(project_dir(slug) / d["final"]["video"].split("?")[0]) > 2.4
    d = studio.finish(slug)
    assert "Disclaimer" in d["final"]["youtube"]["full_description"] and "सच्ची घटनाओं" in d["final"]["youtube"]["full_description"]
