"""The narrator circle: every narrator line is cut into pieces one clip can say, clips are bought only on a confirmed
price, the circle hides for characters, the end screen and missing clips, and the video is drawn with it. The video
model is faked; FFmpeg and the files are real."""
import io

import pytest
from fastapi import HTTPException
from PIL import Image

from app.ai import gemini
from app.api.schemas import NarratorClips, NewProject, TalkUse
from app.media import circle
from app.media import ffmpeg as media
from app.studio import channels, narrator, prefs, storage, talking

from tests.test_talking import _clip_with_voice, _speech, _wav


def _face(size=(800, 800), colour=(230, 120, 40)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def channel(tmp_path, monkeypatch):
    monkeypatch.setattr(channels, "DIR", tmp_path / "_channels")
    channels.DIR.mkdir()
    return channels.save({"name": "Gyan"})


def test_long_narration_is_cut_at_sentences_then_pauses_into_pieces_one_clip_holds(tmp_path, monkeypatch):
    _wav(tmp_path / "s.wav", _speech([(300, 3.0), (500, 4.0), (700, 5.0), (900, 6.5)], pause=0.4))
    monkeypatch.setattr(talking, "scene_audio", lambda slug, sc: tmp_path / "s.wav")
    monkeypatch.setattr(narrator, "hidden_from", lambda d: 1e9)
    text = "पहला छोटा वाक्य है। दूसरा वाक्य थोड़ा लंबा है। तीसरा वाक्य, जो और भी लंबा है, यहाँ है। चौथा बहुत लंबा वाक्य है जो एक क्लिप में नहीं आता।"
    d = {"script": {"scenes": [{"id": 1, "scene_duration": 21.0, "audio": "a.wav", "timeline": [
        {"kind": "line", "i": 0, "speaker": "narrator", "start": 0.0, "end": 20.2, "text_hi": text},
        {"kind": "line", "i": 1, "speaker": "ravi", "start": 20.2, "end": 21.0, "text_hi": "मैं हूँ।"}]}]}}
    found = narrator.pieces("x", d)
    assert all(p["end"] - p["start"] <= narrator.MOST + 0.01 and not p["long"] for p in found)
    assert " ".join(p["words"] for p in found).split() == text.split()      # every word once, in order
    assert all(b["start"] >= a["end"] - 0.01 for a, b in zip(found, found[1:]))
    assert all(p["seconds"] in talking.VEO_DURATIONS and p["usd"] == talking.price(p["seconds"]) for p in found)
    assert "मैं हूँ।" not in " ".join(p["words"] for p in found)              # a character's line is not narrated
    assert narrator.pieces("x", d)[0]["key"] == found[0]["key"]              # the same words keep the same key


def test_the_circle_joins_close_pieces_and_hides_for_characters_and_the_end_screen():
    p = lambda at, a, b: {"at": at, "a": a, "b": b}                                   # noqa: E731
    one, two, three, four, five = p(0, 0, 4), p(0, 4.5, 8), p(11, 0, 3), p(11, 3.2, 6), p(11, 7.5, 9)
    wins = narrator.windows([three, five, one, four, two], [(14.05, 14.15)], stop=100)
    assert wins == [[one, two], [three], [four, five]]             # a 3 s gap ends one; a 1.5 s pause doesn't;
                                                                   # a character's line, however short, ends one
    assert narrator.windows([one, three], [], stop=5) == [[one]]  # nothing starts inside the end screen


def test_the_end_screen_time_is_kept_free_only_where_the_story_is_on_screen():
    d = {"slug": "x", "settings": {"outro_mode": "none", "intro_mode": "none"},
         "script": {"scenes": [{"scene_duration": 30.0}, {"scene_duration": 20.0}]}}
    assert narrator.hidden_from(d) == 50.0 - narrator.END_SCREEN_S


def test_the_narrator_face_is_a_channel_image_and_a_replaced_one_is_kept(channel):
    cid = channel["id"]
    with pytest.raises(ValueError, match="512"):
        channels.save_media(cid, "narrator", io.BytesIO(_face((300, 300))), "f.png")
    with pytest.raises(ValueError, match="PNG"):
        channels.save_media(cid, "narrator", io.BytesIO(b"x"), "f.gif")
    c = channels.save_media(cid, "narrator", io.BytesIO(_face()), "f.png")
    assert c["narrator"]["name"] == "narrator.png" and c["narrator"]["url"].startswith(f"/channel-files/{cid}/")
    channels.save_media(cid, "narrator", io.BytesIO(_face(colour=(10, 10, 10))), "g.jpg")
    assert channels.media_file(cid, "narrator").name == "narrator.jpg"
    assert len(list((channels.DIR / cid / "previous").glob("narrator-*.png"))) == 1     # never deleted
    assert channels.media_file(cid, "logo") is None and channels.get(cid)["intro"] is None


def test_the_circle_is_drawn_round_in_the_corner_and_only_when_shown(tmp_path):
    media.run(["-f", "lavfi", "-i", "color=c=blue:s=640x360:r=30:d=6", "-f", "lavfi", "-i", "sine=d=6",
               "-pix_fmt", "yuv420p", "-c:a", "aac", str(tmp_path / "v.mp4")])
    media.run(["-f", "lavfi", "-i", "color=c=red:s=1280x720:r=24:d=2", "-pix_fmt", "yuv420p", str(tmp_path / "c.mp4")])
    Image.new("RGB", (1280, 720), (0, 200, 0)).save(tmp_path / "still.png")
    d = circle.apply(tmp_path / "v.mp4", [{"start": 1.0, "end": 4.0, "clips": [(tmp_path / "c.mp4", 0.0)]}],
                     tmp_path / "still.png", tmp_path / "o.mp4", tmp_path, 0.16, 0.025, False)
    assert abs(media.duration(tmp_path / "o.mp4") - 6.0) < 0.1 and d == 102
    _, x, y = circle.place(640, 360, 0.16, 0.025, False)
    cx, cy = x + d // 2, y + d // 2

    def px(t, xx, yy):
        media.run(["-ss", str(t), "-i", str(tmp_path / "o.mp4"), "-frames:v", "1", str(tmp_path / f"f{t}.png")])
        return Image.open(tmp_path / f"f{t}.png").convert("RGB").getpixel((xx, yy))
    assert px(0.5, cx, cy)[2] > 150                               # hidden: the video
    r, g, b = px(1.8, cx, cy)
    assert r > 150 and b < 100                                    # the clip
    r, g, b = px(3.5, cx, cy)
    assert g > 150 and r < 100                                    # after the clip: the narrator's still
    assert px(1.8, x + 2, y + 2)[2] > 150                         # the corner of its square stays video: it is round
    assert px(5.5, cx, cy)[2] > 150                               # hidden again


@pytest.fixture
def made(studio, channel, monkeypatch):
    """A video at review, its channel with a narrator face, and a faked video model."""
    from app.api import projects
    channels.save_media(channel["id"], "narrator", io.BytesIO(_face()), "face.png")
    slug = projects.create(NewProject(topic="a door", duration_min=0.5, research=False, channel_id=channel["id"]))["slug"]
    studio.to_review(slug)
    monkeypatch.setattr(narrator, "END_SCREEN_S", 0.0)
    monkeypatch.setattr(gemini, "video", _clip_with_voice)
    from app.core import config
    monkeypatch.setattr(config, "VEO_MODEL", "gemini-omni-test")          # not whatever this computer's .env says
    prefs.save({"TALKING_SHOTS": True})
    return slug


def _brief(slug):
    return narrator.brief(slug, storage.load(slug))


def test_nothing_is_bought_without_the_setting_and_the_confirmed_price(made):
    from app.api import approvals
    slug = made
    n = _brief(slug)
    assert n["pieces"] == 3 and n["made"] == 0 and n["missing_usd"] == n["total_usd"] > 0
    with pytest.raises(HTTPException, match="price is now"):
        approvals.make_narrator_clips(slug, NarratorClips(usd=0.01))
    prefs.save({"TALKING_SHOTS": False})
    with pytest.raises(HTTPException, match="Talking shots are off"):
        approvals.make_narrator_clips(slug, NarratorClips(usd=n["missing_usd"]))
    assert not (storage.load(slug).get("narrator") or {}).get("clips")


def test_a_video_without_a_narrator_face_offers_no_circle(studio, channel):
    from app.api import approvals, projects
    slug = projects.create(NewProject(topic="a door", duration_min=0.5, research=False, channel_id=channel["id"]))["slug"]
    studio.to_review(slug)
    assert narrator.brief(slug, storage.load(slug)) is None and "narrator_circle" not in projects.get(slug)
    prefs.save({"TALKING_SHOTS": True})
    with pytest.raises(HTTPException, match="no narrator face"):
        approvals.make_narrator_clips(slug, NarratorClips(usd=0))


def test_the_test_buys_only_the_first_seconds_and_the_rest_later(studio, made):
    from app.api import approvals
    slug = made
    n = _brief(slug)
    assert n["test"] and (len(n["test"]) == 1 or n["test_usd"] <= talking.price(narrator.TEST_SECONDS))
    approvals.make_narrator_clips(slug, NarratorClips(usd=n["test_usd"], which="test"))
    studio.wait(slug)
    after = _brief(slug)
    assert after["made"] == len(n["test"]) and not after["running"]
    assert after["test"] == []                    # the test is always the same opening pieces: none is added after it
    assert abs(after["missing_usd"] - (n["missing_usd"] - n["test_usd"])) < 0.01
    if after["missing"]:
        approvals.make_narrator_clips(slug, NarratorClips(usd=after["missing_usd"]))
        studio.wait(slug)
    assert _brief(slug)["made"] == n["pieces"]
    with pytest.raises(HTTPException, match="already has its clip"):
        approvals.make_narrator_clips(slug, NarratorClips(usd=0))


def test_bought_clips_are_drawn_in_the_video_and_the_circle_can_be_turned_off(studio, made):
    from app.api import approvals
    from app.pipeline import assemble as _a  # noqa: F401
    import importlib
    assembly = importlib.import_module("app.pipeline.assemble")
    slug = made
    n = _brief(slug)
    approvals.make_narrator_clips(slug, NarratorClips(usd=n["missing_usd"]))
    d = studio.wait(slug)
    clips = d["narrator"]["clips"]
    pdir = storage.project_dir(slug)
    assert len(clips) == 3 and all(c["status"] == "done" and (pdir / c["file"].split("?")[0]).exists() for c in clips.values())
    assert all(0 <= c["score"] <= 1 for c in clips.values()) and d["final"]["stale"]
    assert all(not sh.get("clip") and not sh.get("talk") for sh in storage.all_shots(d))    # shots untouched

    assembly.assemble(slug, replace=True)
    final = storage.load(slug)["final"]
    check = next(c for c in final["checks"] if c["name"] == "Narrator circle")
    assert check["ok"] and final["narrator_circle"]["lip_synced"] == 3, check
    assert (pdir / "work" / "joined_narrator.mp4").exists()
    assert abs(media.duration(pdir / final["video"].split("?")[0]) - final["duration"]) < 0.3

    (pdir / "work" / "joined_narrator.mp4").unlink()
    approvals.use_narrator_circle(slug, TalkUse(use=False))
    assembly.assemble(slug, replace=True)
    final = storage.load(slug)["final"]
    assert not (pdir / "work" / "joined_narrator.mp4").exists()
    assert not any(c["name"] == "Narrator circle" for c in final["checks"])


def test_a_new_narrator_face_or_changed_words_retire_old_clips_and_nothing_is_overwritten(studio, made, channel):
    from app.api import approvals
    slug = made
    approvals.make_narrator_clips(slug, NarratorClips(usd=_brief(slug)["missing_usd"]))
    d = studio.wait(slug)
    files = [c["file"].split("?")[0] for c in d["narrator"]["clips"].values()]
    channels.save_media(channel["id"], "narrator", io.BytesIO(_face(colour=(20, 90, 200))), "new.png")
    n = _brief(slug)
    assert n["made"] == 0 and n["stale"] == 3                      # another face: the old clips don't match it
    approvals.make_narrator_clips(slug, NarratorClips(usd=n["missing_usd"]))
    d = studio.wait(slug)
    pdir = storage.project_dir(slug)
    assert all((pdir / f).exists() for f in files)                 # the earlier clips are kept
    assert all(c["file"].split("?")[0].endswith("-2.mp4") for c in d["narrator"]["clips"].values())


def test_a_failed_clip_keeps_what_was_there_and_a_stop_clears_the_running_mark(studio, made, monkeypatch):
    from app.api import approvals
    from app.pipeline import jobs
    from app.pipeline import narrator as buying
    slug = made
    approvals.make_narrator_clips(slug, NarratorClips(usd=_brief(slug)["missing_usd"]))
    d = studio.wait(slug)
    had = dict(d["narrator"]["clips"])
    face = narrator.portrait(d)
    channels.save_media(d["settings"]["channel_id"], "narrator", io.BytesIO(_face(colour=(1, 2, 3))), "x.png")

    def boom(*a, **k):
        raise RuntimeError("Google said no")
    monkeypatch.setattr(gemini, "video", boom)
    with pytest.raises(RuntimeError, match="No narrator clip could be made"):
        buying.make_narrator_clips(slug, list(had))
    clips = storage.load(slug)["narrator"]["clips"]
    assert all(clips[k]["file"] == had[k]["file"] and "said no" in clips[k]["error"] for k in had)
    assert not storage.load(slug)["narrator"]["running"]
    assert len(list((face.parent / "previous").glob("narrator-*.png"))) == 1          # the old face was set aside

    storage.update(slug, lambda x: x["narrator"].__setitem__("running", True))
    monkeypatch.setattr(buying.config, "VEO_MODEL", "veo-3")
    with pytest.raises(RuntimeError, match="Gemini Omni"):
        buying.make_narrator_clips(slug, list(had))
    assert not storage.load(slug)["narrator"]["running"]           # an early failure frees the buttons too

    x = {"narrator": {"running": True}, "script": {"scenes": []}}
    jobs._after_stop(x)
    assert x["narrator"]["running"] is False


def test_a_narrator_clip_prompt_asks_for_the_exact_words_from_the_same_face(tmp_path):
    from app.pipeline import narrator as buying
    text = buying.prompt_for({"seconds": 6, "words": "आज की बात।", "start": 1.0, "end": 5.2})
    assert "\"आज की बात।\"" in text and "6-second" in text and "identical" in text and "no cuts" in text
    Image.new("RGB", (900, 1200), (200, 100, 50)).save(tmp_path / "face.png")
    (tmp_path / "p").mkdir()
    import app.pipeline.narrator as mod
    orig = mod._p
    mod._p = lambda slug: tmp_path / "p"
    try:
        start = buying.start_image("x", tmp_path / "face.png")
    finally:
        mod._p = orig
    img = Image.open(start)
    assert img.size == buying.START_SIZE and img.getpixel((640, 360)) == (200, 100, 50)


def test_clips_from_the_one_narrator_picture_are_made_one_at_a_time(studio, made, monkeypatch):
    """The paid-video ledger refuses a second request from a start picture while an earlier one is open; narrator
    clips all start from the same picture, so they must never be sent side by side (23 Dec: 2 of 3 were refused)."""
    import threading
    import time
    from app.api import approvals
    from app.core import config
    slug, lock, busy, most = made, threading.Lock(), [0], [0]
    monkeypatch.setattr(config, "VEO_CONCURRENCY", 4)

    def video(*a, **k):
        with lock:
            busy[0] += 1
            most[0] = max(most[0], busy[0])
        time.sleep(0.05)
        try:
            return _clip_with_voice(*a, **k)
        finally:
            with lock:
                busy[0] -= 1
    monkeypatch.setattr(gemini, "video", video)
    n = _brief(slug)
    approvals.make_narrator_clips(slug, NarratorClips(usd=n["missing_usd"]))
    studio.wait(slug)
    assert most[0] == 1 and _brief(slug)["made"] == n["pieces"]
