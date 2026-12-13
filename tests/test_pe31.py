"""PE3.1: the channel's library of characters.

Whole videos over fake providers. Nothing leaves the computer."""
import copy
import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.ai import llm
from app.api import projects
from app.api.schemas import NewProject
from app.core import config
from app.pipeline import images
from app.studio import backup, characters, channels, dialogue, episodes, series, storage
from conftest import IMAGE_CALLS, fake_script
from test_takes import contents, sha
# ruff: noqa: F811 - the imported names are pytest fixtures

ASHA = {"id": "asha", "name": "आशा", "description_en": "a young woman with a red scarf", "gender": "female",
        "age": "young", "personality": "bright and curious"}


def story(*people):
    """A fake script writer whose story has these characters, each speaking."""
    def write(**k):
        write.asked.append(k)
        s = fake_script()
        s["characters"] = [copy.deepcopy(p) for p in people]
        for sc in s["scenes"]:
            sc["characters"] = [p["id"] for p in people]
            sc["beats"] = [{"kind": "line", "speaker": "narrator", "text_hi": "एक दिन की बात।", "emotion": ""}] + [
                {"kind": "line", "speaker": p["id"], "text_hi": "नमस्ते।", "emotion": ""} for p in people]
        return s
    write.asked = []
    return write


@pytest.fixture
def library(studio, monkeypatch, tmp_path):
    """A channel, and a finished video of it whose character can be saved."""
    monkeypatch.setattr(channels, "DIR", tmp_path / "_channels")
    cid = channels.save({"name": "Kahaniyan", "genre": "educational"})["id"]
    monkeypatch.setattr(llm, "generate_script", story(ASHA))
    from conftest import fake_plan_shots

    def in_frame(script, specs, **k):                       # the planner says who is in each picture
        got = fake_plan_shots(script, specs)
        for shots in got.values():
            for sh in shots:
                sh["people_in_frame"] = [c["id"] for c in script["characters"]]
        return got
    monkeypatch.setattr(llm, "plan_shots", in_frame)
    source = make(studio, cid, "the first story")
    return cid, source


def make(studio, cid, topic, **kw):
    slug = projects.create(NewProject(topic=topic, duration_min=0.5, research=False, channel_id=cid, **kw))["slug"]
    studio.to_review(slug)
    return slug


@pytest.fixture
def web(studio):
    from app import main
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as c:
        yield c


def character(slug, i=0):
    return storage.load(slug)["script"]["characters"][i]


def read(slug, rel) -> bytes:
    return (storage.project_dir(slug) / rel).read_bytes()


def saved(cid, eid) -> Path:
    return channels.DIR / cid / "characters" / eid


def no_new_text_calls(monkeypatch):
    """The real casting director, with the AI behind it set to fail if it is asked."""
    real_cast = dialogue.__dict__["_real_cast"]

    def never(*a, **k):
        raise AssertionError("an AI text call was made to reuse a saved character")
    monkeypatch.setattr(dialogue, "cast", real_cast)
    monkeypatch.setattr(llm, "_json", never)


dialogue._real_cast = dialogue.cast                  # taken before any fixture replaces it


def sheets_drawn(since=0):
    return [c for c in IMAGE_CALLS[since:] if "turnaround sheet" in c["prompt"] or "Expression sheet" in c["prompt"]]


# ------------------------------------------------------------------ importing

