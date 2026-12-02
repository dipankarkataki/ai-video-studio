"""Quality upgrades from the research pass: free local picture checks (no redundancy), multi-angle character sheets
with an expression sheet, the continuity ledger, the variation guard, and what each video was made like."""
from PIL import Image

from app.ai import gemini, llm, local_checks
from app.pipeline import images
from app.studio import advisor, growth, storage, variation

REAL_PLAN_SHOTS = llm.plan_shots        # the studio fixture replaces it with a stub; one test needs the real one


def _pattern(path, kind="h", noise=0):
    """A picture with a clear brightness pattern: kind 'h' = bright to dark left to right, 'v' = top to bottom."""
    im = Image.new("L", (160, 90))
    px = im.load()
    for x in range(160):
        for y in range(90):
            px[x, y] = min(255, ((255 - x * 255 // 159) if kind == "h" else (255 - y * 255 // 89)) + (noise if (x + y) % 7 == 0 else 0))
    im.convert("RGB").save(path)
    return path


# ---------------------------------------------------------------- local picture checks

def test_a_near_copy_is_found_and_a_different_picture_is_not(tmp_path):
    a = _pattern(tmp_path / "a.png", "h")
    copy = _pattern(tmp_path / "copy.png", "h", noise=6)
    other = _pattern(tmp_path / "other.png", "v")
    flat = tmp_path / "flat.png"
    Image.new("RGB", (160, 90), (90, 90, 90)).save(flat)
    assert local_checks.near_duplicates(a, [("copy", copy), ("other", other)]) == ["copy"]
    assert local_checks.near_duplicates(flat, [("flat2", flat), ("a", a)]) == []     # nothing to compare in a flat picture
    assert local_checks.near_duplicates(a, [("gone", tmp_path / "missing.png")]) == []


def test_a_picture_like_another_shot_is_redrawn_once_with_a_different_framing(studio, monkeypatch):
    from app.api import approvals, projects
    from app.api.schemas import NewProject
    slug = projects.create(NewProject(topic="night drive", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    approvals.approve_script(slug); studio.wait(slug)
    approvals.approve_voice(slug); studio.wait(slug)
    shots = storage.all_shots(storage.load(slug))
    first, second = shots[0], shots[1]
    out1 = storage.image_file(slug, first)
    _pattern(out1, "h")
    storage.update(slug, lambda x: storage.find_shot(x, first["id"]).__setitem__("image_status", "done"))
    calls = []

    def draw(prompt, out, **k):
        calls.append(prompt)
        _pattern(out, "h" if len(calls) == 1 else "v")     # the first try copies shot 1, the redraw is different
    monkeypatch.setattr(gemini, "image", draw)
    images._render_image(slug, second["id"])
    assert len(calls) == 2 and "too similar to the picture of shot " + first["id"] in calls[1]
    qa = storage.find_shot(storage.load(slug), second["id"])["qa"]
    assert "too similar" in qa["auto_fixed"] and qa["ok"]


# ---------------------------------------------------------------- character sheets and the ledger

def _character_project(slug="cast"):
    storage.create_project(slug, {"stage": "images", "topic": "t", "settings": {}, "script": {
        "style_bible": "STYLE", "title_hi": "t", "scenes": [{"id": 1, "characters": ["reema"], "shots": []}],
        "characters": [{"id": "reema", "name": "Reema", "description_en": "a tall girl in a red shawl"}]}})
    return slug


def test_each_character_gets_a_turnaround_and_an_expression_sheet_drawn_from_it(studio):
    slug = _character_project()
    d = storage.load(slug)
    studio.image_calls.clear()
    images._draw_character(slug, d, d["script"]["characters"][0])
    prompts = [c["prompt"] for c in studio.image_calls]
    assert len(prompts) == 2
    assert "front, three-quarter, side profile and back" in prompts[0]
    assert "six head-and-shoulders portraits" in prompts[1]
    assert studio.image_calls[1]["refs"] and "character:Reema" in studio.image_calls[1]["refs"][0]   # same person
    c = storage.load(slug)["script"]["characters"][0]
    assert c["ref_image"].startswith("images/char-reema") and c["face_image"].startswith("images/face-reema")


def test_the_expression_sheet_can_be_switched_off(studio):
    slug = _character_project("cast2")
    d = storage.load(slug)
    d["settings"] = {"studio": {"EXPRESSION_SHEETS": False}}      # a video keeps the settings it was created with
    studio.image_calls.clear()
    images._draw_character(slug, d, d["script"]["characters"][0])
    assert len(studio.image_calls) == 1
    assert "face_image" not in storage.load(slug)["script"]["characters"][0]


def test_shots_use_the_expression_sheet_unless_a_crowd_of_references_would_dilute_it(tmp_path, monkeypatch):
    monkeypatch.setattr(images, "_p", lambda slug: tmp_path)
    for n in ("a", "b", "c"):
        (tmp_path / f"char-{n}.png").write_bytes(b"x")
        (tmp_path / f"face-{n}.png").write_bytes(b"x")
    d = {"script": {"style_bible": "S", "characters": [
        {"id": n, "name": n.upper(), "description_en": "d", "ref_image": f"char-{n}.png", "face_image": f"face-{n}.png"}
        for n in ("a", "b", "c")], "scenes": [{"id": 1, "characters": ["a", "b", "c"], "shots": []}]}}
    two = images._image_refs(d, "s", {"id": "1a", "people_in_frame": ["a", "b"]}, tmp_path / "o.png")
    assert [lab for lab, _ in two] == ["character:A", "character:B", "expressions:A", "expressions:B"]
    three = images._image_refs(d, "s", {"id": "1a", "people_in_frame": ["a", "b", "c"]}, tmp_path / "o.png")
    assert [lab for lab, _ in three] == ["character:A", "character:B", "character:C"]
    assert "EXPRESSION SHEET - A" in gemini.ref_caption("expressions:A")
    assert "CHARACTER SHEET - A" in gemini.ref_caption("character:A")


def test_the_continuity_ledger_travels_with_every_shot_and_into_the_prompt(monkeypatch):
    ledger = {"location": "the village well", "time_of_day": "night, moonlight only", "props": ["a rusty bucket"],
              "wardrobe": [{"character": "reema", "outfit": "a red shawl and a brass anklet"},
                           {"character": "bimal", "outfit": "a grey coat"}]}
    monkeypatch.setattr(llm, "_json", lambda *a, **k: {"scenes": [{"scene_id": 1, "ledger": ledger, "shots": [
        {"image_prompt_en": "x", "motion_prompt_en": "m", "narration_part": "n", "continuity": "", "people_in_frame": ["reema"],
         "extra_people": 0, "setting": "well"}]}]})
    out = REAL_PLAN_SHOTS({"characters": []}, [{"scene_id": 1, "narration_hi": "n", "visual_en": "v", "n_shots": 2}])
    assert len(out[1]) == 2 and all(s["ledger"] == ledger for s in out[1])        # padded shots keep it too
    d = {"script": {"style_bible": "S", "characters": [{"id": "reema", "name": "Reema", "description_en": "tall"},
                                                      {"id": "bimal", "name": "Bimal", "description_en": "short"}],
                    "scenes": [{"id": 1, "shots": []}]}}
    shot = {"id": "1a", "people_in_frame": ["reema"], "extra_people": 0, "setting": "well", "ledger": ledger}
    p = images._shot_prompt(d, shot, "Reema draws water")
    assert "the village well" in p and "a rusty bucket" in p and "Reema wears a red shawl" in p
    assert "grey coat" not in p                                    # Bimal isn't in this picture


# ---------------------------------------------------------------- variation guard

def _script_project(slug, text, scenes=4, channel="ch1"):
    storage.create_project(slug, {"stage": "script", "topic": slug, "settings": {"channel_id": channel}, "script_version": 1,
                                  "script": {"title_hi": slug, "scenes": [
                                      {"id": i + 1, "narration_hi": text if i == 0 else f"अलग बात {slug} {i} " * 12,
                                       "beats": [{"kind": "sfx", "sound_en": "knock"}]} for i in range(scenes)]}})
    return storage.load(slug)


def test_a_script_that_copies_the_channels_last_video_is_flagged(studio):
    opening = "रात के बारह बजे कुएं के अंदर से खटखट की आवाज़ आई और पूरा गाँव सहम गया " * 3
    _script_project("old", opening)
    new = _script_project("new", opening)
    keys = {t["key"] for t in variation.check(new)}
    assert "variation-open" in keys
    tips = advisor.review(new)
    assert any(t["key"] == "variation-open" and t["action"] for t in tips)       # one click asks for a different version


def test_a_fresh_script_or_another_channel_is_not_flagged(studio):
    _script_project("old", "रात के बारह बजे कुएं के अंदर से खटखट की आवाज़ आई और पूरा गाँव सहम गया " * 3)
    other = _script_project("other-topic", "समुद्र की गहराई में एक अजीब रोशनी चमकती है जिसे किसी ने कभी नहीं देखा " * 3)
    assert not [t for t in variation.check(other) if t["key"] in ("variation-open", "variation-text")]
    same_text_other_channel = _script_project("elsewhere", "रात के बारह बजे कुएं के अंदर से खटखट की आवाज़ आई और पूरा गाँव सहम गया " * 3,
                                              channel="ch2")
    assert variation.check(same_text_other_channel) == []


# ---------------------------------------------------------------- what a video was made like

def test_video_features_are_counted_from_the_project(studio):
    d = {"script": {"characters": [{"id": "a"}], "scenes": [
        {"id": 1, "scene_duration": 30, "narration_hi": "एक दो तीन चार",
         "beats": [{"kind": "sfx", "sound_en": "door"}, {"kind": "line", "speaker": "narrator", "text_hi": "x", "emotion": "whispering"},
                   {"kind": "line", "speaker": "a", "text_hi": "y"}],
         "shots": [{}, {}, {}]},
        {"id": 2, "scene_duration": 30, "narration_hi": "पाँच छह", "beats": [], "shots": [{}, {}, {}]}]}}
    f = growth.video_features(d)
    assert f["opens_with"] == "sound effect" and f["scenes"] == 2
    assert f["pictures_per_minute"] == 6.0 and f["sound_effects_per_minute"] == 1.0
    assert f["dialogue_share_pct"] == 50 and f["emotional_lines"] == 1 and f["opening_pictures"] == 3
    assert growth.video_features(None) == {}


def test_the_advisor_list_shrinks_as_drafts_improve_instead_of_growing():
    from app.pipeline import script as sp
    mk = lambda p, sev="warn", cat="language": {"scene_id": 1, "severity": sev, "category": cat, "problem": p, "suggestion": "x"}
    first = [mk(f"problem number {i} is different", "warn") for i in range(10)] + [mk("tiny polish", "info")]
    shown = sp.converge(first, [], [])
    assert len(shown) == 8                                           # the first check is capped
    applied = ["Apply these fixes: Scene 1: problem number 0 is different -> x"]
    again = [mk("problem number 0 is different"), mk("problem number 1 is different"), mk("small taste point", "info"),
             mk("graphic content for kids", "info", "safety"), mk("new real issue here", "important")]
    out = sp.converge(again, applied, shown)
    texts = [x["problem"] for x in out]
    assert "problem number 0 is different" not in texts              # already applied
    assert "problem number 1 is different" not in texts              # shown last time, not a new finding
    assert "small taste point" not in texts                          # polish is dropped after the first revision
    assert "new real issue here" in texts and "graphic content for kids" in texts
