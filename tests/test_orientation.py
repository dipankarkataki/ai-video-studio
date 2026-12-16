"""Video orientation: new videos are vertical by default (Settings, channel or per video); videos made before the
setting existed stay horizontal."""
import pytest
from fastapi import HTTPException
from PIL import Image

from app.ai import gemini
from app.api import projects
from app.api.schemas import NewProject, Settings
from app.media import ffmpeg as media
from app.media import frame
from app.pipeline.assemble import bumpers
from app.pipeline import images, shorts
from app.studio import branding, channels, library_reuse, prefs, storage

from conftest import project_dir


def _new(**kw) -> str:
    return projects.create(NewProject(topic="उल्लू", duration_min=0.5, research=False, **kw))["slug"]


def _video_size(path):
    v = next(x for x in media.probe(path)["streams"] if x["codec_type"] == "video")
    return v["width"], v["height"]


def _channel(**kw):
    return channels.save({"name": "Test channel", "genre": "mystery", **kw})


def test_new_videos_take_the_setting_the_channel_or_the_choice(studio):
    assert prefs.value("VIDEO_ORIENTATION") == "vertical"
    assert frame.of(studio.wait(_new())) == "vertical"
    wide = _channel(orientation="horizontal")
    try:
        assert frame.of(studio.wait(_new(channel_id=wide["id"]))) == "horizontal"
        assert frame.of(studio.wait(_new(channel_id=wide["id"], orientation="vertical"))) == "vertical"
    finally:
        channels.delete(wide["id"])
    prefs.save({"VIDEO_ORIENTATION": "horizontal"})
    assert frame.of(studio.wait(_new())) == "horizontal"


def test_a_video_made_before_the_setting_is_horizontal():
    assert frame.of({"settings": {}}) == "horizontal" and frame.of({}) == "horizontal"
    assert frame.aspect({"settings": {}}) == "16:9"


def test_saving_a_channel_without_the_field_keeps_its_orientation():
    c = _channel(orientation="vertical")
    try:
        assert channels.save({"name": "Renamed"}, c["id"])["orientation"] == "vertical"
        assert channels.save({"name": "Renamed", "orientation": ""}, c["id"])["orientation"] == ""
        assert channels.save({"name": "Renamed", "orientation": "sideways"}, c["id"])["orientation"] == ""
    finally:
        channels.delete(c["id"])


def test_orientation_changes_only_before_pictures_are_drawn(studio):
    slug = _new(orientation="horizontal")
    studio.wait(slug)
    projects.update_settings(slug, Settings(orientation="vertical"))
    assert frame.of(storage.load(slug)) == "vertical"
    studio.to_review(slug)
    with pytest.raises(HTTPException) as e:
        projects.update_settings(slug, Settings(orientation="horizontal"))
    assert e.value.status_code == 409
    projects.update_settings(slug, Settings(orientation="vertical"))      # no change: nothing to refuse


@pytest.mark.parametrize("orientation,size", [("vertical", (360, 640)), ("horizontal", (640, 360))])
def test_the_finished_video_and_thumbnail_have_the_chosen_shape(studio, orientation, size):
    slug = _new(orientation=orientation)          # tests render small: 640x360, turned for a vertical video
    d = studio.to_review(slug)
    assert _video_size(project_dir(slug) / d["final"]["video"].split("?")[0]) == size
    check = next(c for c in d["final"]["checks"] if c["name"] == "Resolution / aspect ratio")
    assert check["ok"], check
    assert any(c["name"] == "Short enough for YouTube Shorts" for c in d["final"]["checks"]) == (orientation == "vertical")
    d = studio.finish(slug)
    thumb = Image.open(project_dir(slug) / d["final"]["thumbnail"].split("?")[0])
    assert thumb.size == ((720, 1280) if orientation == "vertical" else (1280, 720))


