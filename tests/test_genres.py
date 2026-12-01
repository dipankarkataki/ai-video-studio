"""Mixed genres: "horror+mystery" - the first sets pace/voice, the rest blend into tone, look and sounds."""
import pytest
from fastapi import HTTPException

from app.api import projects
from app.api.schemas import NewProject, Settings
from app.studio import genres, storage


def test_parse_and_normalize():
    assert genres.parse("horror+mystery") == ["horror", "mystery"]
    assert genres.parse("horror+horror+bogus+mystery") == ["horror", "mystery"]
    assert genres.parse("horror+mystery+fantasy+scifi") == ["horror", "mystery", "fantasy"]   # max 3
    assert genres.normalize(" horror + mystery ") == "horror+mystery"
    assert genres.normalize("bogus") is None
    assert genres.is_valid("horror+mystery") and not genres.is_valid("horror+bogus") and not genres.is_valid("")


def test_blend_keeps_main_numbers_and_mixes_text():
    g = genres.get("horror+comedy")
    h = genres.GENRES["horror"]
    assert g["id"] == "horror+comedy" and g["mix"] == ["horror", "comedy"]
    assert (g["wpm"], g["tempo"], g["voice"], g["fiction"]) == (h["wpm"], h["tempo"], h["voice"], h["fiction"])
    assert h["script"] in g["script"] and genres.GENRES["comedy"]["script"] in g["script"]
    assert genres.GENRES["comedy"]["visual"] in g["visual"]
    assert "+" in g["label"]
    assert genres.get("horror") == {**h, "id": "horror", "about": genres._about("horror")}   # single genre + its description
    assert genres.get("bogus")["id"] == genres.DEFAULT_GENRE
    assert genres.has("horror+kids", "kids") and genres.main("kids+horror") == "kids"


def test_create_and_settings_accept_mixed_genre(studio):
    slug = projects.create(NewProject(topic="A haunted detective story", genre="horror+mystery",
                                      duration_min=0.5, research=False))["slug"]
    d = studio.wait(slug)
    assert d["settings"]["genre"] == "horror+mystery"
    projects.update_settings(slug, Settings(genre="comedy + kids"))
    assert storage.load(slug)["settings"]["genre"] == "comedy+kids"
    with pytest.raises(HTTPException):
        projects.update_settings(slug, Settings(genre="comedy+bogus"))
