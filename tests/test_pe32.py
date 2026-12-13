"""PE3.2: outfits, places and props as named variants.

The real shot planner runs over a fake model answer, so what it is asked and what is done with its answer are both
checked. Nothing leaves the computer."""
import json

import pytest

from app.ai import inspect, llm
from app.api import projects
from app.api.schemas import NewProject
from app.core import config
from app.pipeline import images, scenes
from app.studio import channels, characters, storage, world
from conftest import IMAGE_CALLS
from test_pe31 import ASHA, character, library, make, web  # noqa: F401 - the imported names are pytest fixtures
# ruff: noqa: F811

REAL_PLAN_SHOTS = llm.plan_shots        # the fixtures replace it with a stub

WEDDING = "a red silk sari with gold jewellery"
USUAL = "a plain green kurta"


def planner(monkeypatch, wardrobe=None, place=None, props=None, location="a village square"):
    """The real plan_shots, with a fake model answering `_json`. Returns what it was asked."""
    asked = []

    def answer(system, user, schema, **kw):
        specs = json.loads(user.split("Scenes:\n")[1])
        asked.append({"system": system, "user": user, "schema": schema})
        ledger = {"location": location, "time_of_day": "dusk", "props": ["a clay pot", "the old brass lamp"],
                  "wardrobe": wardrobe if wardrobe is not None else [{"character": "asha", "outfit": "jeans", "variant": ""}]}
        if "saved_place" in schema["properties"]["scenes"]["items"]["properties"]["ledger"]["properties"]:
            ledger["saved_place"] = place or {"name": "", "variant": ""}
            ledger["saved_props"] = props or []
        return {"scenes": [{"scene_id": s["scene_id"], "ledger": ledger, "shots": [
            {"image_prompt_en": f"asha waits {s['scene_id']}-{j}", "motion_prompt_en": "push in", "camera": "push_in",
             "narration_part": "x", "continuity": "", "people_in_frame": ["asha"], "extra_people": 0, "setting": ""}
            for j in range(s["n_shots"])]} for s in specs]}
    monkeypatch.setattr(llm, "plan_shots", REAL_PLAN_SHOTS)
    monkeypatch.setattr(llm, "_json", answer)
    return asked


@pytest.fixture
def wardrobe(library):
    """The library character with a usual outfit and a saved one; a saved place and prop."""
    cid, source = library
    e = characters.import_from(cid, source, "asha")
    characters.edit(cid, e["id"], {"appearance": {"outfit": USUAL}, "outfits": [{"name": "wedding", "description": WEDDING}]})
    world.save(cid, {"kind": "location", "name": "the old well", "description": "a stone well under a neem tree",
                     "variants": [{"name": "after rain", "description": "wet stones and puddles round the well"}]})
    world.save(cid, {"kind": "prop", "name": "brass lamp", "description": "a dented brass lamp with a red thread"})
    return cid


def plan_of(slug):
    return storage.all_shots(storage.load(slug))[0]


def shot_prompt(slug):
    d = storage.load(slug)
    shot = plan_of(slug)
    return images._shot_prompt(d, shot, shot["image_prompt_en"])


def video(studio, cid, topic="a second story", **kw):
    kw.setdefault("character_ids", ["asha"])
    return make(studio, cid, topic, **kw)


# ------------------------------------------------------------------ the library