def test_a_character_is_saved_from_a_video_with_its_sheets_and_voice(library, web):
    cid, source = library
    listed = web.get(f"/api/channels/{cid}/character-sources").json()["videos"]
    assert listed[0]["slug"] == source and listed[0]["this_channel"]
    assert listed[0]["characters"] == [{"id": "asha", "name": "आशा", "has_sheet": True, "saved": False}]
    r = web.post(f"/api/channels/{cid}/characters/import", json={"project": source, "character": "asha"})
    assert r.status_code == 200, r.text
    e = r.json()
    c = character(source)
    assert e["name"] == "आशा" and e["description_en"] == ASHA["description_en"] and e["voice"] == c["voice"]
    assert e["gender"] == "female" and e["age"] == "young" and e["personality"] == ASHA["personality"]
    assert e["source"]["project"] == source and e["source"]["style"] == "Pixar-like 3D"
    assert (saved(cid, e["id"]) / e["sheet"]).read_bytes() == read(source, c["ref_image"])
    assert (saved(cid, e["id"]) / e["face"]).read_bytes() == read(source, c["face_image"])
    assert web.get(f"/api/channels/{cid}/characters").json()["characters"][0]["sheet_url"].endswith(e["sheet"])
    assert web.get(f"/api/channels/{cid}/character-sources").json()["videos"][0]["characters"][0]["saved"]


def test_saving_again_needs_your_yes_and_never_writes_over_a_sheet(library, web):
    cid, source = library
    first = characters.import_from(cid, source, "asha")
    before = (saved(cid, first["id"]) / first["sheet"]).read_bytes()
    r = web.post(f"/api/channels/{cid}/characters/import", json={"project": source, "character": "asha"})
    assert r.status_code == 409 and "already" in r.json()["detail"]
    (storage.project_dir(source) / character(source)["ref_image"]).write_bytes(b"\x89PNG a newer sheet")
    again = characters.import_from(cid, source, "asha", replace=True)
    assert again["id"] == first["id"] and again["sheet"] != first["sheet"] and len(characters.list_all(cid)) == 1
    assert (saved(cid, first["id"]) / first["sheet"]).read_bytes() == before          # the earlier sheet stays


def test_import_finds_the_sheets_in_the_episode_kit(library):
    cid, source = library
    c = character(source)
    episodes.save_kit(source)
    original = read(source, c["ref_image"])
    pdir = storage.project_dir(source)
    for f in list((pdir / "images").glob("char-*")) + list((pdir / "images").glob("face-*")):
        f.rename(f.with_suffix(".away"))                                   # only the kit is left
    e = characters.import_from(cid, source, "asha")
    assert (saved(cid, e["id"]) / e["sheet"]).read_bytes() == original


# ------------------------------------------------------------------ reusing

def saved_asha(cid, source, **changes):
    e = characters.import_from(cid, source, "asha")
    return characters.edit(cid, e["id"], {"voice": "Leda", "avoid": "glasses, modern clothes",
                                          "appearance": {"hair": "long black braid", "outfit": "red cotton scarf"}, **changes})


def test_a_new_video_reuses_the_character_and_voice_with_no_new_call(studio, library, monkeypatch):
    cid, source = library
    e = saved_asha(cid, source)
    # the writer invents its own id and description for the same name: the library wins
    writer = story({**ASHA, "id": "asha_girl", "description_en": "somebody else entirely"})
    monkeypatch.setattr(llm, "generate_script", writer)
    no_new_text_calls(monkeypatch)
    before = len(IMAGE_CALLS)
    slug = make(studio, cid, "a new story", character_ids=[e["id"]])
    c = character(slug)
    assert len(writer.asked) == 1 and "USE THESE EXISTING CHARACTERS" in writer.asked[0]["notes"]     # the one script call
    assert c["id"] == "asha" and c["library"] == "asha" and c["voice"] == "Leda" and c["voice_why"].endswith("library")
    assert c["description_en"] == "a young woman with a red scarf; Hair: long black braid; Signature outfit: red cotton scarf"
    d = storage.load(slug)
    assert all(sc["characters"] == ["asha"] and {b["speaker"] for b in sc["beats"]} >= {"asha"} for sc in d["script"]["scenes"])
    assert sheets_drawn(before) == []                                                # nothing drawn for the character
    assert read(slug, c["ref_image"]) == (saved(cid, e["id"]) / e["sheet"]).read_bytes()
    assert read(slug, c["face_image"]) == (saved(cid, e["id"]) / e["face"]).read_bytes()
    shots = [c for c in IMAGE_CALLS[before:] if "long black braid" in c["prompt"]]
    assert shots and all("Never show these - आशा: glasses, modern clothes." in c["prompt"] for c in shots)
    assert all(any(c["ref_image"] in r or "char-asha" in r for r in s["refs"]) for c in [character(slug)] for s in shots)


