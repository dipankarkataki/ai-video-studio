"""No narrator, and shot like a film: chosen per video, told to every AI step, and absent from videos made before."""
from PIL import Image

from app.api import projects
from app.api.schemas import NewProject
from app.media import ffmpeg as media
from app.media import titlecard
from app.pipeline import images, jobs
from app.studio import cinema, prefs, storage


def make(studio, **kw):
    slug = projects.create(NewProject(topic="a door", duration_min=0.5, research=False, **kw))["slug"]
    studio.wait(slug)
    return storage.load(slug)


def test_a_new_video_is_shot_like_a_film_and_can_have_no_narrator(studio):
    d = make(studio, voices="characters")
    assert d["settings"]["look"] == "cinematic" and d["settings"]["voices"] == "characters"
    brief = jobs._channel_brief(d, "script")
    assert "NO NARRATOR" in brief and "Nobody looks into the lens" in brief and "recorded separately" in brief
    plain = make(studio, look="classic")
    assert plain["settings"]["voices"] == "narrator" and cinema.notes(plain) == ""


def test_talking_shots_put_the_speaker_on_screen(studio):
    d = make(studio, voices="characters")
    assert cinema.NO_LIP_SYNC_NOTE in cinema.notes(d) and cinema.TALKING_NOTE not in cinema.notes(d)
    prefs.save({"TALKING_SHOTS": True})
    assert cinema.TALKING_NOTE in cinema.notes(d) and cinema.NO_LIP_SYNC_NOTE not in cinema.notes(d)


def test_a_cartoon_style_keeps_its_colours(studio):
    d = make(studio, art_style="animated_3d")
    assert not cinema.graded(d) and "muted" not in cinema.picture_line(d) and "muted" not in cinema.notes(d)
    photo = make(studio, art_style="realistic")
    assert cinema.graded(photo) and cinema.picture_line(photo) == cinema.PICTURE_LINE


def test_only_films_get_the_film_picture_line(studio):
    d = make(studio)
    old = {**d, "settings": {k: v for k, v in d["settings"].items() if k != "look"}}       # a video made before
    shot = {"id": "1a", "scene": 1, "image_prompt_en": "a door", "people_in_frame": []}
    assert cinema.PICTURE_LINE in images._shot_prompt(d, shot, "a door")
    assert cinema.PICTURE_LINE not in images._shot_prompt(old, shot, "a door")
    assert cinema.notes(old) == ""


def test_left_over_narration_is_counted():
    script = {"scenes": [{"beats": [{"kind": "line", "speaker": "narrator", "text_hi": "क"},
                                    {"kind": "line", "speaker": "rudra", "text_hi": "ख"}, {"kind": "sfx"}]}]}
    assert cinema.narrator_lines(script) == 1


def test_the_film_finish_renders(tmp_path):
    src = tmp_path / "a.png"
    Image.new("RGB", (320, 180), (40, 90, 140)).save(src)
    out = tmp_path / "a.mp4"
    media.run(["-loop", "1", "-i", str(src), "-t", "0.5", "-vf",
               ",".join((media.GRADES["film"], media.LOOK_FILTERS["grain"])), "-pix_fmt", "yuv420p", str(out)])
    assert out.stat().st_size > 0


def test_a_long_english_line_stays_on_a_tall_title(tmp_path):
    card = titlecard.render("काले तालाब की औरत", "WHO EMERGED FROM THE MANSION'S BLACK POND THAT STORMY NIGHT OF JULY",
                            "mystery", tmp_path / "t.png", size=(1080, 1920))
    alpha = Image.open(card).getchannel("A")          # nothing solid touches the sides (the halo behind is faint)
    assert max(alpha.crop((0, 0, 8, 1920)).getdata()) < 200 and max(alpha.crop((1072, 0, 1080, 1920)).getdata()) < 200
