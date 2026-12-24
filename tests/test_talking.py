"""Talking shots: the picture is retimed to the studio voice, cuts fall where the character speaks, and a clip is only
bought on a confirmed price with the setting on. The video model is faked; FFmpeg and the files are real."""
import importlib
import wave

import numpy as np
import pytest
from fastapi import HTTPException

from app.ai import gemini
from app.api.schemas import NewProject, TalkClip, TalkUse
from app.core import config, costs
from app.media import ffmpeg as media
from app.media import lipfit
from app.studio import prefs, storage, talking

assembly = importlib.import_module("app.pipeline.assemble")      # the package exports a function of the same name


def _speech(sounds, pause=0.3):
    """Made-up talking: tone clusters (Hz, seconds) with pauses between them."""
    out = []
    for hz, secs in sounds:
        t = np.arange(int(secs * lipfit.RATE)) / lipfit.RATE
        out += [0.5 * np.sin(2 * np.pi * hz * t) + 0.2 * np.sin(2 * np.pi * hz * 2.7 * t), np.zeros(int(pause * lipfit.RATE))]
    return np.concatenate(out).astype(np.float32)


def _wav(path, y):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(lipfit.RATE)
        w.writeframes((y * 30000).astype(np.int16).tobytes())


def test_the_mapping_follows_the_words_not_the_clock():
    ours = _speech([(300, 0.6), (900, 0.6), (500, 0.6)])
    theirs = _speech([(300, 0.9), (900, 0.6), (500, 0.4)])         # the model held the first word, hurried the last
    times = lipfit.mapping(ours, theirs, (0.0, len(ours) / lipfit.RATE))
    assert np.all(np.diff(times) > 0)                              # the picture never runs backwards
    assert abs(times[120] - 1.5) < 0.2                             # our 2nd word (1.2 s) → their 2nd word (1.5 s)
    assert lipfit.match(ours, theirs, times, (0.0, 2.7)) > lipfit.match(ours, theirs, np.arange(len(times)) * 0.01, (0.0, 2.7))


def test_the_mouth_waits_when_our_voice_pauses_and_the_model_did_not():
    ours = _speech([(300, 0.6)], pause=1.0), _speech([(900, 0.6)], pause=0.2)
    ours = np.concatenate(ours).astype(np.float32)                 # word, 1 s of silence, word
    quiet = np.zeros(int(0.5 * lipfit.RATE), np.float32)
    theirs = np.concatenate([quiet, _speech([(300, 0.6), (900, 0.6)], pause=0.05)])   # late start, straight through
    times = lipfit.mapping(ours, theirs, (0.0, len(ours) / lipfit.RATE))
    assert np.ptp(times[75:145]) < 0.01                            # our silence (0.6-1.6 s): the picture holds
    assert abs(times[5] - 0.55) < 0.15                             # our 1st word → theirs, past its leading silence
    assert abs(times[175] - 1.25) < 0.2                            # our 2nd word (1.6 s) → their 2nd word (1.15 s)


def test_the_fitted_clip_is_exactly_as_long_as_the_voice(tmp_path):
    _wav(tmp_path / "theirs.wav", _speech([(300, 1.0), (900, 1.0)]))
    media.run(["-f", "lavfi", "-i", "testsrc=s=180x320:r=24:d=2.6", "-i", str(tmp_path / "theirs.wav"),
               "-pix_fmt", "yuv420p", "-c:a", "aac", str(tmp_path / "clip.mp4")])
    voice = _speech([(300, 1.4), (900, 1.4)])
    score = lipfit.fit(tmp_path / "clip.mp4", voice, tmp_path / "out.mp4", (0.0, len(voice) / lipfit.RATE))
    assert abs(media.duration(tmp_path / "out.mp4") - len(voice) / lipfit.RATE) < 0.05 and 0 < score <= 1