def test_a_saved_character_without_an_expression_sheet_costs_no_drawing(studio, library, monkeypatch):
    cid, source = library
    e = characters.import_from(cid, source, "asha")
    path = saved(cid, e["id"]) / "character.json"
    path.write_text(json.dumps({k: v for k, v in json.loads(path.read_text()).items() if k != "face"}))
    before = len(IMAGE_CALLS)
    slug = make(studio, cid, "another story", character_ids=[e["id"]])
    assert sheets_drawn(before) == [] and "face_image" not in character(slug)


def test_nothing_chosen_means_nothing_changes(studio, library):
    cid, source = library
    characters.import_from(cid, source, "asha")
    before = len(IMAGE_CALLS)
    slug = make(studio, cid, "an unrelated story")
    d = storage.load(slug)
    assert "library_cast" not in d and "library" not in character(slug) and len(sheets_drawn(before)) == 2
    assert "EXISTING CHARACTERS" not in d["settings"]["notes"] and not any("Never show" in c["prompt"] for c in IMAGE_CALLS)


def test_a_long_video_hands_the_cast_to_its_parts(studio, library, monkeypatch):
    cid, source = library
    e = saved_asha(cid, source)
    monkeypatch.setattr(series, "outline", lambda topic, minutes, n, *a, **k: [{"title_en": f"p{i}", "covers": "x"} for i in range(n)])
    main = projects.create(NewProject(topic="a very long story", duration_min=config.VIDEO_TARGET_MIN * 2, research=False,
                                      channel_id=cid, character_ids=[e["id"]]))["slug"]
    part = storage.load(main)["series"]["parts"][0]["slug"]
    studio.wait(part)
    d = storage.load(part)
    assert d["library_cast"][0]["voice"] == "Leda" and character(part)["library"] == "asha"
    assert read(part, d["library_cast"][0]["sheet"]) == (saved(cid, e["id"]) / e["sheet"]).read_bytes()
    assert "USE THESE EXISTING CHARACTERS" in d["settings"]["notes"]


# ------------------------------------------------------------------ the library never reaches back

def test_editing_or_removing_a_library_character_changes_no_video(studio, library, web):
    cid, source = library
    e = saved_asha(cid, source)
    used = make(studio, cid, "made with her", character_ids=[e["id"]])
    was = contents(source), contents(used)
    r = web.put(f"/api/channels/{cid}/characters/{e['id']}", json={"name": "आशा", "description_en": "an old man in blue", "voice": "Puck"})
    assert r.status_code == 200, r.text
    images.plan_chars_only(used, [])                                         # nothing to do, nothing re-read
    assert (contents(source), contents(used)) == was
    assert web.delete(f"/api/channels/{cid}/characters/{e['id']}").status_code == 200
    assert (contents(source), contents(used)) == was
    assert characters.list_all(cid) == []
    kept = list((channels.DIR / cid / "characters" / ".removed").rglob("sheet-*"))
    assert [sha(f.read_bytes()) for f in kept] == [sha((storage.project_dir(used) / storage.load(used)["library_cast"][0]["sheet"]).read_bytes())]
    web.delete(f"/api/channels/{cid}")
    assert (contents(source), contents(used)) == was


def test_a_backup_keeps_the_librarys_details_not_its_pictures(library):
    cid, source = library
    e = characters.import_from(cid, source, "asha")
    # the backup takes the whole channels folder, and the library lives inside it
    assert "workspace/channels" in [arc for _, arc in backup._sources()]
    assert saved(cid, e["id"]).is_relative_to(channels.DIR)
    assert ".json" not in backup.SKIP_EXT
    assert ".png" in backup.SKIP_EXT          # as for all media, backups keep the details, not the sheet pictures


