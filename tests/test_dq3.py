"""DQ.3: music per scene from your own licensed files, ducked under the voice.

Test tones stand in for music. Nothing is generated or downloaded."""
import array
import importlib
import subprocess

import pytest

from app.core import config
from app.media import ffmpeg as media
from app.studio import audio_check, music, storage
from conftest import ff
from test_pe31 import web  # noqa: F401 - a pytest fixture
from test_pe51 import voiced  # noqa: F401 - a pytest fixture
# ruff: noqa: F811

assemble = importlib.import_module("app.pipeline.assemble")      # the package also has a function of this name


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    """A music folder of its own with two tracks of different pitch."""
    folder = tmp_path / "_music"
    folder.mkdir()
    for name, pitch in (("calm.mp3", 220), ("tense.mp3", 1760)):
        ff("-f", "lavfi", "-i", f"sine=frequency={pitch}:duration=2", str(folder / name))
    monkeypatch.setattr(config, "MUSIC_DIR", folder)
    monkeypatch.setattr(assemble, "MUSIC_DIR", folder)
    monkeypatch.setattr(music, "FILE", tmp_path / "_music.json")
    return folder


def pitch_of(path, start, seconds=1.0) -> float:
    """Zero crossings per second: tells the two test tones apart."""
    raw = subprocess.run([media.FFMPEG, "-v", "error", "-ss", str(start), "-t", str(seconds), "-i", str(path), "-ac", "1",
                          "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    x = array.array("h", raw)
    if not x or max(abs(v) for v in x) < 50:
        return 0.0
    return sum((a < 0) != (b < 0) for a, b in zip(x, x[1:], strict=False)) / 2 / (len(x) / 8000)


def script(*scenes):
    return {"script": {"scenes": [{"id": i + 1, "scene_duration": 4.0, "sound": {"mood": m}, **({"music": c} if c else {})}
                                  for i, (m, c) in enumerate(scenes)]}}


def test_what_you_record_about_a_file_is_kept(shelf, web):
    got = {r["file"]: r for r in web.get("/api/library/music").json()["files"]}
    assert set(got) == {"calm.mp3", "tense.mp3"} and not got["calm.mp3"]["licensed"]
    body = {"file": "calm.mp3", "source": "YouTube Audio Library", "licence": "free to use", "moods": "calm, gentle"}
    assert web.put("/api/library/music-info", json=body).status_code == 200
    got = {r["file"]: r for r in music.library()}
    assert got["calm.mp3"]["licensed"] and got["calm.mp3"]["moods"] == "calm, gentle" and not got["tense.mp3"]["licensed"]
    assert web.put("/api/library/music-info", json={**body, "file": "../x.mp3"}).status_code == 404
    assert web.put("/api/library/music-info", json={**body, "licence": ""}).status_code == 200
    assert not music.library()[0]["licensed"]                                  # a source alone is not a licence


def test_a_scenes_cue_is_your_choice_then_its_mood_then_the_usual(shelf):
    music.set_info("tense.mp3", "me", "mine", "tense, dread")
    music.set_info("calm.mp3", "", "", "gentle")                             # not licensed: never picked by itself
    rows = music.library()
    assert music.cue({"sound": {"mood": "creeping dread"}}, rows) == "tense.mp3"
    assert music.cue({"sound": {"mood": "gentle morning"}}, rows) is None
    assert music.cue({"sound": {"mood": "dread"}, "music": "calm.mp3"}, rows) == "calm.mp3"
    assert music.cue({"sound": {"mood": "dread"}, "music": "none"}, rows) == "none"
    assert music.cue({"sound": {"mood": "dread"}, "music": "gone.mp3"}, rows) == "tense.mp3"
    assert music.cue({}, rows) is None


def test_without_any_cue_the_video_is_mixed_as_before(shelf):
    assert music.plan(script(("calm", None), ("calm", None)), shelf / "calm.mp3") is None
    assert music.plan(script(("calm", None)), None) is None


def test_the_cues_follow_the_scenes(shelf, tmp_path):
    usual = shelf / "calm.mp3"
    d = script(("x", None), ("x", "tense.mp3"), ("x", "tense.mp3"), ("x", "none"), ("x", None))
    cues = music.plan(d, usual)
    assert cues == [(4.0, usual), (8.0, shelf / "tense.mp3"), (4.0, None), (4.0, usual)]
    bed = music.bed(cues, tmp_path / "bed.wav")
    assert abs(media.duration(bed) - 20.0) < 0.1
    assert [round(pitch_of(bed, t), -1) for t in (2, 6, 10, 14, 18)] == [220, 1760, 1760, 0, 220]
    assert music.bed([(4.0, None)], tmp_path / "none.wav") is None


def test_a_video_is_assembled_with_its_scenes_cues_and_the_licence_is_checked(studio, voiced, web, shelf):
    from app.api import approvals
    scene = storage.load(voiced)["script"]["scenes"][0]["id"]
    url = f"/api/projects/{voiced}/scenes/{scene}/music"
    assert web.patch(url, json={"file": "nope.mp3"}).status_code == 404
    assert web.patch(f"/api/projects/{voiced}/scenes/99/music", json={"file": "none"}).status_code == 404
    assert web.patch(url, json={"file": "tense.mp3"}).status_code == 200
    for step in (approvals.approve_voice, approvals.approve_test_image, approvals.approve_images):
        step(voiced)
        studio.wait(voiced)
    if storage.load(voiced)["stage"] != "review":
        approvals.use_stills(voiced)
        studio.wait(voiced)
    final = storage.load(voiced)["final"]
    assert "tense.mp3" in final["music"]
    check = next(c for c in final["checks"] if c["name"] == "Music")
    assert not check["ok"] and "no source and licence are recorded for “tense.mp3”" in check["detail"]
    music.set_info("tense.mp3", "me", "mine", "")
    music.set_info("calm.mp3", "me", "mine", "")
    again = {c["name"]: c for c in audio_check.run(voiced, storage.load(voiced), shelf / "calm.mp3", "",
                                                   [shelf / "tense.mp3", shelf / "calm.mp3"])}
    assert again["Music"]["ok"]
    assert web.patch(url, json={"file": None}).status_code == 200
    d = storage.load(voiced)
    assert "music" not in d["script"]["scenes"][0] and d["final"]["stale"]
