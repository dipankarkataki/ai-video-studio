"""Cinematic Semi-Realistic: a tenth picture style that reaches every step through the script's one style text,
without changing the nine styles before it or any saved project. Fake providers only: nothing here is paid."""
from pathlib import Path

from app.ai import llm
from app.api import approvals, projects
from app.api.schemas import NewProject
from app.pipeline import images
from app.studio import art_styles, cinema, storage
from conftest import IMAGE_CALLS, fake_plan_shots, fake_script
from test_pe31 import web  # noqa: F401 - a pytest fixture
# ruff: noqa: F811

ID = "cinematic_semi_realistic"
LOOK = art_styles.bible(ID)
ROOT = Path(__file__).resolve().parents[1]

NINE = ["realistic", "noir", "anime", "painted_anime", "animated_3d", "cartoon_2d", "graphic_novel", "watercolour",
        "devotional_art"]
BEFORE = {                     # the genre recommendations as they were, which must stay first and in this order
    "devotional": ("devotional_art", "realistic"), "educational": ("animated_3d", "cartoon_2d"),
    "history": ("realistic", "graphic_novel"), "horror": ("realistic", "graphic_novel", "anime"),
    "mystery": ("noir", "graphic_novel"), "fantasy": ("painted_anime", "anime", "animated_3d"),
    "scifi": ("anime", "realistic", "animated_3d"), "comedy": ("cartoon_2d", "animated_3d"),
    "kids": ("animated_3d", "watercolour", "painted_anime"), "motivational": ("realistic", "graphic_novel"),
    "drama": ("realistic", "anime", "painted_anime")}
ASHA = {"id": "asha", "name": "आशा", "description_en": "a 30-year-old woman, wheat-brown skin, oval face, long black "
        "braid, small scar on the left eyebrow, indigo cotton saree"}


def with_a_character(**k):
    s = fake_script(**k)
    s["characters"] = [dict(ASHA)]
    for sc in s["scenes"]:
        sc["characters"] = ["asha"]
    return s


def make(studio, **kw) -> str:
    slug = projects.create(NewProject(topic="a lamp at the gate", duration_min=0.5, research=False, **kw))["slug"]
    studio.wait(slug)
    return slug


def count(text: str, part: str) -> int:
    return text.count(part[:80])


# ---------------------------------------------------------------- the definition

def test_it_is_registered_with_a_stable_id_and_the_text_it_was_specified_with():
    label, about, look = art_styles.STYLES[ID]
    assert label == "Cinematic Semi-Realistic"
    assert about == "Believable human proportions, refined realistic textures and cinematic film aesthetics."
    assert look.startswith("Cinematic semi-realistic visual storytelling with believable human anatomy")
    assert "high-budget cinematic film with a restrained semi-realistic artistic treatment" in look
    assert art_styles.known(ID) == ID and list(art_styles.STYLES)[-1] == ID        # added after the nine


def test_what_it_must_not_look_like_is_part_of_the_style():
    for avoid in ("anime characteristics", "exaggerated cartoon features", "toy-like 3D rendering", "plastic skin",
                  "artificial facial proportions", "flat illustration aesthetics", "excessive visual stylisation"):
        assert avoid in LOOK.split("Avoid ", 1)[1]


def test_the_style_text_lives_in_one_place():
    marker = "restrained semi-realistic artistic treatment"
    found = [p for d in ("app", "static") for p in (ROOT / d).rglob("*") if p.suffix in (".py", ".js", ".html")
             and "__pycache__" not in p.parts and marker in p.read_text(encoding="utf-8", errors="ignore")]
    assert found == [ROOT / "app" / "studio" / "art_styles.py"]


def test_it_is_filmed_not_drawn(studio):
    """It gets the full film note and the photographic picture line, like Realistic, not the colours kept for drawn
    styles."""
    d = storage.load(make(studio, art_style=ID))
    shot = {"id": "1a", "scene": 1, "image_prompt_en": "a gate", "people_in_frame": []}
    assert cinema.FILM_NOTE in cinema.notes(d) and cinema.PICTURE_LINE in images._shot_prompt(d, shot, "a gate")


# ---------------------------------------------------------------- the nine before it, and genres

def test_the_nine_styles_are_unchanged():
    assert list(art_styles.STYLES)[:9] == NINE
    assert art_styles.STYLES["realistic"][0] == "Realistic" and art_styles.bible("noir").startswith("Photoreal neo-noir")
    assert all(ID not in art_styles.bible(s) and "semi-realistic" not in art_styles.bible(s) for s in NINE)


def test_genres_keep_their_recommendations_and_it_is_offered_where_it_fits():
    assert set(art_styles.BEST) == set(BEFORE)
    for genre, ids in art_styles.BEST.items():
        assert ids[:len(BEFORE[genre])] == BEFORE[genre]
    shown = {x["id"]: x for x in art_styles.public()}
    assert shown[ID]["best"] == []          # never pushed ahead of a genre's own first choice
    assert set(shown[ID]["also"]) == {"devotional", "history", "mystery", "fantasy", "motivational", "drama"}
    assert ID not in art_styles.BEST["kids"] and ID not in art_styles.BEST["comedy"]


def test_the_new_video_page_lists_it(studio, web):
    got = web.get("/api/system").json()["art_styles"]
    mine = next(x for x in got if x["id"] == ID)
    assert mine["label"] == "Cinematic Semi-Realistic" and mine["sample"] in (None, f"/static/img/styles/{ID}.jpg")
    assert [x["id"] for x in got][:9] == NINE


# ---------------------------------------------------------------- choosing it and keeping it

