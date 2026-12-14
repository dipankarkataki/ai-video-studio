"""PE5.1: takes of single dialogue lines - emotion, pace and pronunciation; compare, use and approve.

Approved lines survive a re-record of the scene; unchanged lines cost nothing."""
import array

import pytest

from app.ai import gemini
from app.api import approvals, projects
from app.api.schemas import NewProject
from app.pipeline import voice
from app.studio import assets, lines, storage, takes
from conftest import TTS_CALLS, ff
from test_pe31 import web  # noqa: F401 - a pytest fixture
# ruff: noqa: F811

BEATS = [{"kind": "line", "speaker": "narrator", "text_hi": "रात बहुत गहरी थी।", "emotion": ""},
         {"kind": "line", "speaker": "asha", "text_hi": "वहाँ कौन है?", "emotion": "scared"},
         {"kind": "line", "speaker": "asha", "text_hi": "मुझे जवाब दो।", "emotion": ""}]


def distinct_tts(monkeypatch):
    """Every recording sounds different, as real takes do."""
    def tts(text, voice_name, out):
        TTS_CALLS.append((voice_name, text))
        out.parent.mkdir(parents=True, exist_ok=True)
        ff("-f", "lavfi", "-i", f"sine=frequency={200 + 7 * len(TTS_CALLS)}:duration=1", "-ar", "24000", "-ac", "1", str(out))
    monkeypatch.setattr(gemini, "tts", tts)


