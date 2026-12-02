"""Sound effects fall back to a similar sound; the mix keeps the narrator on top and the background audible."""
import re
import subprocess

from app.ai import llm
from app.media import ffmpeg as media
from app.media import sfx


def _lufs(path, start=0.0, dur=None):
    args = ["ffmpeg", "-hide_banner", "-ss", str(start)] + (["-t", str(dur)] if dur else []) + ["-i", str(path), "-af", "ebur128", "-f", "null", "-"]
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", subprocess.run(args, capture_output=True, text=True).stderr)[-1])


def test_similar_sound_when_the_exact_one_is_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(sfx, "FOUND", tmp_path)
    monkeypatch.setattr(sfx, "INDEX", tmp_path / "index.json")
    monkeypatch.setattr(sfx, "library", lambda: [{"id": "lib:door.wav", "desc": "old wooden door creak", "file": tmp_path / "door.wav"}])
    monkeypatch.setattr(llm, "_json", lambda *a, **k: {"items": [
        {"sound": "iron gate creak", "match": "", "keywords": "iron gate creak", "broad_keywords": "metal creak", "similar": "lib:door.wav"},
        {"sound": "dragon roar", "match": "", "keywords": "dragon roar", "broad_keywords": "monster roar", "similar": ""}]})
    searched = []
    monkeypatch.setattr(sfx, "_search", lambda kw: searched.append(kw) or [])     # nothing online at all
    out = sfx.resolve_many(["iron gate creak", "dragon roar"])
    assert out["iron gate creak"]["similar"] and out["iron gate creak"]["path"].endswith("door.wav")   # library stand-in
    assert out["dragon roar"] is None                                                                   # nothing close
    assert sorted(searched) == sorted(["iron gate creak", "metal creak", "dragon roar", "monster roar"])               # one broader try each


def test_mix_levels(tmp_path):
    run = lambda *a: subprocess.run(["ffmpeg", "-loglevel", "error", *a], check=True)   # noqa: E731
    run("-f", "lavfi", "-i", "sine=f=220:d=3,volume=0.05", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
        "-filter_complex", "[0:a]aresample=48000[a];[1:a]atrim=duration=3[b];[a][b]concat=n=2:v=0:a=1", "-ac", "1", str(tmp_path / "v.wav"))
    run("-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.9:d=6", str(tmp_path / "b.wav"))
    run("-f", "lavfi", "-i", "color=c=gray:s=320x180:d=6:r=30", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(tmp_path / "c.mp4"))
    media.build_scene([tmp_path / "c.mp4"], tmp_path / "v.wav", 6.0, tmp_path / "s.mp4", bed=tmp_path / "b.wav", bed_volume=1.0)
    speaking, bed_only = _lufs(tmp_path / "s.mp4", 0.5, 2.0), _lufs(tmp_path / "s.mp4", 3.8, 1.8)
    assert -18 <= speaking <= -14                 # a very quiet voice is brought up to the narration level
    assert -31 <= bed_only <= -25                 # a loud background is brought down, but stays audible
    assert speaking - bed_only >= 9               # the narrator is clearly on top


def test_find_similar_asks_again_for_the_main_sound_only(monkeypatch, tmp_path):
    monkeypatch.setattr(sfx, "FOUND", tmp_path)
    monkeypatch.setattr(sfx, "INDEX", tmp_path / "index.json")
    monkeypatch.setattr(sfx, "library", lambda: [])
    monkeypatch.setattr(llm, "_json", lambda *a, **k: {"items": []})
    asked = []
    monkeypatch.setattr(sfx, "_fetch", lambda desc, kw, broad="": asked.append((desc, kw, broad)))
    full = "heavy footsteps on wet mud and bamboo snapping"
    assert sfx.resolve_many([full], similar_first=True)[full] is None
    assert asked[-1] == ("heavy footsteps on wet mud", "heavy footsteps on wet mud", "footsteps mud")
