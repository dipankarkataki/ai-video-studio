"""Picture styles: the chosen look is what every picture is drawn with, and Auto leaves the genre's own."""
from app.ai import llm
from app.api import projects
from app.api.schemas import NewProject
from app.studio import art_styles, genres, storage
from conftest import IMAGE_CALLS, fake_script
from test_pe31 import web  # noqa: F401 - a pytest fixture
# ruff: noqa: F811


def make(studio, **kw) -> str:
    slug = projects.create(NewProject(topic="a lamp at the gate", duration_min=0.5, research=False, **kw))["slug"]
    studio.wait(slug)
    return slug


def test_every_genre_has_a_recommendation_and_every_style_a_look(monkeypatch, tmp_path):
    monkeypatch.setattr(art_styles, "SAMPLES", tmp_path)
    assert set(art_styles.BEST) == set(genres.GENRES)
    assert all(ids and set(ids) <= set(art_styles.STYLES) for ids in art_styles.BEST.values())
    assert all(label and about and len(look) > 60 for label, about, look in art_styles.STYLES.values())
    shown = {x["id"]: x for x in art_styles.public()}
    assert "horror" in shown["realistic"]["best"] and "horror" in shown["anime"]["also"] and shown["anime"]["sample"] is None
    (tmp_path / "anime.jpg").write_bytes(b"x")
    assert {x["id"]: x["sample"] for x in art_styles.public()}["anime"].endswith("anime.jpg")


def test_the_chosen_style_is_the_look_of_the_script_and_the_writer_is_told(studio, monkeypatch):
    asked = []
    monkeypatch.setattr(llm, "generate_script", lambda **k: asked.append(k) or fake_script(**k))
    d = storage.load(make(studio, art_style="anime"))
    assert d["settings"]["art_style"] == "anime" and d["script"]["style_bible"] == art_styles.bible("anime")
    assert art_styles.bible("anime") in asked[-1]["notes"] and d["settings"]["notes"] == ""      # your own notes untouched
    plain = storage.load(make(studio, art_style="no-such-style"))
    assert plain["settings"]["art_style"] == "" and plain["script"]["style_bible"] == "Pixar-like 3D"
    assert "PICTURE STYLE" not in asked[-1]["notes"]


def test_choosing_later_changes_the_look_and_auto_puts_it_back(studio, web):
    slug = make(studio)
    post = lambda style: web.post(f"/api/projects/{slug}/art-style", json={"art_style": style})
    n = len(IMAGE_CALLS)
    assert post("watercolour").json() == {"ok": True, "drawn": 0}
    d = storage.load(slug)
    assert d["settings"]["art_asked"] and d["script"]["style_bible"] == art_styles.bible("watercolour")
    storage.update(slug, lambda x: x["script"].__setitem__("style_bible", "my own words"))
    post("watercolour")                                                  # the same choice keeps what you typed
    assert storage.load(slug)["script"]["style_bible"] == "my own words"
    post("cartoon_2d")
    post("")
    d = storage.load(slug)
    assert d["script"]["style_bible"] == "Pixar-like 3D" and "style_auto" not in d["script"] and d["settings"]["art_style"] == ""
    assert post("oil-on-velvet").status_code == 400 and len(IMAGE_CALLS) == n                    # nothing was drawn


def test_it_says_how_many_pictures_keep_the_old_look(studio, web):
    slug = make(studio)

    def drawn(d):
        d["script"]["scenes"][0]["shots"] = [{"id": "1-1", "image": "images/a.png"}, {"id": "1-2", "image": None}]
        d["script"]["characters"] = [{"id": "asha", "name": "आशा", "description_en": "x", "ref_image": "images/asha.png"}]
    storage.update(slug, drawn)
    assert web.post(f"/api/projects/{slug}/art-style", json={"art_style": "noir"}).json()["drawn"] == 2


def test_the_new_video_page_is_given_the_styles(studio, web):
    got = web.get("/api/system").json()["art_styles"]
    assert [x["id"] for x in got] == list(art_styles.STYLES)
