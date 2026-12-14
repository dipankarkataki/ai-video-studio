"""PE5.3: the voice is compared with the captions by a speech model on this computer. Here a stand-in plays whisper-cli:
the same arguments, the same .txt files. Nothing is downloaded and lines are only flagged."""
import json
import os
import sys

import pytest

from app.media import transcribe
from app.studio import speech_check, storage
from conftest import TTS_CALLS
from test_pe31 import web  # noqa: F401 - a pytest fixture
from test_pe51 import BEATS, voiced  # noqa: F401 - a pytest fixture
# ruff: noqa: F811

FAKE = """#!{python}
import json, sys, wave
from pathlib import Path
args = sys.argv[1:]
home = Path(__file__).parent
files = [args[i + 1] for i, a in enumerate(args) if a == "-f"]
with open(home / "asked.json", "a") as f:
    shapes = []
    for p in files:
        with wave.open(p) as w:
            shapes.append([w.getframerate(), w.getnchannels(), round(w.getnframes() / w.getframerate(), 2)])
    f.write(json.dumps({{"args": args, "shapes": shapes}}) + "\\n")
if (home / "broken").exists():
    sys.exit("model file is damaged")
heard = json.loads((home / "heard.json").read_text(encoding="utf-8"))
for n, p in enumerate(files):
    Path(p + ".txt").write_text(heard[n % len(heard)] + "\\n", encoding="utf-8")
"""


@pytest.fixture
def whisper(tmp_path, monkeypatch):
    home = tmp_path / "_whisper"
    home.mkdir()
    cli, model = home / "whisper-cli", home / "ggml-test.bin"
    cli.write_text(FAKE.format(python=sys.executable), encoding="utf-8")
    os.chmod(cli, 0o755)
    model.write_bytes(b"not a real model")
    monkeypatch.setattr(transcribe, "CLI", str(cli))
    monkeypatch.setattr(transcribe, "MODEL", model)

    def heard(*texts):
        (home / "heard.json").write_text(json.dumps(list(texts)), encoding="utf-8")
    heard(*[b["text_hi"] for b in BEATS])
    heard.home = home
    return heard


def test_small_differences_of_spelling_are_not_flags():
    for written, heard in (("वहाँ कौन है?", "वहां कौन है"), ("ज़रूरत पड़ी।", "जरूरत पडी"), ("Hello, World!", "hello world")):
        assert speech_check.likeness(written, heard) == 1.0, written
    assert speech_check.likeness("वहाँ कौन है?", "आज मौसम अच्छा है") < speech_check.ALIKE
    assert speech_check.likeness("वहाँ कौन है?", "") == 0.0


def test_without_the_program_or_the_model_it_says_so_and_does_nothing(studio, voiced, web, monkeypatch, tmp_path):
    monkeypatch.setattr(transcribe, "MODEL", tmp_path / "ggml-none.bin")
    got = web.get(f"/api/projects/{voiced}/speech-check").json()
    assert not got["available"] and "never downloaded by the studio" in got["note"] and got["voiced"] and got["result"] is None
    r = web.post(f"/api/projects/{voiced}/speech-check")
    assert r.status_code == 409 and "speech model" in r.json()["detail"]
    monkeypatch.setattr(transcribe, "CLI", "no-such-program")
    assert "not installed" in web.get(f"/api/projects/{voiced}/speech-check").json()["note"]
    with pytest.raises(RuntimeError):
        transcribe.transcribe([tmp_path / "x.wav"])


def test_each_line_is_heard_and_only_the_different_ones_are_flagged(studio, voiced, web, whisper):
    whisper(BEATS[0]["text_hi"], "आज मौसम अच्छा है", "[पीछे बहुत तेज़ संगीत बज रहा है और लोग तालियाँ बजा रहे हैं] " + BEATS[2]["text_hi"])
    n, audio = len(TTS_CALLS), (storage.project_dir(voiced) / "audio" / "scene-001.wav").read_bytes()
    assert web.post(f"/api/projects/{voiced}/speech-check").status_code == 200
    studio.wait(voiced)
    asked = [json.loads(x) for x in (whisper.home / "asked.json").read_text().splitlines()]
    assert len(asked) == 1 and asked[0]["args"][asked[0]["args"].index("-l") + 1] == "hi"       # one load, in Hindi
    assert all(rate == 16000 and channels == 1 and seconds > 0.3 for rate, channels, seconds in asked[0]["shapes"])
    got = web.get(f"/api/projects/{voiced}/speech-check").json()
    lines = len(asked[0]["shapes"])
    assert got["available"] and got["current"] and got["result"]["lines"] == lines >= 3
    assert [(f["scene"], f["line"], f["heard"]) for f in got["result"]["flagged"] if f["scene"] == 1] == [(1, 1, "आज मौसम अच्छा है")]
    assert len(TTS_CALLS) == n and (storage.project_dir(voiced) / "audio" / "scene-001.wav").read_bytes() == audio
    assert not (storage.project_dir(voiced) / "work" / "speech-check").exists()
    storage.update(voiced, lambda d: (d["script"]["scenes"][0].update(audio_v=1), None)[1])
    assert not web.get(f"/api/projects/{voiced}/speech-check").json()["current"]                 # recorded again since


def test_a_model_that_fails_is_reported_and_saves_nothing(studio, voiced, whisper):
    (whisper.home / "broken").write_text("")
    with pytest.raises(RuntimeError, match="damaged"):
        speech_check.run(voiced)
    assert "speech_check" not in storage.load(voiced)


def test_a_video_without_a_voice_is_refused(studio, web, whisper):
    storage.create_project("silent", {"topic": "x"})
    r = web.post("/api/projects/silent/speech-check")
    assert r.status_code == 409 and "Record the voice" in r.json()["detail"]
