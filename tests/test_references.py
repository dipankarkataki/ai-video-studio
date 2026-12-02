"""Study a video: checked upload, free measurements, one AI study, a project from the plan."""
import io
import shutil
import subprocess

import pytest

from app.core import tasks
from app.media import ffmpeg as media
from app.studio import references as refs
from app.studio import storage

STUDY = {"title": "A night train", "study": {"genre": "horror", "audience": "adults", "format": "story", "language": "Hindi"},
         "scores": [], "strengths": [], "weaknesses": [], "story_mode": "fiction",
         "plan": {"recipe": "Open inside the threat.", "ideas": [{"title_hi": "पुराना किला", "title_hinglish": "Purana Qila", "logline": "A fort at night"}],
                  "minutes": 40, "hook_line_hi": "दरवाज़ा खुला था।", "structure": ["hook", "twist"], "look": "dark", "narration": "slow",
                  "camera": "push in", "sound": "wind", "thumbnail": "a door", "steps": [], "studio_cannot": [], "do_not_copy": ["its train"]},
         "safety": {"verdict": "ok", "issues": [], "how_to_make_safe": ""}}


@pytest.fixture
def clip(tmp_path, monkeypatch):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is not installed")
    monkeypatch.setattr(refs, "DIR", tmp_path / "_refs")
    p = tmp_path / "in.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x180:d=2:r=25", "-f", "lavfi", "-i",
                    "color=blue:s=320x180:d=2:r=25", "-f", "lavfi", "-i", "sine=d=4", "-filter_complex", "[0][1]concat=n=2:v=1:a=0[v]",
                    "-map", "[v]", "-map", "2:a", "-metadata", "location=+28.6+077.2/", str(p)], check=True)
    return p


def _wait(rid):
    t = tasks.find(f"reference:{rid}")
    if t:
        tasks.wait(t["id"], 60)
    return refs.view(refs.get(rid))


def test_a_video_is_measured_studied_once_and_made_into_a_project(studio, clip, monkeypatch):
    calls = []

    def watch(proxy, prompt):
        assert "location" not in media.probe(proxy)["format"].get("tags", {})      # no location leaves this computer
        calls.append(prompt)
        return STUDY
    monkeypatch.setattr(refs, "_watch", watch)
    rec = refs.add(io.BytesIO(clip.read_bytes()), "train.mp4", "a haunted fort")
    done = _wait(rec["id"])
    assert done["state"] == "done" and done["numbers"]["cuts"] == 1 and done["numbers"]["has_sound"]
    assert "a haunted fort" in calls[0] and not (refs.DIR / rec["id"] / "proxy.mp4").exists()
    assert refs.add(io.BytesIO(clip.read_bytes()), "again.mp4")["state"] == "done" and len(calls) == 1     # never paid twice
    assert [x["id"] for x in refs.listing()] == [rec["id"]] and refs.listing("another-channel") == []
    slug = refs.make(rec["id"])
    d = storage.load(slug)
    assert d["settings"]["genre"] == "horror" and d["settings"]["duration_min"] <= 15 and "copy nothing" in d["settings"]["notes"]
    refs.delete(rec["id"])
    assert refs.listing() == [] and list((refs.DIR / ".trash").iterdir())


def test_a_refused_topic_a_wrong_file_and_a_failed_study(studio, clip, monkeypatch):
    with pytest.raises(ValueError, match="video file"):
        refs.add(io.BytesIO(b"x"), "notes.txt")
    with pytest.raises(ValueError, match="playable"):
        refs.add(io.BytesIO(b"not a video"), "bad.mp4")
    with pytest.raises(KeyError):
        refs.get("../../etc")
    assert not list(refs.DIR.glob(".upload-*"))

    def boom(proxy, prompt):
        raise RuntimeError("Google could not read this video")
    monkeypatch.setattr(refs, "_watch", boom)
    rid = refs.add(io.BytesIO(clip.read_bytes()), "train.mp4")["id"]
    assert _wait(rid)["state"] == "error"
    monkeypatch.setattr(refs, "_watch", lambda *a: {**STUDY, "safety": {"verdict": "refuse", "issues": ["hate"], "how_to_make_safe": ""}})
    refs.start(rid)
    assert _wait(rid)["state"] == "done"
    with pytest.raises(ValueError, match="content rules"):
        refs.make(rid)
