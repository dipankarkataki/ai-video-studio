"""M3: topic opportunity score, genre and length evidence, line rewrites, source reliability and subscriber rates."""
import pytest

from app.ai import llm
from app.api import projects
from app.api.schemas import NewProject
from app.intelligence import evidence, topics
from app.studio import channels, storage, trends, youtube
from test_pe31 import web  # noqa: F401 - a pytest fixture
# ruff: noqa: F811


@pytest.fixture
def channel(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(channels, "DIR", tmp_path / "_channels")
    return channels.save({"name": "K", "genre": "horror"})["id"]


DEMAND = {"genres": {"horror": {"opportunity": 80, "saturation": "open"}}}


def idea(genre="horror", crowding="open"):
    return {"genre": genre, "crowding": {"level": crowding}, "title_hi": "t"}


# ------------------------------------------------------------------ T13

def test_the_score_weighs_what_is_known_and_names_what_is_missing(channel):
    full = topics.score(idea(), channel, DEMAND, {"horror": {"videos_with_retention": 6, "avg_pct": 50.0}}, 40.0)
    assert full["score"] == round(100 * (0.35 * 0.8 + 0.25 * 1.0 + 0.2 * 1.0 + 0.2 * 0.625)) and full["confidence"] == "high"
    part = topics.score(idea(), channel, {}, {}, None)
    assert part["score"] == round(100 * (0.25 + 0.2) / 0.45) and part["confidence"] == "low"
    assert [i["source"] for i in part["inputs"] if i["value"] is None] == ["missing", "missing"]
    nothing = topics.score(idea(crowding="unknown"), None, {}, {}, None)
    assert nothing["score"] is None and nothing["confidence"] == "none"


def test_each_input_moves_the_score(channel):
    base = dict(cid=channel, demand=DEMAND, by_genre={"horror": {"videos_with_retention": 6, "avg_pct": 40.0}}, overall=40.0)
    value = lambda i=idea(), **kw: topics.score(i, **{**base, **kw})["score"]  # noqa: E731
    assert value() > value(idea(crowding="some")) > value(idea(crowding="crowded"))
    assert value() > value(demand={"genres": {"horror": {"opportunity": 20}}})
    assert value() > value(idea("comedy"), demand={"genres": {"comedy": {"opportunity": 80}}})
    assert value() > value(by_genre={"horror": {"videos_with_retention": 6, "avg_pct": 20.0}})


def test_ideas_are_listed_best_first_with_their_inputs(channel, monkeypatch, web):
    monkeypatch.setattr(trends, "demand", lambda: DEMAND)
    got = topics.scored([idea(crowding="crowded"), idea()], channel)
    assert [i["crowding"]["level"] for i in got] == ["open", "crowded"] and got[0]["opportunity"]["inputs"][0]["source"].startswith("demand map")


# ------------------------------------------------------------------ T14, T17

def test_subscribers_per_thousand_views():
    assert evidence.subs_per_1000(5, 2000) == 2.5 and evidence.subs_per_1000(0, 100) == 0
    for subs, views in ((None, 100), (3, 0), (3, None)):
        assert evidence.subs_per_1000(subs, views) is None


def test_evidence_is_per_genre_and_length_and_says_when_it_is_thin(studio, monkeypatch, web):
    figures = []
    for n in range(1, 7):
        slug, genre, minutes = f"v{n}", "horror" if n <= 5 else "comedy", 2 if n <= 2 else 10
        storage.create_project(slug, {"topic": slug, "stage": "done", "youtube_id": f"y{n}", "settings": {"genre": genre},
                                      "production": {"slug": slug, "title": slug, "genre": genre, "minutes": minutes, "approved_at": n, "usd": 1.0}})
        figures.append({"id": f"y{n}", "a": {"avg_pct": 30 + n, "views": 1000 * n, "subs": n}})
    figures[0]["a"].pop("subs")
    monkeypatch.setattr(youtube, "data", lambda: {"videos": figures})
    got = evidence.by_genre()
    by = {g["genre"]: g for g in got["genres"]}
    assert by["horror"]["videos"] == 5 and by["horror"]["views"] == 15000 and by["horror"]["confidence"] == "fair"
    assert by["horror"]["subs_per_1000"] == round(1000 * (2 + 3 + 4 + 5) / 14000, 2)          # only videos with both figures
    assert by["comedy"]["confidence"] == "low" and by["comedy"]["avg_pct"] == 36
    assert [(x["length"], x["videos"]) for x in got["lengths"]] == [("up to 3 min", 2), ("8 to 15 min", 4)]
    r = web.get("/api/grow").json()
    assert {g["genre"] for g in r["evidence"]["genres"]} == {"horror", "comedy"}
    assert r["evidence"]["videos"][0]["subs_per_1000"] is None and r["evidence"]["videos"][1]["subs_per_1000"] == 1.0


# ------------------------------------------------------------------ T15

def reviewed(studio, monkeypatch, line=None, **settings):
    def review(script, *a, **k):
        first = next(b for b in script["scenes"][0]["beats"] if b["kind"] == "line")
        return {"summary": "s", "issues": [], "flags": [], "impact": {"avg_view_percent": 40, "drop_risks": [
            {"scene_id": 1, "why": "slow", "fix": "tighten", "line_hi": line or first["text_hi"], "rewrite_hi": "कुएँ से चीख आई।"}]}}
    monkeypatch.setattr(llm, "review_script", review)
    slug = projects.create(NewProject(topic="a story", duration_min=0.5, research=False, **settings))["slug"]
    studio.wait(slug)
    return slug


def use(web, slug, index=0):
    return web.post(f"/api/projects/{slug}/review/rewrite", json={"index": index})


def test_a_suggested_line_is_used_only_on_your_click(studio, monkeypatch, web):
    slug = reviewed(studio, monkeypatch)
    before = storage.load(slug)["script"]["scenes"][0]
    assert "कुएँ से चीख आई।" not in before["narration_hi"]                     # nothing changed by itself
    r = use(web, slug)
    assert r.status_code == 200, r.text
    scene = storage.load(slug)["script"]["scenes"][0]
    assert "कुएँ से चीख आई।" in scene["narration_hi"] and len(scene["beats"]) == len(before["beats"] or [1])
    from app.api import autopilot
    assert autopilot._script_gate(storage.load(slug)) is not None             # the new words were never checked
    assert use(web, slug).status_code == 409                                  # that line is gone now
    assert use(web, slug, 5).status_code == 409


def test_a_line_that_no_longer_matches_or_an_old_check_is_refused(studio, monkeypatch, web):
    slug = reviewed(studio, monkeypatch, line="कोई और पंक्ति")
    r = use(web, slug)
    assert r.status_code == 409 and "no longer in the scene" in r.json()["detail"]
    other = reviewed(studio, monkeypatch)
    storage.update(other, lambda d: d.__setitem__("script_version", 9))
    assert "earlier draft" in use(web, other).json()["detail"]


def test_your_own_script_is_never_rewritten_for_you(studio, monkeypatch, web):
    slug = reviewed(studio, monkeypatch)
    storage.update(slug, lambda d: d["settings"].__setitem__("own_script", True))
    r = use(web, slug)
    assert r.status_code == 409 and "your own script" in r.json()["detail"]


def test_the_review_and_research_calls_ask_for_the_new_fields():
    risk = llm.REVIEW_SCHEMA["properties"]["impact"]["properties"]["drop_risks"]["items"]
    assert {"line_hi", "rewrite_hi"} <= set(risk["properties"]) and "rewrite_hi" not in risk["required"]
    fact = llm.RESEARCH_SCHEMA["properties"]["facts"]["items"]
    assert fact["properties"]["reliability"]["enum"] == ["verified", "interpretation", "tradition", "folklore", "unverified"]
    assert "reliability" in fact["required"]


def test_a_line_said_twice_is_left_for_you_to_edit(studio, monkeypatch, web):
    slug = reviewed(studio, monkeypatch)

    def twice(d):
        beats = d["script"]["scenes"][0]["beats"]
        d["script"]["scenes"][0]["beats"] = beats + [dict(beats[0])]
    storage.update(slug, twice)
    r = use(web, slug)
    assert r.status_code == 409 and "no longer in the scene" in r.json()["detail"]
