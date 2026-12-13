"""PE3.3: the continuity report. It reads the inspector's findings and the shot ledgers and changes nothing."""
import copy

from app.ai import inspect
from app.studio import continuity, storage
from conftest import IMAGE_CALLS
from test_pe31 import library, make, web  # noqa: F401 - the imported names are pytest fixtures
from test_takes import contents
# ruff: noqa: F811

CLEAN = {"ok": True, "problems": [], "fix": "", "focus": []}


def verdict(kind, detail, who=""):
    return {"ok": False, "problems": [{"kind": kind, "detail": detail, "who": who}], "fix": f"{kind.replace('_', ' ')}: {detail}",
            "focus": []}


def video(shots_by_scene, characters=("asha", "dadu"), **extra):
    names = {"asha": "आशा", "dadu": "दादू"}
    return {"slug": "v", "script": {"characters": [{"id": c, "name": names[c]} for c in characters], "scenes": [
        {"id": i + 1, "characters": list(characters), "shots": shots} for i, shots in enumerate(shots_by_scene)]}, **extra}


def shot(sid, people=("asha",), problems=(), outfit=None, location="the well", **kw):
    wear = [{"character": "asha", "outfit": outfit}] if outfit else []
    return {"id": sid, "people_in_frame": list(people), "image_status": "done", "image": f"images/{sid}.png",
            "qa": {"ok": not problems, "checked": True, "problems": list(problems)},
            "ledger": {"location": location, "wardrobe": wear}, **kw}


def test_findings_are_recorded_by_shot_character_and_place():
    d = video([[shot("1a", ("asha", "dadu"), [{"kind": "character_mismatch", "detail": "short hair", "who": "आशा"}]),
                shot("1b", problems=[{"kind": "out_of_place", "detail": "a car"}])],
               [shot("2a", ("dadu",), [{"kind": "duplicate_person", "detail": "twice"}], location="the market"),
                shot("2b", problems=[{"kind": "text_in_image", "detail": "a sign"}])]])
    before = copy.deepcopy(d)
    r = continuity.report(d)
    assert d == before                                                   # a report changes nothing
    assert [(f["shot"], f["kind"], f["characters"]) for f in r["findings"]] == [
        ("1a", "character_mismatch", ["आशा"]),                           # only the one the inspector named
        ("1b", "out_of_place", []), ("2a", "duplicate_person", ["दादू"])]  # text in a picture is not continuity
    assert {p["name"]: (p["shots"], p["mismatches"]) for p in r["characters"]} == {"आशा": (3, 1), "दादू": (2, 1)}
    assert {p["name"]: (p["scenes"], p["mismatches"]) for p in r["places"]} == {"the well": ([1, 2], 2), "the market": ([2], 1)}
    assert (r["shots"], r["checked"], r["not_checked"]) == (4, 4, 0)


def test_pictures_nobody_looked_at_are_counted_as_such():
    d = video([[shot("1a"), shot("1b", qa={"ok": True, "checked": False}), shot("1c", qa={"ok": True, "reused_from": "x"}),
                shot("1d", qa={}), shot("1e", image_status="pending"),
                shot("1f", qa={"ok": False, "fix": "character mismatch: another face"})]])       # an older record
    r = continuity.report(d)
    assert (r["shots"], r["checked"], r["not_checked"]) == (6, 2, 4)
    assert [(f["shot"], f["detail"]) for f in r["findings"]] == [("1f", "another face")]


def test_unexplained_outfit_changes_between_scenes_are_listed():
    saved = shot("3a", outfit="a red sari")
    saved["ledger"]["wardrobe"][0]["variant"] = "wedding"
    replaced = shot("4a", outfit="a green kurta")
    replaced["ledger"]["wardrobe"][0]["planner_wrote"] = "jeans"
    d = video([[shot("1a", outfit="a green kurta")], [shot("2a", outfit="The green kurta.")], [saved], [replaced],
               [shot("5a", outfit="a blue coat")]])
    changes = continuity.report(d)["changes"]
    assert [(c["kind"], c["shot"]) for c in changes] == [("replaced", "4a"), ("outfit", "5a")]
    assert "blue coat" in changes[1]["detail"] and "scene 1" in changes[1]["detail"]


def test_an_episode_is_compared_with_the_ones_before_it(studio):
    def save(slug, outfit, prev=None):
        storage.create_project(slug, {"topic": slug})
        d = video([[shot("1a", outfit=outfit)]])
        storage.update(slug, lambda x: x.update(script={**d["script"], "title_hi": slug},
                                                **({"episode": {"prev": prev}} if prev else {})))
    save("one", "a green kurta")
    save("two", None, prev="one")                       # no outfit noted: look further back
    save("three", "a yellow sari", prev="two")
    changes = continuity.report(storage.load("three"))["changes"]
    assert len(changes) == 1 and changes[0]["kind"] == "episode" and "«one»" in changes[0]["detail"]
    save("four", "a yellow sari", prev="three")
    assert continuity.report(storage.load("four"))["changes"] == []         # the nearest one counts


def test_a_drawn_video_records_what_the_inspector_found_and_the_report_costs_nothing(studio, library, web, monkeypatch):
    cid, _ = library
    seen = []

    def look(picture, *a, **k):
        seen.append(picture.name)
        return verdict("character_mismatch", "another face", "आशा") if "part-001" in picture.name or "image-test" in picture.name else dict(CLEAN)
    monkeypatch.setattr(inspect, "check", look)
    slug = make(studio, cid, "a second story")
    d = storage.load(slug)
    qa = [s["qa"] for s in storage.all_shots(d)]
    assert all(q["checked"] for q in qa) and qa[0]["problems"] == [{"kind": "character_mismatch", "detail": "another face", "who": "आशा"}]
    calls, pictures, files = len(seen), len(IMAGE_CALLS), contents(slug)
    r = web.get(f"/api/projects/{slug}/continuity-report")
    assert r.status_code == 200 and r.json()["findings"] and r.json()["findings"][0]["characters"] == ["आशा"]
    assert (len(seen), len(IMAGE_CALLS), contents(slug)) == (calls, pictures, files)
    assert web.get("/api/projects/nope/continuity-report").status_code == 404


def test_a_video_with_no_script_has_an_empty_report():
    r = continuity.report({"slug": "v"})
    assert r["shots"] == 0 and r["findings"] == [] and r["characters"] == []
