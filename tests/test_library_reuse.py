"""Reuse before generating: a picture of an earlier video is used only when it truly fits (same style, same place, almost the same
description, nobody in it, approved and inspected); the same voice line is reused across videos; agents are told to look first."""
from PIL import Image

from app.ai import picture_memory
from app.bhim import agents, skillbook
from app.pipeline import images, voice
from app.studio import library_reuse as lr
from app.studio import prefs, storage

STYLE = "Soft watercolour, muted ochre and teal, low evening light"
PROMPT = "An empty village road at dusk, a dry well beside a crooked neem tree, long shadows, dust in the air"
SETTING = "a village road at dusk: low sun, no electric lights"


def _shot(sid, prompt=PROMPT, setting=SETTING, people=(), extra=0, qa=None, status="done"):
    return {"id": sid, "scene": int(sid[0]), "part": ord(sid[1]) - 96, "image_prompt_en": prompt, "setting": setting, "people_in_frame": list(people),
            "extra_people": extra, "image_status": status, "qa": qa if qa is not None else {"ok": True},
            "focus": [{"label": "well", "x": 0.4, "y": 0.4, "w": 0.2, "h": 0.2}]}


def _video(slug, shots, stage="done", style=STYLE, genre="horror", picture=True):
    storage.create_project(slug, {"stage": stage, "topic": slug, "settings": {"genre": genre},
                                  "script": {"title_en": slug, "style_bible": style, "characters": [],
                                             "scenes": [{"id": 1, "shots": shots}]}})
    if picture:
        for s in shots:
            p = storage.image_file(slug, s)
            p.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (64, 36), (30, 60, 90)).save(p)


def test_a_picture_is_reused_only_when_everything_fits(studio):
    _video("old", [_shot("1a")])
    target = _shot("1a", prompt=PROMPT + ", slightly different crows overhead", extra=0)
    _video("new", [target], stage="images", picture=False)
    d = storage.load("new")
    pool = lr.candidates("new")
    assert [c["shot"] for c in pool] == ["1a"] and lr.best_match(d, d["script"]["scenes"][0]["shots"][0], pool, set())
    shot = d["script"]["scenes"][0]["shots"][0]
    assert lr.best_match(d, shot, pool, {("old", "1a")}) is None                       # one picture is used once
    assert lr.best_match(d, {**shot, "image_prompt_en": "A busy railway platform at noon with vendors"}, pool, set()) is None
    assert lr.best_match(d, {**shot, "setting": "inside a moving car at night"}, pool, set()) is None       # another place
    assert lr.best_match(d, {**shot, "people_in_frame": ["reema"]}, pool, set()) is None                  # people: never
    assert lr.best_match(d, {**shot, "extra_people": 5}, pool, set()) is None
    d["script"]["style_bible"] = "Glossy 3D render, neon colours"
    assert lr.best_match(d, shot, pool, set()) is None                                  # another look
    d["script"]["style_bible"], d["settings"]["genre"] = STYLE, "comedy"
    assert lr.best_match(d, shot, pool, set()) is None                                  # another kind of story


def test_pictures_that_are_not_approved_inspected_or_present_are_never_offered(studio):
    _video("draft", [_shot("1a")], stage="images")                                       # not approved yet
    _video("flagged", [_shot("1a", qa={"ok": False})])                                    # the inspector found a problem
    _video("peopled", [_shot("1a", people=["reema"])])
    _video("missing", [_shot("1a")], picture=False)                                      # the file is gone
    _video("pending", [_shot("1a", status="pending")])
    assert lr.candidates("elsewhere") == []
    _video("good", [_shot("1a")])
    assert [c["slug"] for c in lr.candidates("elsewhere")] == ["good"] and lr.candidates("good") == []


def test_generate_images_reuses_a_fitting_picture_and_draws_only_the_rest(studio, monkeypatch):
    _video("old", [_shot("1a")])
    _video("new", [_shot("1a"), _shot("1b", prompt="A close view of a rusted key lying on a stone step in rain", setting="a courtyard in rain")],
           stage="images", picture=False)
    for sid in ("1a", "1b"):
        storage.update("new", lambda x, sid=sid: storage.find_shot(x, sid).update(image=None, image_status="pending", qa={}))
    drawn = []
    monkeypatch.setattr(images, "_parallel", lambda slug, ids, fn, *a, **k: drawn.extend(ids))
    before = picture_memory.savings()["reuses"]
    images.generate_images("new", ["1a", "1b"])
    d = storage.load("new")
    s_a = storage.find_shot(d, "1a")
    assert drawn == ["1b"] and s_a["image_status"] == "done" and s_a["qa"]["reused_from"] == "old:1a"
    assert storage.image_file("new", s_a).exists() and s_a["focus"]
    assert picture_memory.savings()["reuses"] == before + 1
    assert any("reused the picture" in e["event"] for e in d["log"])


def test_the_setting_turns_library_reuse_off(studio, monkeypatch):
    _video("old", [_shot("1a")])
    _video("new", [_shot("1a")], stage="images", picture=False)
    storage.update("new", lambda x: (x["settings"].__setitem__("studio", {"REUSE_LIBRARY": False}),
                                     storage.find_shot(x, "1a").update(image=None, image_status="pending"))[1])
    drawn = []
    monkeypatch.setattr(images, "_parallel", lambda slug, ids, fn, *a, **k: drawn.extend(ids))
    images.generate_images("new", ["1a"])
    assert drawn == ["1a"] and prefs.BY_KEY["REUSE_LIBRARY"]["default"] is True


def test_the_same_voice_line_is_reused_across_videos_but_a_retake_is_new(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "SHARED_LINES", tmp_path / "voice-memory")
    for slug in ("a", "b"):
        storage.create_project(slug, {"stage": "voice", "topic": slug, "settings": {}})
    studio.tts_calls.clear()
    line = "रात के बारह बजे कुएं से आवाज़ आई।"
    voice._tts("a", line, "Kore", tmp_path / "1.wav", False)
    voice._tts("b", line, "Kore", tmp_path / "2.wav", False)                  # another video, same line, same voice
    assert len(studio.tts_calls) == 1 and (tmp_path / "2.wav").exists()
    voice._tts("b", line, "Puck", tmp_path / "3.wav", False)                  # another voice: new
    voice._tts("b", line, "Kore", tmp_path / "4.wav", True)                   # the creator asked for a new take
    assert len(studio.tts_calls) == 3


def test_agents_are_told_to_look_first_and_have_the_skill():
    assert "REUSE BEFORE YOU MAKE" in agents.AGENTS["media"]["role"]
    assert "reuse-before-generating" in {s["name"] for s in skillbook.catalog("media")}
    assert "reuse-before-generating" in {s["name"] for s in skillbook.catalog("content_writer")}
    assert "only reuse what fits" in skillbook.read("reuse-before-generating", "media")