@pytest.fixture
def voiced(studio, monkeypatch):
    """A video with its voice recorded: scene 1 has three lines."""
    distinct_tts(monkeypatch)
    slug = projects.create(NewProject(topic="a voice story", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    def cast(d):
        d["script"]["characters"] = [{"id": "asha", "name": "आशा", "description_en": "x", "gender": "female", "age": "young",
                                      "voice": "Leda"}]
        d["script"]["scenes"][0].update(beats=[dict(b) for b in BEATS], characters=["asha"])
    storage.update(slug, cast)
    approvals.approve_script(slug)
    studio.wait(slug)
    return slug


def same_sound(a: bytes, b: bytes) -> bool:
    """The mixer may round a sample differently from one run to the next; anything audible is far bigger."""
    x, y = array.array("h", a[44:]), array.array("h", b[44:])
    return len(x) == len(y) and max(abs(i - j) for i, j in zip(x, y, strict=True)) <= 8


def url(slug, i=None, tail=""):
    base = f"/api/projects/{slug}/voice/scene/1/lines"
    return base if i is None else f"{base}/{i}{tail}"


def rows(web, slug):
    return {r["i"]: r for r in web.get(url(slug)).json()["lines"]}


def post(studio, web, slug, path, body, confirm=True):
    r = web.post(path + ("?replace_approved=true" if confirm else ""), json=body)
    assert r.status_code == 200, r.text
    studio.wait(slug)


def spent():
    return len(TTS_CALLS)


def wav(slug) -> bytes:
    return (storage.project_dir(slug) / "audio" / "scene-001.wav").read_bytes()


def test_lines_are_listed_with_their_takes(voiced, web):
    got = rows(web, voiced)
    assert [(r["name"], r["emotion"], r["voice"], len(r["takes"])) for r in got.values()] == [
        ("Narrator", "", "Kore", 1), ("आशा", "scared", "Leda", 1), ("आशा", "", "Leda", 1)]
    assert got[1]["current"] == got[1]["takes"][0]["sha"] and got[1]["approved"] is None and "scared" in got[1]["emotions"]


def test_a_new_take_of_one_line_pays_for_that_line_only(studio, voiced, web):
    before, n = wav(voiced), spent()
    post(studio, web, voiced, url(voiced, 1), {"new_take": True})
    assert spent() == n + 1 and TTS_CALLS[-1] == ("Leda", "[scared] वहाँ कौन है?")
    got = rows(web, voiced)
    assert len(got[1]["takes"]) == 2 and got[1]["current"] == got[1]["takes"][1]["sha"] and len(got[2]["takes"]) == 1
    assert not same_sound(wav(voiced), before)


def test_an_earlier_take_can_be_used_again_for_free(studio, voiced, web):
    first = rows(web, voiced)[1]["current"]
    original = wav(voiced)
    post(studio, web, voiced, url(voiced, 1), {"new_take": True})
    n = spent()
    post(studio, web, voiced, url(voiced, 1, "/use"), {"sha": first})
    assert spent() == n and rows(web, voiced)[1]["current"] == first and same_sound(wav(voiced), original)
    assert web.post(url(voiced, 1, "/use"), json={"sha": "0" * 64}).status_code == 409


def test_an_approved_line_survives_a_re_record_of_the_scene(studio, voiced, web):
    first = rows(web, voiced)[1]["current"]
    post(studio, web, voiced, url(voiced, 1), {"new_take": True})
    post(studio, web, voiced, url(voiced, 1, "/approve"), {"sha": first})          # an older take: put in use as well
    assert rows(web, voiced)[1]["current"] == first == rows(web, voiced)[1]["approved"]
    r = web.post(url(voiced, 1), json={"new_take": True})
    assert r.status_code == 409 and "approved" in r.json()["detail"]
    n = spent()
    r = web.post(f"/api/projects/{voiced}/voice/scene/1?replace_approved=true")
    assert r.status_code == 200
    studio.wait(voiced)
    got = rows(web, voiced)
    assert spent() == n + 2 and got[1]["current"] == first                          # the other two were recorded again
    post(studio, web, voiced, url(voiced, 1, "/approve"), {"sha": None})
    assert rows(web, voiced)[1]["approved"] is None
    post(studio, web, voiced, url(voiced, 1), {"new_take": True})
    assert rows(web, voiced)[1]["current"] != first


def test_pace_and_pronunciation_change_one_line_and_leave_captions_alone(studio, voiced, web):
    n = spent()
    length = storage.load(voiced)["script"]["scenes"][0]["audio_duration"]
    post(studio, web, voiced, url(voiced, 2), {"pace": 0.8})
    assert spent() == n                                                            # pace costs nothing
    assert storage.load(voiced)["script"]["scenes"][0]["audio_duration"] > length
    post(studio, web, voiced, url(voiced, 2), {"say": "मुझे… जवाब दो। [whispering]"})
    assert spent() == n + 1 and TTS_CALLS[-1] == ("Leda", "मुझे… जवाब दो।")                # typed tags are not spoken
    sc = storage.load(voiced)["script"]["scenes"][0]
    assert [t["text_hi"] for t in sc["timeline"] if t["kind"] == "line"] == [b["text_hi"] for b in BEATS]
    got = rows(web, voiced)[2]
    assert got["say"] == "मुझे… जवाब दो।" and got["pace"] == 0.8
    post(studio, web, voiced, url(voiced, 2), {"say": "", "pace": 1.0})
    assert spent() == n + 1 and "line_settings" in storage.load(voiced) and not storage.load(voiced)["line_settings"]
    assert web.post(url(voiced, 2), json={"pace": 3}).status_code == 422


def test_emotion_of_one_line_can_be_changed(studio, voiced, web):
    n = spent()
    post(studio, web, voiced, url(voiced, 2), {"emotion": "crying"})
    assert spent() == n + 1 and TTS_CALLS[-1] == ("Leda", "[crying] मुझे जवाब दो।")
    assert storage.load(voiced)["script"]["scenes"][0]["beats"][2]["emotion"] == "crying"
    assert web.post(url(voiced, 2), json={"emotion": "bored"}).status_code == 400
    assert web.post(url(voiced, 9), json={"new_take": True}).status_code == 404
    assert web.get(f"/api/projects/{voiced}/voice/scene/99/lines").status_code == 404


def test_locked_and_approved_voice_overs_are_respected(studio, voiced, web):
    path = takes.scene_voice(1)
    assets.slot_event(voiced, path, "locked")
    n = spent()
    r = web.post(url(voiced, 1), json={"new_take": True, "pace": 0.9})
    assert r.status_code == 409 and spent() == n and "line_settings" not in storage.load(voiced)      # nothing changed
    assets.slot_event(voiced, path, "unlocked")
    approvals.approve_voice(voiced)
    studio.wait(voiced)
    n = spent()
    r = web.post(url(voiced, 1), json={"new_take": True})
    assert r.status_code == 409 and spent() == n and "approved" in r.json()["detail"]
    post(studio, web, voiced, url(voiced, 1), {"new_take": True})                   # once you say yes
    assert spent() == n + 1


def test_unchanged_lines_are_not_listened_to_again_and_a_spoken_tag_is_paid_once(studio, monkeypatch):
    distinct_tts(monkeypatch)
    heard = []

    def listen(slug, items):
        heard.append([tag for _, tag in items])
        return [0] if len(heard) == 1 else []                 # the first take reads its tag aloud
    monkeypatch.setattr(voice, "_spoken_tags", listen)
    slug = projects.create(NewProject(topic="a tagged story", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    storage.update(slug, lambda d: d["script"]["scenes"][0].update(beats=[dict(BEATS[0]), {**BEATS[1], "speaker": "narrator",
                                                                                          "emotion": "urgent"}]))
    approvals.approve_script(slug)
    studio.wait(slug)
    assert heard == [["urgent"]] and len(storage.load(slug)["line_untagged"]) == 1
    n = spent()
    voice.record_voice(slug, [1])                             # nothing changed
    assert spent() == n and heard == [["urgent"]]             # nothing paid: no recording and no listening check
    assert lines.view(slug, storage.load(slug), storage.load(slug)["script"]["scenes"][0])[1]["current"]


def test_the_approval_follows_the_take_you_choose(studio, voiced, web):
    first = rows(web, voiced)[1]["current"]
    post(studio, web, voiced, url(voiced, 1), {"new_take": True})
    second = rows(web, voiced)[1]["current"]
    post(studio, web, voiced, url(voiced, 1, "/approve"), {"sha": second})
    post(studio, web, voiced, url(voiced, 1, "/use"), {"sha": first})
    got = rows(web, voiced)[1]
    assert got["current"] == first and got["approved"] == first