def test_places_props_and_outfits_are_saved_edited_and_moved_aside(library, web):
    cid, source = library
    url = f"/api/channels/{cid}/world"
    r = web.post(url, json={"kind": "location", "name": "the old well", "description": "a stone well",
                            "variants": [{"name": "after rain", "description": "wet stones"}]})
    assert r.status_code == 200, r.text
    eid = r.json()["id"]
    for bad in ({"kind": "location", "name": "THE OLD WELL", "description": "again"},
                {"kind": "castle", "name": "x", "description": "y"},
                {"kind": "prop", "name": "lamp", "description": "brass", "variants": [{"name": "lit", "description": ""}]},
                {"kind": "prop", "name": "lamp", "description": "brass",
                 "variants": [{"name": "lit", "description": "a"}, {"name": "Lit", "description": "b"}]}):
        assert web.post(url, json=bad).status_code == 409, bad
    r = web.put(f"{url}/{eid}", json={"name": "the old well", "description": "a mossy stone well"})
    assert r.json()["kind"] == "location" and r.json()["variants"][0]["name"] == "after rain"      # kept when not sent
    assert web.delete(f"{url}/{eid}").status_code == 200
    assert web.get(url).json()["entries"] == []
    assert len(list((channels.DIR / cid / "world" / ".removed").glob(f"{eid}-*.json"))) == 1        # moved, not deleted
    for eid_ in ("abcdefabcd", ".removed", "nobody"):
        assert web.delete(f"{url}/{eid_}").status_code == 404, eid_
    with pytest.raises(FileNotFoundError):
        world.remove(cid, "../channel")
    assert (channels.DIR / cid / "channel.json").is_file()

    e = characters.import_from(cid, source, "asha")
    one = f"/api/channels/{cid}/characters/{e['id']}"
    r = web.put(one, json={"name": "आशा", "outfits": [{"name": "wedding", "description": WEDDING}]})
    assert r.json()["outfits"] == [{"name": "wedding", "description": WEDDING}]
    assert web.put(one, json={"name": "आशा"}).json()["outfits"]                                    # not sent: kept
    assert characters.import_from(cid, source, "asha", replace=True)["outfits"]                    # an update keeps them
    assert web.put(one, json={"name": "आशा", "outfits": [{"name": "wedding", "description": ""}]}).status_code == 409


def test_a_channel_keeps_a_bounded_number_of_places(library):
    cid, _ = library
    for i in range(world.MAX_ENTRIES):
        world.save(cid, {"kind": "prop", "name": f"thing {i}", "description": "x"})
    with pytest.raises(ValueError, match="up to"):
        world.save(cid, {"kind": "prop", "name": "one too many", "description": "x"})
    world.save(cid, {"kind": "location", "name": "a place", "description": "x"})          # places are counted apart


# ------------------------------------------------------------------ planning

def test_without_anything_saved_the_planner_is_asked_exactly_as_before(studio, library, monkeypatch):
    cid, _ = library
    asked = planner(monkeypatch)
    slug = make(studio, cid, "plain story")
    assert "library_world" not in storage.load(slug)
    assert all(a["schema"] is llm.SHOTS_SCHEMA and "SAVED" not in a["user"] for a in asked)
    assert plan_of(slug)["ledger"]["wardrobe"][0]["outfit"] == "jeans"                   # nothing to compare it with


def test_a_named_variant_is_used_in_the_one_planning_call(studio, wardrobe, monkeypatch):
    asked = planner(monkeypatch, wardrobe=[{"character": "asha", "outfit": "something red", "variant": "Wedding"}],
                    place={"name": "The Old Well", "variant": "after rain"}, props=[{"name": "brass lamp", "variant": ""}])
    seen = []
    monkeypatch.setattr(inspect, "check", lambda picture, prompt, *a, **k: seen.append(prompt) or
                        {"ok": True, "problems": [], "fix": "", "focus": []})
    slug = video(studio, wardrobe)
    assert len(asked) == 1
    user = asked[0]["user"]
    assert f"«wedding» = {WEDDING}" in user and "«after rain»" in user and "«brass lamp»" in user and USUAL in user
    led = plan_of(slug)["ledger"]
    assert led["wardrobe"] == [{"character": "asha", "outfit": WEDDING, "variant": "wedding"}]
    assert led["location"] == "the old well: wet stones and puddles round the well"
    assert led["place"] == {"name": "the old well", "variant": "after rain"} and led["planner_wrote_location"] == "a village square"
    assert led["props"] == ["brass lamp: a dented brass lamp with a red thread", "a clay pot"]        # no second lamp
    prompt = shot_prompt(slug)
    assert f"Signature outfit: {WEDDING}" in prompt and f"Signature outfit: {USUAL}" not in prompt
    assert "NOT the clothes on their sheet" in prompt
    drawn = [c["prompt"] for c in IMAGE_CALLS if "Deliberate change" in c["prompt"]]
    assert drawn and all(WEDDING in p for p in drawn)
    assert seen and all("Deliberate, not a mismatch" in p and WEDDING in p for p in seen)        # or it would redraw
    plan = (storage.project_dir(slug) / "production" / "scene-plan.md").read_text(encoding="utf-8")
    assert "Changed on purpose: आशा wears «wedding»; the old well «after rain»" in plan


