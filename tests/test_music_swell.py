"""MS: the music rises in the pauses of intense scenes (app/media/swell.py). Free: no AI call, real FFmpeg."""
import math
import re
import subprocess

import pytest

from app.media import ffmpeg as media
from app.media import swell
from app.studio import prefs, storage


def _scene(mood="", emotion="", sfx_volume=0.0, sfx_pause=0.0):
    beats = [{"kind": "line", "speaker": "narrator", "text_hi": "x", "emotion": emotion}]
    if sfx_volume:
        beats.append({"kind": "sfx", "speaker": "", "text_hi": "", "sound_en": "bang", "volume": sfx_volume, "pause": sfx_pause})
    return {"sound": {"mood": mood}, "beats": beats}


def test_an_intense_scene_is_recognised_from_what_the_studio_already_knows():
    for mood in ("creeping dread", "Horrific climax", "suspenseful encounter", "chilling revelation", "tense warning"):
        assert swell.intense(_scene(mood)), mood
    for mood in ("sacred dawn wisdom", "peaceful devotion", "gentle reassurance", "thoughtful domestic warmth", ""):
        assert not swell.intense(_scene(mood)), mood
    assert swell.intense(_scene("quiet morning", emotion="urgent"))
    assert swell.intense(_scene("quiet morning", sfx_volume=0.9, sfx_pause=1.0))
    assert not swell.intense(_scene("quiet morning", sfx_volume=0.9, sfx_pause=0.0))     # a loud sound under a line


def test_the_music_rises_only_in_long_enough_pauses_of_intense_scenes():
    lines = [(0.5, 3.0), (3.3, 6.0), (8.0, 10.0), (12.0, 14.0), (14.4, 18.0)]
    spans = [(0.0, 11.0, True), (11.0, 20.0, False)]
    got = swell.windows(lines, spans, 20.0)
    assert got == [(6.15, 7.7)]                 # 6.0→8.0 in the intense scene; 3.0→3.3 too short; 10→12 leads into calm
    assert swell.windows(lines, [(0.0, 20.0, False)], 20.0) == []
    # a pause that leads into an intense scene counts (the music builds into it)
    assert swell.windows([(0.5, 9.0), (11.0, 14.0)], [(0.0, 10.0, False), (10.0, 20.0, True)], 20.0) == [
        (9.15, 10.7), (14.15, 20.0)]           # ...and after the last word of an intense ending the music carries it


def test_the_gain_is_one_under_the_words_and_the_setting_in_the_pause():
    expr = swell.gain_expr([(6.15, 7.7)], 6.0)

    def at(t):
        e = expr.replace("clip(", "_clip(").replace("t", str(t)).replace("_cli" + "p", "clip")
        return eval(e, {"clip": lambda x, lo, hi: max(lo, min(hi, x))})

    assert at(5.0) == pytest.approx(1.0) and at(8.0) == pytest.approx(1.0)
    assert 20 * math.log10(at(6.9)) == pytest.approx(6.0, abs=0.01)
    assert swell.gain_expr([], 6) is None and swell.gain_expr([(1, 2)], 0) is None


def _tone(path, freq, seconds, segments=None):
    """A test track: a sine wave, or one only inside `segments` [(start, end)] (silence elsewhere)."""
    expr = f"sin(2*PI*{freq}*t)*0.5"
    if segments:
        expr += "*(" + "+".join(f"between(t,{a},{b})" for a, b in segments) + ")"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"aevalsrc='{expr}':s=48000:d={seconds}",
                    "-f", "lavfi", "-i", f"color=c=black:s=320x180:d={seconds}:r=30", "-shortest",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)


def _music_db(video, start, end):
    """The music's level (its 200 Hz tone, the voice's 1 kHz filtered out) between start and end, in dB."""
    out = subprocess.run(["ffmpeg", "-hide_banner", "-ss", str(start), "-t", str(end - start), "-i", str(video),
                          "-af", "bandpass=f=200:width_type=h:w=60,astats=measure_overall=RMS_level", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return float(re.findall(r"RMS level dB: (-?[\d.]+)", out)[-1])


def test_the_mix_really_is_louder_in_the_pause_and_unchanged_under_the_voice(tmp_path):
    voice, music = tmp_path / "v.mp4", tmp_path / "m.mp4"
    _tone(voice, 1000, 12, segments=[(0, 3), (7, 12)])         # someone speaks, pauses 3-7 s, speaks again
    _tone(music, 200, 12)
    plain, swelled = tmp_path / "plain.mp4", tmp_path / "swell.mp4"
    media.mix_music(voice, music, plain, 0.18)
    media.mix_music(voice, music, swelled, 0.18, swell=swell.gain_expr([(3.15, 6.7)], 6.0))
    rise = _music_db(swelled, 4.0, 6.0) - _music_db(plain, 4.0, 6.0)
    assert rise == pytest.approx(6.0, abs=1.0)                 # in the pause: about 6 dB louder
    for a, b in ((1.0, 2.5), (8.0, 10.0)):                     # under the voice: as before
        assert abs(_music_db(swelled, a, b) - _music_db(plain, a, b)) < 0.5


def test_old_videos_keep_their_mix_and_new_ones_keep_their_setting(monkeypatch):
    monkeypatch.setattr(prefs, "value", lambda k: 6 if k == "MUSIC_SWELL_DB" else None)
    assert swell.setting({"settings": {"studio": {"TRANSITIONS": True}}}) == 0.0          # made before the setting
    assert swell.setting({"settings": {"studio": {"MUSIC_SWELL_DB": 3}}}) == 3.0
    assert swell.setting({"settings": {}}) == 6.0                                          # no snapshot: the setting now
    assert prefs.snapshot.__doc__ and any(s["key"] == "MUSIC_SWELL_DB" and s.get("snapshot") for s in prefs.SPEC)


def test_an_assembled_intense_video_asks_the_mixer_to_swell(studio, monkeypatch):
    from app.api import projects
    from app.api.schemas import NewProject
    seen = []
    real = media.mix_music
    monkeypatch.setattr(media, "mix_music", lambda *a, **k: seen.append(k.get("swell")) or real(*a, **k))
    slug = projects.create(NewProject(topic="a well that knocks at night", duration_min=0.5, research=False, genre="horror"))["slug"]
    studio.wait(slug)

    def frightening(d):                        # a frightening scene with a real pause: a knock lands between two lines
        for sc in d["script"]["scenes"]:
            sc["sound"] = {"layers": [], "mood": "creeping dread"}
            sc["beats"] = [{"kind": "line", "speaker": "narrator", "text_hi": "Something knocked.", "emotion": ""},
                           {"kind": "sfx", "speaker": "", "text_hi": "", "sound_en": "knock", "volume": 0.9, "pause": 1.5,
                            "emotion": ""},
                           {"kind": "line", "speaker": "narrator", "text_hi": "Then it knocked again.", "emotion": ""}]
            sc["narration_hi"] = "Something knocked. Then it knocked again."
    storage.update(slug, frightening)
    studio.to_review(slug)
    assert seen and seen[-1] and seen[-1].startswith("1+")
    assert any("Music rises in" in e["event"] for e in storage.load(slug)["log"])
