"""One full video from the parts, only when asked: separate episodes keep one intro and one ending."""
import subprocess

from app.api import projects, publish_page
from app.media import ffmpeg as media
from app.studio import prefs, series, storage


def part(intro=29.0, cold=30.0, outro=10.0) -> dict:
    return {"final": {"intro_seconds": intro, "cold_open_seconds": cold, "outro_seconds": outro}}


def test_the_intro_stays_on_the_first_part_and_the_ending_on_the_last():
    assert series.without_repeats(part(), True, False, 200)[0] == [(0.0, 190.0)]
    assert series.without_repeats(part(), False, False, 200) == ([(0.0, 30.0), (59.0, 190.0)], 30.0, 29.0)
    assert series.without_repeats(part(), False, True, 200)[0] == [(0.0, 30.0), (59.0, 200)]
    assert series.without_repeats(part(0, 0, 0), False, False, 200)[0] is None      # parts made for one long video


def test_the_kept_seconds_are_what_comes_out(tmp_path):
    src, out = tmp_path / "a.mp4", tmp_path / "b.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=320x180:d=6:r=30", "-f", "lavfi",
                    "-i", "sine=duration=6", "-shortest", "-pix_fmt", "yuv420p", str(src)], check=True)
    media.keep_ranges(src, [(0.0, 1.0), (3.0, 5.0)], out)
    assert abs(media.duration(out) - 3.0) < 0.15


def test_the_full_title_loses_the_part_number_and_its_dot():
    assert series.full_title("कहानी | एपिसोड 2: श्राप • भाग 1") == "कहानी | एपिसोड 2: श्राप"
    assert series.full_title("कहानी | भाग 1") == "कहानी"


def test_the_full_video_of_separate_episodes_is_on_the_publish_page(studio):
    storage.create_project("show", {"topic": "कहानी", "kind": "series", "stage": "done", "settings": {},
                                    "series": {"publish_as": "episodes", "parts": []},
                                    "final": {"video": "publish/v.mp4", "youtube": {"title": "पूरी कहानी"}}})
    assert [x["slug"] for x in publish_page.publish_list()["ready"]] == ["show"]
    storage.update("show", lambda d: d.__setitem__("stage", "parts"))           # not made: only its episodes are listed
    assert publish_page.publish_list()["ready"] == []


def test_a_new_video_plays_the_intro_unless_switched_off(studio, monkeypatch):
    assert projects._intro_mode({"intro": {"file": "x"}}) == "channel" and projects._intro_mode(None) == "default"
    monkeypatch.setattr(prefs, "value", lambda key: False)                      # switched off in Settings
    assert projects._intro_mode({"intro": {"file": "x"}}) == "none"


def test_parts_are_never_told_to_open_on_a_recap():
    for mode in ("episodes", "one"):
        for k in (1, 2):
            notes = series._part_notes({"n": 3, "publish_as": mode}, k, "end")
            assert "recap of the story so far" not in notes and "hook and introduction" not in notes