def test_choosing_it_for_a_new_video_tells_the_writer_and_sets_the_look(studio, monkeypatch):
    asked = []
    monkeypatch.setattr(llm, "generate_script", lambda **k: asked.append(k) or fake_script(**k))
    d = storage.load(make(studio, art_style=ID))
    assert d["settings"]["art_style"] == ID and d["script"]["style_bible"] == LOOK
    assert count(asked[-1]["notes"], LOOK) == 1 and d["settings"]["notes"] == ""


def test_the_choice_survives_a_reload_and_a_rewrite(studio, monkeypatch):
    slug = make(studio, art_style=ID)
    approvals_rewrite = __import__("app.pipeline.script", fromlist=["write_script"]).write_script
    approvals_rewrite(slug, feedback="shorter")
    d = storage.load(slug)
    assert d["settings"]["art_style"] == ID and d["script"]["style_bible"] == LOOK


def test_it_can_be_chosen_later_and_auto_puts_the_old_look_back(studio, web):
    slug = make(studio)
    assert web.post(f"/api/projects/{slug}/art-style", json={"art_style": ID}).json() == {"ok": True, "drawn": 0}
    assert storage.load(slug)["script"]["style_bible"] == LOOK
    web.post(f"/api/projects/{slug}/art-style", json={"art_style": ""})
    d = storage.load(slug)
    assert d["script"]["style_bible"] == "Pixar-like 3D" and d["settings"]["art_style"] == ""


def test_saved_projects_are_not_touched(studio):
    """A project saved before keeps its own style (or Auto) - nothing rewrites it when the studio loads it."""
    old = make(studio, art_style="realistic")
    auto = make(studio)
    before = (storage.project_dir(old) / "project.json").read_bytes(), (storage.project_dir(auto) / "project.json").read_bytes()
    storage.list_projects()
    for slug in (old, auto):
        storage.load(slug)
    after = (storage.project_dir(old) / "project.json").read_bytes(), (storage.project_dir(auto) / "project.json").read_bytes()
    assert before == after
    assert storage.load(old)["script"]["style_bible"] == art_styles.bible("realistic")
    assert storage.load(auto)["settings"]["art_style"] == ""


# ---------------------------------------------------------------- characters, shots, video, regeneration

def _to_pictures(studio, monkeypatch, plans=None) -> str:
    monkeypatch.setattr(llm, "generate_script", with_a_character)
    if plans is not None:
        monkeypatch.setattr(llm, "plan_shots", lambda script, specs, **k: plans.append(script) or fake_plan_shots(script, specs))
    slug = make(studio, art_style=ID)
    approvals.approve_script(slug)
    studio.wait(slug)
    approvals.approve_voice(slug)
    studio.wait(slug)
    return slug


def test_character_sheets_are_drawn_in_the_style_and_keep_the_identity(studio, monkeypatch):
    _to_pictures(studio, monkeypatch)
    sheet = next(c["prompt"] for c in IMAGE_CALLS if "turnaround sheet" in c["prompt"])
    faces = next(c["prompt"] for c in IMAGE_CALLS if "Expression sheet" in c["prompt"])
    for p in (sheet, faces):
        assert p.startswith(LOOK) and count(p, LOOK) == 1 and ASHA["description_en"] in p
    assert "front, three-quarter, side profile and back" in sheet and "even soft light" in sheet
    assert "neutral, happy, sad, afraid, angry, surprised" in faces


def test_changing_the_style_never_changes_who_a_character_is(studio, monkeypatch, web):
    slug = _to_pictures(studio, monkeypatch)
    who = storage.load(slug)["script"]["characters"]
    web.post(f"/api/projects/{slug}/art-style", json={"art_style": "anime"})
    web.post(f"/api/projects/{slug}/art-style", json={"art_style": ID})
    d = storage.load(slug)
    assert d["script"]["characters"] == who and d["script"]["style_bible"] == LOOK
    assert d["script"]["characters"][0]["ref_image"]          # the sheet already drawn is kept, not redrawn


def test_the_shot_planner_is_given_the_style(studio, monkeypatch):
    """The planner writes the picture and motion prompts; the clip is animated from the picture drawn in this style."""
    plans = []
    _to_pictures(studio, monkeypatch, plans)
    assert plans and plans[-1]["style_bible"] == LOOK


def test_every_shot_in_every_scene_uses_the_style_once_with_the_character(studio, monkeypatch):
    slug = _to_pictures(studio, monkeypatch)
    d = storage.load(slug)
    shots = storage.all_shots(d)
    assert len({s["scene"] for s in shots}) >= 2
    for sh in shots:
        p = images._shot_prompt(d, {**sh, "people_in_frame": ["asha"]}, sh["image_prompt_en"])
        assert p.startswith(LOOK) and count(p, LOOK) == 1
        assert "आशा" in p and "looks exactly like their character sheet" in p and cinema.PICTURE_LINE in p
        assert sh["motion_prompt_en"]                         # the video prompt comes from the same plan


def test_redrawing_one_shot_keeps_the_style_and_leaves_the_others(studio, monkeypatch):
    slug = _to_pictures(studio, monkeypatch)
    d = storage.load(slug)
    shots = storage.all_shots(d)
    images.generate_images(slug, [s["id"] for s in shots])
    before = {s["id"]: s["image"] for s in storage.all_shots(storage.load(slug))}
    target = shots[-1]["id"]
    IMAGE_CALLS.clear()
    images.regenerate_image(slug, target)
    assert len(IMAGE_CALLS) == 1 and IMAGE_CALLS[0]["prompt"].startswith(LOOK) and count(IMAGE_CALLS[0]["prompt"], LOOK) == 1
    after = {s["id"]: s["image"] for s in storage.all_shots(storage.load(slug))}
    assert {k: v for k, v in after.items() if k != target} == {k: v for k, v in before.items() if k != target}
