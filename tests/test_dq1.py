"""DQ.1: the screenplay structure of long stories - planned in code, asked for and checked inside the calls that
already happen, shown before the script is approved."""
import copy

from app.ai import llm
from app.api import projects
from app.api.schemas import NewProject
from app.core import config
from app.studio import series, storage, structure
from conftest import fake_script
from test_pe31 import web  # noqa: F401 - a pytest fixture
# ruff: noqa: F811

REAL_SCRIPT, REAL_REVIEW = llm.generate_script, llm.review_script      # the fixtures replace them with stubs

FOUND = {"turns": [{"name": "Climax confrontation", "found": False, "scene_id": 0, "note": "none"}],
         "arcs": [{"character": "आशा", "want": "the truth", "change": "learns it", "resolved": True}]}


def line(speaker, n=10):
    return {"kind": "line", "speaker": speaker, "text_hi": " ".join(["शब्द"] * n), "emotion": ""}


def draft(scenes, genre="horror", minutes=12):
    names = {"asha": "आशा", "dadu": "दादू"}
    return {"settings": {"genre": genre, "duration_min": minutes},
            "script": {"characters": [{"id": i, "name": n} for i, n in names.items()],
                       "scenes": [{"id": i + 1, "beats": beats} for i, beats in enumerate(scenes)]}}


def model(monkeypatch):
    """The real script writer and reviewer over a fake model. Returns what each was asked."""
    asked = []

    def answer(system, user, schema, **kw):
        if not {"scenes", "summary"} & set(schema.get("properties", {})):      # other checks (the topic's safety)
            return {"verdict": "ok"}
        asked.append({"user": user, "schema": schema})
        if "summary" in schema["properties"]:
            out = {"summary": "fine", "issues": [], "flags": [], "impact": {}}
            if "structure" in schema["properties"]:
                out["structure"] = copy.deepcopy(FOUND)
            return out
        return fake_script()
    monkeypatch.setattr(llm, "generate_script", REAL_SCRIPT)
    monkeypatch.setattr(llm, "review_script", REAL_REVIEW)
    monkeypatch.setattr(llm, "_json", answer)
    return asked


def new(studio, minutes, genre="horror"):
    slug = projects.create(NewProject(topic=f"a {genre} story of {minutes}", duration_min=minutes, research=False, genre=genre))["slug"]
    studio.wait(slug)
    return slug


# ------------------------------------------------------------------ the plan

def test_only_long_stories_get_a_plan():
    assert structure.plan(9.9, "horror") is None
    assert structure.plan(18, "educational") is None
    p = structure.plan(20, "horror")
    assert [(a["from"], a["to"]) for a in p["acts"]] == [("0:00", "5:00"), ("5:00", "12:00"), ("12:00", "20:00")]
    assert [t["at"] for t in p["turns"]] == ["1:36", "5:00", "10:48", "15:00", "19:24"] and p["whole"]


def test_each_part_of_a_long_video_gets_its_share():
    first, last = structure.plan(20, "horror", (0, 1 / 3)), structure.plan(20, "horror", (2 / 3, 1))
    assert [a["name"][:5] for a in first["acts"]] == ["Act 1", "Act 2"] and [t["at"] for t in first["turns"]] == ["1:36", "5:00"]
    assert [t["name"].split()[0] for t in last["turns"]] == ["The", "Ending"] and not last["whole"]
    assert "only 13:20-20:00" in structure.brief(last) and "only" not in structure.brief(structure.plan(20, "horror"))
    assert structure.brief(None) == ""


# ------------------------------------------------------------------ what is counted

def test_dialogue_share_arcs_and_long_narration_are_counted():
    good = draft([[line("narrator"), line("asha"), line("dadu")] for _ in range(6)])
    c = structure.check(good, structure.for_project(good))
    assert c["notes"] == [] and c["dialogue_share"] == 0.67 and [x["name"] for x in c["characters"]] == ["आशा", "दादू"]
    quiet = draft([[line("narrator", 100), line("narrator", 100)] for _ in range(3)] + [[line("asha", 5)]])
    notes = " | ".join(structure.check(quiet, structure.for_project(quiet))["notes"])
    assert "Characters say" in notes and "narrator speaks alone for about 4:50" in notes and "from scene 1" in notes
    dropped = draft([[line("dadu"), line("asha")], [line("dadu"), line("asha")], [line("asha")], [line("asha")], [line("asha")],
                     [line("asha")]])
    assert "दादू does not speak after scene 2" in " | ".join(structure.check(dropped, structure.for_project(dropped))["notes"])
    late = draft([[line("asha")] for _ in range(5)] + [[line("dadu"), line("asha")]])
    assert "दादू first speaks in scene 6" in " | ".join(structure.check(late, structure.for_project(late))["notes"])


# ------------------------------------------------------------------ inside the calls that already happen

def test_the_structure_goes_into_the_script_and_review_calls_and_shows_before_approval(studio, web, monkeypatch):
    asked = model(monkeypatch)
    slug = new(studio, 12)
    assert len(asked) == 2                                                     # one script, one review: no extra call
    assert "SCREENPLAY STRUCTURE" in asked[0]["user"] and "Act 3" in asked[0]["user"]
    assert "REPORT in 'structure'" in asked[1]["user"] and "structure" in asked[1]["schema"]["required"]
    assert "structure" not in llm.REVIEW_SCHEMA["properties"]                  # the shared schema is not changed
    d = storage.load(slug)
    assert d["stage"] == "script" and d["review"]["structure"] == FOUND
    v = web.get(f"/api/projects/{slug}/structure").json()
    assert v["applies"] and v["review"] == FOUND and v["review_is_current"] and v["plan"]["minutes"] == 12
    assert v["check"]["scenes"] == len(d["script"]["scenes"])
    assert len(asked) == 2                                                     # looking costs nothing


def test_short_and_factual_videos_are_asked_exactly_as_before(studio, web, monkeypatch):
    asked = model(monkeypatch)
    for minutes, genre in ((3, "horror"), (12, "educational")):
        slug = new(studio, minutes, genre)
        assert web.get(f"/api/projects/{slug}/structure").json() == {"applies": False}
    assert not any("SCREENPLAY STRUCTURE" in a["user"] for a in asked)
    assert all(a["schema"] is llm.REVIEW_SCHEMA for a in asked if "summary" in a["schema"]["properties"])


def test_a_video_in_parts_plans_across_the_parts(studio, monkeypatch):
    seen = {}

    def outline(topic, minutes, n, genre, notes, channel_brief, episodes=False):
        seen["notes"] = notes
        return [{"title_en": f"p{i}", "covers": "x"} for i in range(n)]
    monkeypatch.setattr(series, "outline", outline)
    asked = model(monkeypatch)
    main = projects.create(NewProject(topic="a very long ghost story", duration_min=config.VIDEO_TARGET_MIN + 3, research=False,
                                      genre="horror"))["slug"]
    assert "SCREENPLAY STRUCTURE" in seen["notes"] and "Act 2" in seen["notes"]
    part = storage.load(main)["series"]["parts"][0]["slug"]
    studio.wait(part)
    p = structure.for_project(storage.load(part))
    assert not p["whole"] and p["from"] == "0:00" and p["minutes"] == config.VIDEO_TARGET_MIN + 3
    assert "This script is only 0:00-" in asked[0]["user"]
