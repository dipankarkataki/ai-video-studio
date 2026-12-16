"""The first 30 seconds: the story starts right after a short disclaimer, a new picture every few seconds in the
opening, and mandatory twist markers in the script (from the channel's retention data)."""
import subprocess

from app.ai import llm
from app.media import ffmpeg as media
from app.pipeline.jobs import shots_for
from app.studio import branding, growth


def _colour(path, t):
    """The average red/blue of the frame at t seconds."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1", "-vf", "scale=4:4",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    px = [raw[i:i + 3] for i in range(0, len(raw), 3)]
    r, b = sum(p[0] for p in px) / len(px), sum(p[2] for p in px) / len(px)
    return "red" if r > b else "blue"


def test_the_order_is_disclaimer_story_intro_ending(tmp_path):
    clips = {}
    for name, colour, secs in (("disc", "blue", 2), ("main", "red", 3), ("intro", "blue", 2), ("outro", "red", 2)):
        clips[name] = tmp_path / f"{name}.mp4"
        media.run(["-f", "lavfi", "-i", f"color=c={colour}:s=320x180:d={secs}:r=30", "-f", "lavfi",
                   "-i", f"sine=f=440:d={secs}", "-shortest", *media.V_ENC, *media.A_ENC, str(clips[name])])
    out = tmp_path / "final.mp4"
    media.join_with_bumpers([clips["disc"], None], clips["main"], [clips["intro"], clips["outro"]], out)
    assert abs(media.duration(out) - 9.0) < 0.3                            # nothing lost, nothing doubled
    assert [_colour(out, t) for t in (1.0, 3.5, 6.0, 8.0)] == ["blue", "red", "blue", "red"]


def test_subtitles_and_chapters_follow_the_cold_open(tmp_path):
    srt = tmp_path / "a.srt"
    media.make_srt([{"narration_hi": "पहला", "start": 0.0, "speech": 2.0},
                    {"narration_hi": "दूसरा", "start": 5.0, "speech": 2.0}], srt, offset=10.0, offset_from=5.0)
    text = srt.read_text()
    assert "00:00:00,000" in text and "00:00:15,000" in text               # the hook stays at 0:00, the rest after the intro

    d = {"final": {"intro_seconds": 10.0, "cold_open_seconds": 5.0},
         "script": {"scenes": [{"id": 1, "scene_duration": 5.0}, {"id": 2, "scene_duration": 7.0}]}}
    assert [x["start"] for x in growth.scene_timeline(d)] == [0.0, 15.0]
    d["final"]["cold_open_seconds"] = 0.0
    assert [x["start"] for x in growth.scene_timeline(d)] == [10.0, 15.0]  # no cold open: everything after the intro


def test_opening_gets_a_new_picture_every_few_seconds():
    s = {"still_seconds": 14}
    at, early, later = 0.0, 0, 0
    for secs in (18, 22, 30, 25):
        n, _ = shots_for(secs, s, start=at)
        early, later = (early + n, later) if at < 30 else (early, later + n)
        at += secs
    assert early >= 7          # the first 40 s: about one picture every 5 s (was 3)
    assert later == 4          # after that: the normal ~14 s per picture (no extra spend)
    assert shots_for(18, {"still_seconds": 14, "studio": {"OPENING_PICTURE_SECONDS": 0}})[0] == 1   # setting off


def test_beat_sheet_has_the_twist_markers():
    sheet = llm.beat_sheet(4.2, "horror")
    assert "0:45" in sheet and "1:30" in sheet and "2:16" in sheet and "CLIMAX" in sheet and "FINAL TWIST" in sheet
    assert "FIRST SURPRISE" in llm.beat_sheet(5, "educational")    # factual videos get factual turns
    assert llm.beat_sheet(1, "horror") == ""                       # Shorts: no beat sheet
    assert "COLD OPEN" in llm.SCRIPT_SYSTEM and "NEVER open with weather" in llm.SCRIPT_SYSTEM


def test_an_intro_uploaded_again_as_the_ending_is_the_same_clip(tmp_path):
    (tmp_path / "intro.mp4").write_bytes(b"clip")
    (tmp_path / "outro.mp4").write_bytes(b"clip")
    (tmp_path / "other.mp4").write_bytes(b"else")
    assert branding.same_clip(tmp_path / "intro.mp4", tmp_path / "outro.mp4")
    assert not branding.same_clip(tmp_path / "intro.mp4", tmp_path / "other.mp4") and not branding.same_clip(None, None)