def test_picture_requests_name_the_shape_and_horizontal_ones_are_unchanged(studio):
    d = {"settings": {}, "script": {"style_bible": "ink", "characters": []}}
    wide = images._shot_prompt(d, {"people_in_frame": []}, "a well")
    d["settings"]["orientation"] = "vertical"
    tall = images._shot_prompt(d, {"people_in_frame": []}, "a well")
    assert frame.PICTURE_NOTE in tall and frame.PICTURE_NOTE not in wide


def test_a_drawn_picture_is_fitted_to_its_shape_but_an_edited_portrait_is_left_alone(tmp_path):
    wide = Image.new("RGB", (1000, 500))
    assert gemini._fit_frame(wide, "9:16").size == frame.size("9:16")
    assert gemini._fit_frame(wide).size == frame.size("16:9")


def test_a_horizontal_intro_is_left_out_of_a_vertical_video(tmp_path, monkeypatch):
    wide, tall = tmp_path / "wide.mp4", tmp_path / "tall.mp4"
    for path, size in ((wide, "320x180"), (tall, "180x320")):
        media.run(["-f", "lavfi", "-i", f"color=c=red:s={size}:d=1:r=30", *media.V_ENC, str(path)])
    monkeypatch.setattr(branding, "resolve", lambda d, kind: wide if kind == "intro" else tall)
    intro, outro, note = bumpers({"settings": {"orientation": "vertical"}})
    assert intro is None and outro == tall and "intro is horizontal" in note
    assert bumpers({"settings": {}}) == (wide, tall, "")        # a horizontal video keeps both, as before


def test_a_library_picture_is_reused_only_in_the_same_shape():
    d = {"settings": {"genre": "mystery", "orientation": "vertical"}, "script": {"style_bible": "ink"}}
    shot = {"image_prompt_en": "old stone well beside the banyan tree", "setting": "village courtyard at night",
            "people_in_frame": []}
    hit = {"slug": "a", "shot": "1a", "style": "ink", "genre": "mystery", "prompt": shot["image_prompt_en"],
           "setting": shot["setting"], "orientation": "horizontal"}
    assert library_reuse.best_match(d, shot, [hit], set()) is None
    assert library_reuse.best_match(d, shot, [{**hit, "orientation": "vertical"}], set())


def test_a_short_cut_from_a_tall_picture_is_not_stretched(tmp_path):
    """A square drawn in a 9:16 picture is still a square in the Short."""
    im = Image.new("RGB", (360, 640), (0, 0, 0))
    im.paste((255, 255, 255), (130, 270, 230, 370))
    im.save(tmp_path / "tall.png")
    shorts._vertical(tmp_path / "tall.png", 0.2, tmp_path / "s.mp4", None, push=0.0)
    media.run(["-i", str(tmp_path / "s.mp4"), "-frames:v", "1", str(tmp_path / "f.png")])
    box = Image.open(tmp_path / "f.png").convert("L").point(lambda p: 255 if p > 128 else 0).getbbox()
    assert abs((box[2] - box[0]) - (box[3] - box[1])) <= 6, box


@pytest.mark.parametrize("size", [(1280, 720), (720, 1280)])
def test_a_long_thumbnail_title_is_lettered_inside_the_picture(tmp_path, size):
    """The studio's own lettering (used when the AI misspells it) shrinks a long title instead of cutting it."""
    from app.core.config import pillow_can_shape_devanagari
    if not pillow_can_shape_devanagari():
        pytest.skip("this computer can't shape Devanagari")
    Image.new("RGB", size, (0, 0, 0)).save(tmp_path / "bg.png")
    title = "ताबीज, यंत्र और ब्रह्मांडीय ऊर्जा का असली सच | अथर्ववेद, तंत्र शास्त्र और विज्ञान | भाग 3"
    assert media.thumbnail_with_text(tmp_path / "bg.png", title, tmp_path / "t.jpg", size)
    left, top, right, bottom = Image.open(tmp_path / "t.jpg").convert("L").point(lambda p: 255 if p > 60 else 0).getbbox()
    assert left > 0 and top > 0 and right < size[0] and bottom < size[1], (left, top, right, bottom)
