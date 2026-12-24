"""Sound effects that weren't found: listed once across videos, solved with a similar sound first (library before
online, never repeating the exact search), or with your own recording - and used in every video that needs it."""
import pytest
from fastapi.testclient import TestClient

from app.ai import llm
from app.media import sfx
from app.studio import missing_sounds as ms
from app.studio import storage
from conftest import ff

REAL_RESOLVE = sfx.resolve_many          # the studio fixture replaces it with a stub; one test needs the real one


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(sfx, "LIB", tmp_path / "sfx")
    monkeypatch.setattr(sfx, "FOUND", tmp_path / "sfx" / "_found")
    monkeypatch.setattr(sfx, "INDEX", tmp_path / "sfx" / "_found" / "index.json")
    (tmp_path / "sfx" / "_found").mkdir(parents=True)
    return tmp_path / "sfx"


def _video(slug, sounds, stage="voice"):
    beats = [{"kind": "line", "speaker": "narrator", "text_hi": "रात"}]
    beats += [{"kind": "sfx", "sound_en": s, "resolved": {"missing": True}} for s in sounds]
    storage.create_project(slug, {"stage": stage, "topic": slug, "script": {
        "title_hi": slug, "scenes": [{"id": 1, "beats": beats}]}, "final": {"video": "x.mp4"}})


def _resolved(slug):
    return [b.get("resolved") for b in storage.load(slug)["script"]["scenes"][0]["beats"] if b["kind"] == "sfx"]


def test_missing_sounds_are_listed_once_across_videos(studio):
    _video("v1", ["iron gate creak", "owl hoot"])
    _video("v2", ["Iron  gate creak"])
    _video("old", ["iron gate creak"], stage="done")          # approved: left alone
    rows = {r["sound"].lower(): r for r in ms.listing()}
    assert set(rows) == {"iron gate creak", "owl hoot"}
    gate = rows["iron gate creak"]
    assert gate["uses"] == 2 and {v["slug"] for v in gate["videos"]} == {"v1", "v2"}
    assert ms.listing()[0]["sound"].lower() == "iron gate creak"   # most-needed first


def test_find_similar_fills_every_video_and_says_what_is_left(studio, monkeypatch):
    _video("v1", ["iron gate creak", "owl hoot"])
    _video("v2", ["iron gate creak"])
    seen = {}

    def fake(descs, log=print, similar_first=False):
        seen.update(descs=descs, similar_first=similar_first)
        return {"iron gate creak": {"path": "/x/metal-creak.wav", "similar": True}, "owl hoot": None}
    monkeypatch.setattr(sfx, "resolve_many", fake)
    msg = ms.find_similar([], lambda s: None)
    assert seen["similar_first"] and sorted(seen["descs"]) == ["iron gate creak", "owl hoot"]   # one call for all
    assert "Found 1 of 2" in msg and "1 still needs" in msg
    assert _resolved("v2")[0]["path"].endswith("metal-creak.wav")
    assert _resolved("v1")[1] == {"missing": True}
    assert storage.load("v1")["final"]["stale"]                      # Re-make picks the new sound up
    assert [r["sound"] for r in ms.listing()] == ["owl hoot"]


def test_similar_first_takes_a_library_stand_in_and_skips_the_failed_exact_search(studio, lib, monkeypatch):
    (lib / "metal-creak.wav").write_bytes(b"x")
    monkeypatch.setattr(llm, "_json", lambda system, user, schema, **k: {"items": [
        {"sound": "iron gate creak", "match": "lib:metal-creak.wav", "keywords": "iron gate creak",
         "broad_keywords": "metal creak", "similar": ""},
        {"sound": "owl hoot", "match": "", "keywords": "owl hoot night", "broad_keywords": "owl", "similar": ""}]})
    searched = []
    monkeypatch.setattr(sfx, "_fetch", lambda d, kw, broad="": searched.append((kw, broad)))
    out = REAL_RESOLVE(["iron gate creak", "owl hoot"], similar_first=True)
    assert out["iron gate creak"]["similar"] and out["iron gate creak"]["path"].endswith("metal-creak.wav")
    assert searched == [("owl", "")]                                  # only the broader words, once


def test_your_recording_is_kept_and_used_everywhere(studio, lib, tmp_path):
    _video("v1", ["owl hoot"])
    _video("v2", ["owl hoot"])
    rec = tmp_path / "my-owl.wav"
    ff("-f", "lavfi", "-i", "sine=frequency=500:duration=1", str(rec))
    import app.main as m
    with TestClient(m.app, base_url="http://127.0.0.1:8000") as c:
        r = c.post("/api/sounds/missing/upload", data={"sound": "owl hoot"},
                   files={"file": ("my-owl.wav", rec.read_bytes(), "audio/wav")})
    assert r.status_code == 200 and r.json()["used_in"] == 2
    kept = lib / "recorded" / "owl hoot.wav"
    assert kept.exists()                                              # in the library: later videos find it too
    assert _resolved("v1")[0]["path"] == str(kept) and not ms.listing()


def test_find_similar_runs_as_one_background_task(studio, monkeypatch):
    from app.core import tasks
    _video("v1", ["owl hoot"])
    monkeypatch.setattr(sfx, "resolve_many", lambda descs, log=print, similar_first=False: {d: None for d in descs})
    import app.main as m
    with TestClient(m.app, base_url="http://127.0.0.1:8000") as c:
        t = c.post("/api/sounds/missing/similar", json={"sounds": []}).json()
        done = tasks.wait(t["id"], 10)
        assert done["state"] == "done" and "1 still needs" in done["result"]
        assert c.get(f"/api/tasks/{t['id']}").json()["state"] == "done"
        assert c.get("/api/sounds/missing").json()["items"][0]["sound"] == "owl hoot"


def test_spoken_word_recordings_are_never_taken_as_sound_effects(monkeypatch):
    from app.media import sfx

    def page(title):
        return {"title": "File:" + title, "imageinfo": [{"url": "https://upload.wikimedia.org/x.ogg", "size": 10,
                "extmetadata": {"LicenseShortName": {"value": "CC0"}, "Artist": {"value": "a"}}}]}
    names = ["En-us-south-oil.ogg", "LL-Q1860 (eng)-x-lamp.wav", "Lamp pronunciation.ogg", "Door knocker audio.ogg"]
    monkeypatch.setattr(sfx, "_get", lambda url, **kw: {"query": {"pages": {str(i): page(n) for i, n in enumerate(names)}}})
    assert [c["title"] for c in sfx._commons("lamp")] == ["Door knocker audio.ogg"]