@pytest.mark.parametrize("asked_for", ["", "a space suit"])
def test_anything_else_is_compared_with_the_usual_look(studio, wardrobe, monkeypatch, asked_for):
    planner(monkeypatch, wardrobe=[{"character": "asha", "outfit": "jeans", "variant": asked_for}],
            place={"name": "a place nobody saved", "variant": ""}, props=[{"name": "unknown thing", "variant": ""}])
    seen = []
    monkeypatch.setattr(inspect, "check", lambda picture, prompt, *a, **k: seen.append(prompt) or
                        {"ok": True, "problems": [], "fix": "", "focus": []})
    slug = video(studio, wardrobe)
    led = plan_of(slug)["ledger"]
    assert led["wardrobe"] == [{"character": "asha", "outfit": USUAL, "planner_wrote": "jeans"}]
    assert led["location"] == "a village square" and "place" not in led and "saved_props" not in led
    assert "Deliberate" not in shot_prompt(slug) and seen and not any("Deliberate" in p for p in seen)
    plan = (storage.project_dir(slug) / "production" / "scene-plan.md").read_text(encoding="utf-8")
    assert "The saved look was used instead of: आशा: jeans" in plan


def test_editing_the_library_changes_no_video(studio, wardrobe, monkeypatch):
    planner(monkeypatch)
    slug = video(studio, wardrobe)
    before = (storage.project_dir(slug) / "project.json").read_bytes()
    entry = next(e for e in world.list_all(wardrobe) if e["kind"] == "location")
    world.save(wardrobe, {"name": "the new well", "description": "painted blue", "variants": []}, entry["id"])
    for e in world.list_all(wardrobe):
        world.remove(wardrobe, e["id"])
    characters.edit(wardrobe, "asha", {"outfits": []})
    assert (storage.project_dir(slug) / "project.json").read_bytes() == before
    assert "wedding" in world.planner_block(storage.load(slug))          # the video still offers its own copy


def test_planning_a_scene_again_uses_the_saved_wording_too(studio, wardrobe, monkeypatch):
    asked = planner(monkeypatch)
    slug = video(studio, wardrobe)
    n = len(asked)
    scene = storage.load(slug)["script"]["scenes"][0]["id"]
    scenes._replan_scene(slug, scene)
    assert len(asked) == n + 1 and "«the old well»" in asked[-1]["user"]
    assert plan_of(slug)["ledger"]["wardrobe"][0] == {"character": "asha", "outfit": USUAL, "planner_wrote": "jeans"}


def test_a_long_video_hands_outfits_and_places_to_its_parts(studio, wardrobe, monkeypatch):
    from app.studio import series
    monkeypatch.setattr(series, "outline", lambda topic, minutes, n, *a, **k: [{"title_en": f"p{i}", "covers": "x"} for i in range(n)])
    main = projects.create(NewProject(topic="a very long story", duration_min=config.VIDEO_TARGET_MIN * 2, research=False,
                                      channel_id=wardrobe, character_ids=["asha"]))["slug"]
    d = storage.load(main)
    assert sorted(e["name"] for e in d["library_world"]) == ["brass lamp", "the old well"]
    part = next(p["slug"] for p in d["series"]["parts"] if p["slug"])
    studio.wait(part)
    p = storage.load(part)
    assert p["library_world"] == d["library_world"] and p["library_cast"][0]["outfits"][0]["name"] == "wedding"
    assert ASHA["id"] == character(part)["library"]