def test_sentences_are_timed_at_the_real_pause_and_long_lines_are_split(tmp_path, monkeypatch):
    _wav(tmp_path / "s.wav", _speech([(300, 4.0), (500, 6.0)], pause=0.4))
    monkeypatch.setattr(talking, "scene_audio", lambda slug, sc: tmp_path / "s.wav")
    sc = {"timeline": [{"kind": "line", "i": 0, "speaker": "ravi", "start": 0.0, "end": 10.8,
                        "text_hi": "पहला वाक्य यहाँ है। दूसरा वाक्य उससे भी ज़्यादा लंबा है और देर तक चलता है।"}]}
    first, second = talking._segments("x", sc)                     # 10.4 s of speech: one clip can't hold it
    assert abs(first["end"] - 4.2) < 0.15 and first["words"] == "पहला वाक्य यहाँ है।"
    assert second["start"] == first["end"] and abs(second["end"] - 10.5) < 0.2 and not second["long"]
    assert talking.speech_of("x", sc, first) == (first["start"], first["end"])
    assert talking.speech_of("x", sc, {**first, "words": "बदली हुई बात।"}) is None


def test_cuts_move_only_as_far_as_the_words_reach_past_their_shot():
    sc = {"scene_duration": 18.0, "audio_duration": 17.0, "shots": [{}, {}, {}]}
    edges = talking.planned(sc)                                    # about 0, 5.5, 11.1, 18
    assert talking.window(7.0, 9.0, 1, edges) == (edges[1], edges[2])                  # inside: nothing moves
    assert talking.window(4.0, 9.0, 1, edges) == (3.8, edges[2])                       # starts before the shot does
    assert talking.window(1.0, 9.0, 1, edges) is None              # the first shot would be left with under 1.2 s
    spans = assembly.shot_spans(sc, {1: {"a": 3.8, "b": 9.0}})
    assert abs(spans[0] - 3.8) < 0.01 and abs(sum(spans) - 18.0) < 0.01
    assert assembly.shot_spans(sc, {1: {"a": 7.0, "b": 9.0}}) == assembly.shot_spans(sc)


def test_a_talking_shot_holds_its_picture_until_the_words_and_after_them(tmp_path):
    from PIL import Image
    Image.new("RGB", (640, 360), (200, 60, 60)).save(tmp_path / "i.png")
    _wav(tmp_path / "scene.wav", np.concatenate([np.zeros(3 * lipfit.RATE, np.float32),
                                                 _speech([(300, 1.0), (900, 1.0)]), np.zeros(6 * lipfit.RATE, np.float32)]))
    _clip_with_voice("", tmp_path / "i.png", 4, tmp_path / "talk.mp4")
    talk = {"file": tmp_path / "talk.mp4", "start": 3.0, "end": 5.4}
    parts = assembly._talk_parts(talk, tmp_path / "i.png", tmp_path / "scene.wav", 0.0, 12 * media.FPS,
                                 tmp_path / "talk_x", "in", 0.1)
    assert [p.stem.split("-")[1] for p in parts] == ["before", "talk", "after"]
    assert abs(sum(media.duration(p) for p in parts) - 12.0) < 0.1


