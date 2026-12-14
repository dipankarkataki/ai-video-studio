"""DQ.2: shot type, angle and place are stored with each planned shot; repetitive framing is flagged per scene."""
import copy

from app.ai import llm
from app.pipeline import images, scenes
from app.studio import assembly_guide, continuity, framing, storage
from test_pe31 import library, make, web  # noqa: F401 - the imported names are pytest fixtures
from test_pe32 import planner
# ruff: noqa: F811


def shot(sid, kind=None, angle=None, people=("asha",), text="", **kw):
    return {"id": sid, "shot_type": kind, "angle": angle, "people_in_frame": list(people), "image_prompt_en": text, **kw}


def video(*shots_by_scene):
    return {"script": {"scenes": [{"id": i + 1, "shots": list(s)} for i, s in enumerate(shots_by_scene)]}}


def test_the_planner_is_asked_for_the_three_fields_and_they_are_stored(studio, library, web, monkeypatch):
    cid, _ = library
    asked = planner(monkeypatch)                                    # the real plan_shots over a fake model
    real = llm._json

    def answer(system, user, schema, **kw):
        got = real(system, user, schema, **kw)
        for sc in got["scenes"]:
            for i, sh in enumerate(sc["shots"]):
                sh.update(shot_type=("wide", "close_up", "sideways")[i % 3], angle="low", location="the village well")
        return got
    monkeypatch.setattr(llm, "_json", answer)
    slug = make(studio, cid, "a framed story")
    item = asked[0]["schema"]["properties"]["scenes"]["items"]["properties"]["shots"]["items"]
    assert {"shot_type", "angle", "location"} <= set(item["required"])
    assert item["properties"]["shot_type"]["enum"] == list(assembly_guide.SHOT_TYPES)
    shots = storage.all_shots(storage.load(slug))
    assert all({"shot_type", "angle", "location"} <= set(s) for s in shots)              # every shot has the fields
    assert shots[0]["shot_type"] == "wide" and shots[0]["angle"] == "low" and shots[0]["location"] == "the village well"
    assert all(s["shot_type"] in (None, *assembly_guide.SHOT_TYPES) for s in shots)      # nothing invented is kept
    plan = (storage.project_dir(slug) / "production" / "scene-plan.md").read_text(encoding="utf-8")
    assert "- Framing: wide · low · the village well" in plan
    assert web.get(f"/api/projects/{slug}/continuity-report").json()["framing"]["shots"] == len(shots)
    scenes._replan_scene(slug, storage.load(slug)["script"]["scenes"][0]["id"])
    assert storage.all_shots(storage.load(slug))[0]["shot_type"] == "wide"


def test_without_a_place_of_its_own_a_shot_takes_the_scenes():
    got = images.framing_fields({"ledger": {"location": "the market"}}, {"characters": []})
    assert got["location"] == "the market" and got["shot_type"] is None and got["angle"] is None


def test_only_known_framings_are_stored():
    got = images.framing_fields({"shot_type": "sideways", "angle": "upside_down", "location": "x" * 300}, {"characters": []})
    assert got["shot_type"] is None and got["angle"] is None and len(got["location"]) == 120


def test_older_plans_are_read_from_their_descriptions():
    for text, want in (("An extreme close-up of an eye", "extreme_close_up"), ("Close up of a lamp", "close_up"),
                       ("A wide establishing view", "wide"), ("Medium shot, waist up", "medium"), ("Asha waits", None)):
        assert framing.shot_type({"image_prompt_en": text}) == want, text
    for text, want in (("over-the-shoulder view", "over_shoulder"), ("POV down the well", "pov"), ("a bird's-eye view", "top_down"),
                       ("low angle", "low"), ("high-angle", "high"), ("at eye level", "eye_level")):
        assert framing.angle({"image_prompt_en": text}) == want, text
    assert framing.shot_type(shot("1a", "wide", text="close up")) == "wide"           # the stored field comes first


def test_repetitive_framing_is_flagged_per_scene():
    same = video([shot("1a", "wide", "low"), shot("1b", "wide", "low"), shot("1c", "close_up", "low")],
                 [shot("2a", "medium", "low"), shot("2b", "medium", "high"), shot("2c", "medium", "low"), shot("2d", "medium", "pov")],
                 [shot("3a", "wide", "low"), shot("3b", "close_up", "high"), shot("3c", "medium"), shot("3d", "extreme_close_up")],
                 [shot("4a", "wide", "low", ("asha",)), shot("4b", "wide", "low", ("dadu",))],
                 [shot("5a"), shot("5b"), shot("5c"), shot("5d")])
    before = copy.deepcopy(same)
    r = framing.check(same)
    notes = {s["scene"]: s["notes"] for s in r["scenes"]}
    assert notes[1] == ["Shots 1a and 1b are framed the same (same size, angle and people)"]
    assert notes[2] == ["4 of 4 shots are medium"]
    assert notes[3] == [] and notes[4] == [] and notes[5] == []                        # unknown framing is never flagged
    assert (r["shots"], r["known"]) == (17, 13) and same == before
    assert continuity.report(same)["framing"] == r
