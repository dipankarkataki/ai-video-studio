"""One thumbnail with the title in it, and choosing another picture for it."""
from PIL import Image

from app.ai import gemini
from app.pipeline import publish
from app.studio import part_labels, storage
from conftest import IMAGE_CALLS, fake_script
from test_assets import approve_to_the_end, web  # noqa: F401
# ruff: noqa: F811 - the imported name is a pytest fixture


def test_one_picture_with_the_title_and_no_clean_copy(studio, web, monkeypatch):
    monkeypatch.setattr(gemini, "read_text_in_image", lambda p: fake_script()["title_hi"])      # spelled right
    slug = approve_to_the_end(studio, web)
    pub = storage.project_dir(slug) / "publish"
    final = storage.load(slug)["final"]
    assert (pub / "thumbnail-title.jpg").exists() and not (pub / "thumbnail.jpg").exists()
    assert final["thumbnail"] == final["thumbnail_title"] and final["title_ok"]
    drawn = [c for c in IMAGE_CALLS if "YouTube thumbnail" in c["prompt"]]
    assert len(drawn) == 1 and fake_script()["title_hi"] in drawn[0]["prompt"]                  # one paid picture


def test_a_picture_in_the_project_can_be_chosen(studio, web, monkeypatch):
    monkeypatch.setattr(gemini, "read_text_in_image", lambda p: fake_script()["title_hi"])
    slug = approve_to_the_end(studio, web)
    root = storage.project_dir(slug)
    (root / "uploads").mkdir(exist_ok=True)
    Image.new("RGB", (1920, 1080), (1, 200, 3)).save(root / "uploads" / "new.png")
    url = f"/api/projects/{slug}/thumbnail"
    assert web.get(f"{url}-choices").json()["choices"] == ["uploads/new.png"]
    before, calls = (root / "publish" / "thumbnail-title.jpg").read_bytes(), len(IMAGE_CALLS)
    for bad in ("project.json", "../x.png", "publish/thumbnail-title.jpg"):
        assert web.post(url, json={"path": bad}).status_code == 404
    assert web.post(url, json={"path": "uploads/new.png"}).status_code == 200
    with Image.open(root / "publish" / "thumbnail-title.jpg") as img:
        assert img.size == (720, 1280) and img.getpixel((5, 5))[1] > 180
    assert any(f.read_bytes() == before for f in (root / "takes" / "publish").glob("thumbnail-title-*.jpg"))
    assert len(IMAGE_CALLS) == calls                                                            # free
    earlier = web.get(f"{url}-choices").json()["choices"]                                       # the replaced one too
    old = next(c for c in earlier if c.startswith("takes/publish/"))
    assert web.post(url, json={"path": old}).status_code == 200


def test_the_episode_in_your_topic_stays_on_the_title(studio):
    d = {"topic": "चंद्रताल की पुकार - Episode 2"}
    once = part_labels.title(d, "रात का राज़ | एपिसोड 2")
    assert once == "रात का राज़ | एपिसोड 2" == part_labels.title(d, once)
    storage.create_project("whole", {"topic": d["topic"], "series": {"publish_as": "episodes"}})
    part = {"topic": "x - भाग 1", "part_of": {"id": "whole", "k": 1, "n": 2}}
    both = part_labels.title(part, "रात का राज़ | भाग 1")
    assert both == "रात का राज़ | एपिसोड 2 • भाग 1" == part_labels.title(part, both)
    assert part_labels.title({"topic": "उल्लू"}, "रात का राज़") == "रात का राज़"
    part["script"] = {"scenes": [{"id": 1, "narration_hi": "Episode 2 में आपका स्वागत है।"}]}
    assert part_labels.wrong(part) == []


def test_an_episode_is_named_like_a_web_series(studio):
    d = {"topic": "चंद्रताल की पुकार - एपिसोड 2: फुरबा का श्राप (Chandratal Ki Pukaar - Episode 2) - भाग 1"}
    name = "चंद्रताल की पुकार | एपिसोड 2: फुरबा का श्राप"
    assert part_labels.named(d) == name == part_labels.title(d, name)
    assert part_labels.named({"topic": "चंद्रताल - Episode 3"}, "झील का आईना | भाग 1") == "चंद्रताल | एपिसोड 3: झील का आईना"
    assert part_labels.named({"topic": "make episode 2 about owls"}, "उल्लू") is None
    assert part_labels.named({"topic": "उल्लू"}, "रात") is None


def test_the_thumbnail_of_an_episode_says_only_the_episode_and_part(studio):
    storage.create_project("show", {"topic": "चंद्रताल - एपिसोड 2: फुरबा का श्राप", "series": {"publish_as": "episodes"}})
    d = {"topic": "x", "part_of": {"id": "show", "k": 1, "n": 2}, "settings": {}, "script": {"title_hi": "रात"}}
    short = "एपिसोड 2: फुरबा का श्राप • भाग 1"
    assert publish._thumbnail_text(d) == short == part_labels.title(d, short)        # and a redraw keeps it so
