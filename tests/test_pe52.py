"""PE5.2: audio checks in code. Each fault put into a test video is reported; a sound video passes."""
import shutil


from app.studio import audio_check, storage
from conftest import ff
from test_pe51 import BEATS, voiced  # noqa: F401 - a pytest fixture
# ruff: noqa: F811

NAMES = ["Every line is recorded", "No long silences", "Voice and effect tracks not clipped", "Sound effects in place", "Music"]


def checks(slug, music=None, wanted=""):
    return {c["name"]: c for c in audio_check.run(slug, storage.load(slug), music, wanted)}


def failed(slug, **kw):
    return {name: c["detail"] for name, c in checks(slug, **kw).items() if not c["ok"]}


def scene(slug):
    return storage.load(slug)["script"]["scenes"][0]


def edit(slug, fn):
    storage.update(slug, lambda d: (fn(d["script"]["scenes"][0]), None)[1])


def wav(slug):
    return storage.project_dir(slug) / "audio" / "scene-001.wav"


def test_a_sound_video_passes_every_check(voiced):
    assert list(checks(voiced)) == NAMES and failed(voiced) == {}


def test_a_video_is_checked_when_it_is_assembled(studio, voiced):
    from app.api import approvals
    approvals.approve_voice(voiced)
    studio.wait(voiced)
    for step in (approvals.approve_test_image, approvals.approve_images):
        step(voiced)
        studio.wait(voiced)
    if storage.load(voiced)["stage"] != "review":
        approvals.use_stills(voiced)
        studio.wait(voiced)
    final = storage.load(voiced)["final"]
    assert [c["name"] for c in final["checks"] if c["name"] in NAMES] == NAMES
    assert "Every line is recorded" in (storage.project_dir(voiced) / "production" / "quality-checks.md").read_text(encoding="utf-8")


def test_a_missing_or_changed_line_is_reported(voiced):
    edit(voiced, lambda s: s["timeline"].pop(1))
    assert "line 2 is not in the recording" in failed(voiced)["Every line is recorded"]
    edit(voiced, lambda s: s["beats"][2].update(text_hi="नए शब्द"))
    assert "line 3 changed after it was recorded" in failed(voiced)["Every line is recorded"]
    edit(voiced, lambda s: s["timeline"][-1].update(end=999))
    assert "cut off" in failed(voiced)["Every line is recorded"]


def test_a_scene_with_no_or_a_silent_recording_is_reported(voiced):
    sc = scene(voiced)
    ff("-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", str(sc["audio_duration"]), str(wav(voiced)))
    edit(voiced, lambda s: s.update(timeline=None))
    assert "the recording is silent" in failed(voiced)["Every line is recorded"]
    wav(voiced).unlink()
    assert "no voice recording" in failed(voiced)["Every line is recorded"]


def test_long_silences_are_reported(voiced):
    ff("-f", "lavfi", "-i", "sine=frequency=300:duration=2", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-filter_complex",
       "[1:a]atrim=duration=8[q];[0:a]aresample=48000[s];[s][q]concat=n=2:v=0:a=1", str(wav(voiced)))
    edit(voiced, lambda s: s.update(timeline=[{"i": 0, "kind": "line", "text_hi": BEATS[0]["text_hi"], "start": 0, "end": 2},
                                              {"i": 1, "kind": "line", "text_hi": BEATS[1]["text_hi"], "start": 6, "end": 9},
                                              {"i": 2, "kind": "line", "text_hi": BEATS[2]["text_hi"], "start": 9, "end": 10}]))
    detail = failed(voiced)["No long silences"]
    assert "line 2 is mostly silent" in detail and "4.0s of silence before 6.0s" in detail


def test_a_clipped_track_is_reported(voiced):
    length = scene(voiced)["audio_duration"]
    ff("-f", "lavfi", "-i", f"sine=frequency=300:duration={length}", "-af", "volume=40", str(wav(voiced)))
    assert failed(voiced)["Voice and effect tracks not clipped"] == "scene 1: the voice track is clipped"


def test_effect_faults_are_reported(voiced, tmp_path):
    sound = tmp_path / "boom.wav"
    ff("-f", "lavfi", "-i", "sine=frequency=100:duration=1", str(sound))
    length = scene(voiced)["audio_duration"]
    fx = {"kind": "sfx", "sound_en": "a heavy boom", "volume": 0.7, "resolved": {"path": str(sound)}}
    edit(voiced, lambda s: (s["beats"].append(dict(fx)), s["timeline"].append({"i": 3, "kind": "sfx", "start": 1, "end": 2})))
    assert failed(voiced)["Sound effects in place"] == "scene 1: the effects track is missing"
    shutil.copy(sound, wav(voiced).with_name("scene-001-sfx.wav"))
    edit(voiced, lambda s: s.update(sfx_audio="audio/scene-001-sfx.wav"))
    assert failed(voiced) == {}
    edit(voiced, lambda s: s["timeline"][-1].update(start=length + 5, end=length + 6))
    assert "starts after the scene ends" in failed(voiced)["Sound effects in place"]
    edit(voiced, lambda s: (s["beats"][-1].update(resolved={"missing": True}), s["timeline"].pop()))
    assert "“a heavy boom” was not found" in failed(voiced)["Sound effects in place"]


def test_music_faults_are_reported(voiced, tmp_path):
    tune = tmp_path / "tune.mp3"
    ff("-f", "lavfi", "-i", "sine=frequency=200:duration=2", str(tune))
    assert checks(voiced, music=tune, wanted="tune.mp3")["Music"] == {"name": "Music", "ok": True, "detail": "tune.mp3"}
    assert checks(voiced, wanted="none")["Music"]["ok"]
    assert "was not found" in failed(voiced, wanted="gone.mp3")["Music"]
    broken = tmp_path / "broken.mp3"
    broken.write_text("not sound")
    assert "can't be read" in failed(voiced, music=broken)["Music"]
    storage.update(voiced, lambda d: d["settings"].__setitem__("music_volume", 0.8))
    assert "likely to cover the voices" in failed(voiced, music=tune)["Music"]