def _clip_with_voice(prompt, start_image, duration, out_path, **kw):
    """Stands in for the video model: moving picture plus its own (different) sound."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    media.run(["-f", "lavfi", "-i", f"testsrc=s=320x180:r=24:d={duration}", "-f", "lavfi", "-i",
               f"sine=frequency=700:duration={duration - 1}", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out_path)])


@pytest.fixture
def made(studio, monkeypatch):
    """A video at review whose first scene is spoken by a character who is in the picture."""
    from app.api import projects
    slug = projects.create(NewProject(topic="a door", duration_min=0.5, research=False))["slug"]
    studio.to_review(slug)

    def fn(d):
        d["script"]["characters"] = [{"id": "ravi", "name": "Ravi", "description_en": "an old man"}]
        sc = d["script"]["scenes"][0]
        sc["characters"] = ["ravi"]
        for e in sc["timeline"]:
            e["speaker"] = "ravi"
        for sh in sc["shots"]:
            sh["people_in_frame"] = ["ravi"]
    storage.update(slug, fn)
    monkeypatch.setattr(gemini, "video", _clip_with_voice)
    prefs.save({"TALKING_SHOTS": True})
    monkeypatch.setattr(config, "VEO_MODEL", "gemini-omni-test")
    shot_id = storage.load(slug)["script"]["scenes"][0]["shots"][0]["id"]
    return slug, shot_id


def _buy(studio, slug, shot_id):
    from app.api import approvals
    usd = talking.options(slug, storage.load(slug))[shot_id]["usd"]
    approvals.make_talking_clip(slug, shot_id, TalkClip(usd=usd))
    return studio.wait(slug)


def test_nothing_is_bought_unless_switched_on_and_the_price_is_confirmed(made):
    from app.api import approvals
    slug, shot_id = made
    with pytest.raises(HTTPException, match="price is now"):
        approvals.make_talking_clip(slug, shot_id, TalkClip(usd=0.01))
    prefs.save({"TALKING_SHOTS": False})
    with pytest.raises(HTTPException, match="Talking shots are off"):
        approvals.make_talking_clip(slug, shot_id, TalkClip(usd=0.28))
    assert "talk" not in storage.find_shot(storage.load(slug), shot_id)


def test_still_mode_allows_only_talking_clips_and_only_when_switched_on(studio, tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(config, "STILLS_MODE", True)
    monkeypatch.setattr(gemini, "client", lambda: None)
    monkeypatch.setattr(gemini, "video_client", lambda: None)
    monkeypatch.setattr(gemini, "_video", lambda *a: (sent.append(a[0]), a[3].write_bytes(b"x")))
    (tmp_path / "i.png").write_bytes(b"png")
    args = ("say it", tmp_path / "i.png", 4, tmp_path / "o.mp4")
    with pytest.raises(RuntimeError, match="still-picture"):
        gemini.video(*args, talking=True)
    prefs.save({"TALKING_SHOTS": True})
    monkeypatch.setattr(gemini, "VEO_MODEL", "gemini-omni-test")
    with pytest.raises(RuntimeError, match="still-picture"):
        gemini.video(*args)                                        # ordinary clips stay off
    token = costs.automatic.set(True)
    try:
        with pytest.raises(RuntimeError, match="waits for you"):
            gemini.video(*args, talking=True)                      # resumed work never buys one
    finally:
        costs.automatic.reset(token)
    assert not sent
    gemini.video(*args, talking=True)
    assert sent == ["say it"]


def test_a_bought_talking_clip_is_used_in_the_video_and_can_be_set_aside(studio, made):
    from app.api import approvals, projects
    slug, shot_id = made
    d = _buy(studio, slug, shot_id)
    talk = storage.find_shot(d, shot_id)["talk"]
    pdir = storage.project_dir(slug)
    assert talk["status"] == "done" and talk["words"].startswith("दृश्य") and d["final"]["stale"]
    assert (pdir / talk["file"].split("?")[0]).exists() and (pdir / talk["preview"].split("?")[0]).exists()
    assert 0 <= talk["score"] <= 1 and not storage.find_shot(d, shot_id).get("clip")     # ordinary clips are untouched
    assert projects.get(slug)["talking"]["stale"] == []

    assembly.assemble(slug, replace=True)
    fitted = list((pdir / "work").glob("talk_*-talk.mp4"))
    assert len(fitted) == 1
    assert abs(media.duration(storage.project_dir(slug) / d["final"]["video"].split("?")[0])
               - storage.load(slug)["final"]["duration"]) < 0.3

    for f in (pdir / "work").glob("talk_*"):
        f.unlink()
    approvals.use_talking_clip(slug, shot_id, TalkUse(use=False))
    assembly.assemble(slug, replace=True)
    assert not list((pdir / "work").glob("talk_*"))

    again = _buy(studio, slug, shot_id)                            # a new clip never writes over the earlier one
    assert storage.find_shot(again, shot_id)["talk"]["file"].split("?")[0].endswith("-2.mp4")
    assert (pdir / talk["file"].split("?")[0]).exists()

    storage.image_file(slug, storage.find_shot(again, shot_id)).write_bytes(b"another picture")
    assert talking.current(slug, storage.load(slug)["script"]["scenes"][0], 0) is None


def test_a_failed_or_interrupted_purchase_keeps_what_was_there(studio, made, monkeypatch):
    from app.pipeline import jobs, talking as buying
    slug, shot_id = made
    d = _buy(studio, slug, shot_id)
    had = storage.find_shot(d, shot_id)["talk"]

    def boom(*a, **k):
        raise RuntimeError("Google said no")
    monkeypatch.setattr(gemini, "video", boom)
    with pytest.raises(RuntimeError, match="said no"):
        buying.make_talking_clip(slug, shot_id)
    talk = storage.find_shot(storage.load(slug), shot_id)["talk"]
    assert talk["file"] == had["file"] and talk["status"] == "done" and "said no" in talk["error"]

    shot = {"id": "1a", "talk": {"status": "running", "before": had}}
    jobs._after_stop({"script": {"scenes": [{"id": 1, "shots": [shot]}]}})
    assert shot["talk"] == had
