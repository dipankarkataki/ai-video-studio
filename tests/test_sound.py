"""Background music when there is none, narration speed, and a free stand-in for an effect that wasn't found."""
import importlib
import wave

import pytest

from app.media import score
from app.pipeline import voice
from app.studio import prefs

assemble = importlib.import_module("app.pipeline.assemble")      # the package also has a function of this name


@pytest.mark.parametrize("genre, mood", [("horror", "tense"), ("devotional", "sacred"), ("educational", "calm"), ("kids", "light")])
def test_each_genre_gets_a_loop_that_is_heard_and_repeats_cleanly(tmp_path, monkeypatch, genre, mood):
    import numpy as np
    monkeypatch.setattr(score, "DIR", tmp_path / "music")
    path = score.track(genre)
    assert mood in path.name and score.track(genre) == path
    with wave.open(str(path)) as f:
        assert f.getframerate() == 44100 and f.getnframes() == 32 * 44100
        data = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").reshape(-1, 2).astype(float)
    assert 0.3 * 32767 < np.abs(data).max() < 0.6 * 32767
    assert abs(data[0, 0] - data[-1, 0]) < 1500                                   # no click where it starts again


def test_your_own_music_comes_first_and_can_be_switched_off(tmp_path, monkeypatch):
    monkeypatch.setattr(score, "DIR", tmp_path / "studio")
    monkeypatch.setattr(assemble, "MUSIC_DIR", tmp_path / "mine")
    monkeypatch.setattr(prefs, "load", lambda: {})
    (tmp_path / "mine").mkdir()
    assert assemble._pick_music(tmp_path, "horror").name == "studio-tense-v1.wav"
    (tmp_path / "mine" / "song.mp3").write_bytes(b"x")
    assert assemble._pick_music(tmp_path, "horror").name == "song.mp3"
    (tmp_path / "mine" / "song.mp3").unlink()
    monkeypatch.setattr(prefs, "value", lambda key: False)
    assert assemble._pick_music(tmp_path, "horror") is None
    monkeypatch.setattr(prefs, "load", lambda: {"music_file": "none"})            # "no music" chosen in the Library
    monkeypatch.setattr(prefs, "value", lambda key: True)
    assert assemble._pick_music(tmp_path, "horror") is None


def test_narration_speed_is_the_videos_own_setting(monkeypatch):
    monkeypatch.setattr(prefs, "value", lambda key: 1.0)
    assert voice._speed({"settings": {"studio": {"NARRATION_SPEED": 1.1}}}) == 1.1 and voice._speed({}) == 1.0


def test_a_missing_effect_takes_a_close_sound_or_stays_missing():
    have = [{"desc": "heavy wooden door creaks open", "file": "/x/door.wav", "licence": "your file"}]
    assert voice._closest("old wooden door creaks", have)["similar"] is True
    assert voice._closest("wooden bowl set down", have) is None                   # one shared word is not enough
    assert voice._closest("thunder crack", []) is None