# ------------------------------------------------------------------ refusals

@pytest.mark.parametrize("ids, channel, why", [(["nobody"], True, "no longer"), (["asha"], False, "channel"),
                                               (["../x"], True, "no longer")])
def test_a_choice_that_cannot_be_used_creates_nothing(library, ids, channel, why):
    cid, source = library
    characters.import_from(cid, source, "asha")
    before = sorted(p.name for p in storage.PROJECTS_DIR.iterdir())
    with pytest.raises(HTTPException) as e:
        projects.create(NewProject(topic="x y z", duration_min=0.5, channel_id=cid if channel else None, character_ids=ids))
    assert e.value.status_code == 400 and why in e.value.detail
    assert sorted(p.name for p in storage.PROJECTS_DIR.iterdir()) == before


def test_only_library_characters_can_be_reached(library, web):
    cid, source = library
    for eid in (".removed", "nobody"):
        assert web.delete(f"/api/channels/{cid}/characters/{eid}").status_code == 404, eid
    for eid in ("..", ".", "../..", "a/b", ""):                  # a web client collapses these, so asked directly
        with pytest.raises(FileNotFoundError):
            characters.remove(cid, eid)
    assert web.put(f"/api/channels/{cid}/characters/nobody", json={"name": "x"}).status_code == 404
    assert web.post(f"/api/channels/{cid}/characters/import", json={"project": "nope", "character": "asha"}).status_code == 404
    assert web.post(f"/api/channels/{cid}/characters/import", json={"project": source, "character": "nope"}).status_code == 404
    assert web.get("/api/channels/abcdefabcd/characters").status_code == 404
    assert (channels.DIR / cid / "channel.json").is_file()


def test_bad_values_are_refused(library, web):
    cid, source = library
    e = characters.import_from(cid, source, "asha")
    url = f"/api/channels/{cid}/characters/{e['id']}"
    assert web.put(url, json={"name": "आशा", "voice": "NoSuchVoice"}).status_code == 409
    r = web.put(url, json={"name": "आशा", "gender": "robot", "age": "ancient", "appearance": {"hair": "short", "wings": "two"}})
    got = r.json()
    assert got["gender"] == "" and got["age"] == "" and got["appearance"]["hair"] == "short" and "wings" not in got["appearance"]
    assert characters.get(cid, e["id"])["sheet"] == e["sheet"]                      # editing keeps the sheet


def test_two_library_characters_never_share_a_name(library, web):
    cid, source = library
    e = characters.import_from(cid, source, "asha")
    characters._write(cid, {**characters._read(cid, e["id"]), "id": "ravi", "name": "रवि"})
    r = web.put(f"/api/channels/{cid}/characters/ravi", json={"name": e["name"]})
    assert r.status_code == 409 and "already" in r.json()["detail"]
    assert characters.get(cid, "ravi")["name"] == "रवि"


def test_an_id_cannot_reach_a_folder_outside_the_library(library):
    cid, source = library
    outside = channels.DIR / cid / "elsewhere"                     # looks like a character, but is not in the library
    outside.mkdir()
    (outside / "character.json").write_text(json.dumps({"id": "elsewhere", "name": "x"}), encoding="utf-8")
    characters.import_from(cid, source, "asha")
    assert characters.get(cid, "../elsewhere") is None
    with pytest.raises(FileNotFoundError):
        characters.remove(cid, "../elsewhere")
    assert (outside / "character.json").is_file()


def test_the_library_itself_holds_a_video_to_six_characters(library):
    cid, source = library
    e = characters.import_from(cid, source, "asha")
    ids = [e["id"]] + [f"extra{i}" for i in range(6)]
    for i in ids[1:]:
        characters._write(cid, {**characters._read(cid, e["id"]), "id": i, "name": i})
    assert len(characters.chosen(cid, ids[:6])) == 6
    with pytest.raises(ValueError, match="up to 6"):
        characters.chosen(cid, ids)
