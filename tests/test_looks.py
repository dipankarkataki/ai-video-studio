"""Scene transitions and atmosphere layers: chosen from the script's words, rendered without changing any scene's length."""
import shutil
import subprocess
import wave

import pytest

from app.media import ffmpeg as media
from app.pipeline import looks
from app.studio import prefs


def _sc(narration="कहानी", visual="a room"):
    return {"narration_hi": narration, "visual_en": visual}


def test_the_join_follows_the_story_moment():
    scenes = [_sc(), _sc(), _sc(), _sc("अगली सुबह वो स्टेशन पहुँचा"), _sc("आज से तीन साल पहले"), _sc(), _sc()]
    assert looks.transitions(scenes) == ["black", "dissolve", "black", "white", "dissolve", "black"]


def test_two_flashbacks_in_a_row_do_not_flash_white_twice_and_a_late_time_word_is_not_a_jump():
    flash = _sc(visual="Flashback: a childhood home")
    late = _sc("क" * 80 + " अगली सुबह")
    assert looks.transitions([_sc(), _sc(), flash, flash, late, _sc()])[1:4] == ["white", "dissolve", "dissolve"]
    assert looks.transitions([_sc()]) == []


def test_atmosphere_is_quiet_and_only_where_it_fits():
    assert looks.atmosphere(_sc(), "devotional") == []
    assert looks.atmosphere(_sc(), "horror") == ["vignette"]
    assert looks.atmosphere(_sc(), "history") == ["grain"]
    assert looks.atmosphere(_sc("बरसों पहले की बात है"), "mystery") == ["vignette", "grain"]
    assert set(looks.LAYERS) == set(media.LOOK_FILTERS)


def test_both_have_a_settings_switch_that_a_video_remembers():
    for key in ("TRANSITIONS", "ATMOSPHERE"):
        assert prefs.BY_KEY[key]["snapshot"] and prefs.BY_KEY[key]["default"] is True


def _pixel(video, at, x=960, y=540):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(video), "-frames:v", "1", "-vf",
                          f"format=rgb24,crop=2:2:{x}:{y}", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    return tuple(raw[:3])


@pytest.mark.fullsize
def test_real_renders_dissolve_fade_white_and_darken_corners_at_the_planned_length(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is not installed")
    from PIL import Image
    Image.new("RGB", (1920, 1080), (200, 30, 30)).save(tmp_path / "old.png")
    Image.new("RGB", (1920, 1080), (40, 60, 200)).save(tmp_path / "new.png")
    media.still_to_clip(tmp_path / "new.png", 3.0, tmp_path / "clip.mp4", motion="static")
    with wave.open(str(tmp_path / "voice.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x10\x00\xf0" * 36000)
    out = tmp_path / "scene.mp4"
    media.build_scene([tmp_path / "clip.mp4"], tmp_path / "voice.wav", 3.0, out, fade=0.5, dissolve_from=tmp_path / "old.png",
                      dissolve=0.8, out_color="white", look=["vignette", "grain"])
    assert abs(media.duration(out) - 3.0) < 0.1
    start, middle, end = _pixel(out, 0.0), _pixel(out, 1.5), _pixel(out, 2.96)
    assert start[0] > 150 and start[2] < 90                      # opens on the picture before
    assert middle[2] > 150 and middle[0] < 90                    # then the new one
    assert min(end) > 200                                        # leaves through white
    assert _pixel(out, 1.5, 4, 4)[2] < middle[2] - 25            # darker corners
    plain = tmp_path / "plain.mp4"
    media.build_scene([tmp_path / "clip.mp4"], tmp_path / "voice.wav", 3.0, plain, fade=0.5, fade_out=0.0, fade_in=0.0)
    assert _pixel(plain, 0.0)[2] > 150 and _pixel(plain, 2.9)[2] > 150      # no fade where a dissolve follows
