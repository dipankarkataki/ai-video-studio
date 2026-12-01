"""Saving resources: the picture memory never pays twice for the same picture, background people never cost a
redraw, and the Studio Doctor audits the studio for free and turns findings into fixes."""
import io
import json
import time

import pytest
from PIL import Image

from app.ai import gemini, inspect, picture_memory
from app.core import costs


def _png(color=(10, 20, 30)) -> bytes:
    b = io.BytesIO()
    Image.new("RGB", (64, 36), color).save(b, "PNG")
    return b.getvalue()


def test_same_picture_request_is_never_paid_twice(tmp_path, monkeypatch):
    monkeypatch.setattr(picture_memory, "DIR", tmp_path / "mem")
    monkeypatch.setattr(costs, "DIR", tmp_path / "costs")
    drawn = []

    def draw(prompt, out, refs, aspect, edit, size=""):
        drawn.append(prompt)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(_png((len(drawn), 0, 0)))
    monkeypatch.setattr(gemini, "_draw_image", draw)
    sheet = tmp_path / "char-reema.png"
    sheet.write_bytes(_png((1, 1, 1)))
    refs = [("character:Reema", sheet)]
    gemini.image("Reema at the dam", tmp_path / "a.png", refs=refs)
    gemini.image("Reema at the dam", tmp_path / "b.png", refs=refs)           # same request → reused
    assert len(drawn) == 1 and (tmp_path / "b.png").read_bytes() == (tmp_path / "a.png").read_bytes()
    gemini.image("Reema at the dam", tmp_path / "c.png", refs=refs, fresh=True)   # the creator asked for a new take
    assert len(drawn) == 2
    sheet.write_bytes(_png((2, 2, 2)))                                          # character redesigned → new picture
    gemini.image("Reema at the dam", tmp_path / "d.png", refs=refs)
    gemini.image("Reema at the dam at night", tmp_path / "e.png", refs=refs)   # other words → new picture
    assert len(drawn) == 4
    s = picture_memory.savings()
    assert s["reuses"] == 1 and s["saved_usd"] > 0


def test_economy_run_again_reuses_every_picture(studio, monkeypatch):
    from app.ai import batch_images
    from app.api import approvals, projects
    from app.api.schemas import NewProject
    from app.core import cancel
    from app.pipeline import images
    from app.studio import storage
    slug = projects.create(NewProject(topic="economy twice", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    approvals.approve_script(slug); studio.wait(slug)
    approvals.approve_voice(slug); studio.wait(slug)
    storage.update(slug, lambda x: x["settings"].__setitem__("image_mode", "economy"))
    ids = [s["id"] for s in storage.all_shots(storage.load(slug))]
    submitted = []
    monkeypatch.setattr(batch_images, "submit", lambda items, label: submitted.append(items) or "batches/x")
    monkeypatch.setattr(batch_images, "status", lambda name: {"done": True, "ok": True, "succeeded": len(ids), "state": "OK"})
    monkeypatch.setattr(batch_images, "results", lambda name: {k: _png() for k in ids})
    monkeypatch.setattr(cancel, "sleep", lambda s: None)
    images.generate_images(slug, ids)
    assert len(submitted) == 1
    images.generate_images(slug, ids)                     # the same pictures asked for again (a re-run)
    assert len(submitted) == 1                            # nothing sent to Google, nothing paid
    d = storage.load(slug)
    assert all(s["image_status"] == "done" for s in storage.all_shots(d))
    assert any("reused for free" in e["event"] for e in d["log"])


def test_background_people_never_cost_a_redraw(tmp_path, monkeypatch):
    """With no main character in the shot, a crowd count is never a serious problem."""
    from google.genai import types  # noqa: F401 - check() imports it
    pic = tmp_path / "p.png"
    pic.write_bytes(_png())

    class R:
        text = json.dumps({"people_seen": 14, "focus": [], "problems": [
            {"kind": "wrong_people_count", "detail": "Expected 12 workers, 14 visible"}]})
    monkeypatch.setattr(gemini, "client", lambda: type("C", (), {"models": type("M", (), {"generate_content": staticmethod(lambda **k: R())})()})())
    monkeypatch.setattr(gemini, "_retry", lambda fn, **k: fn())
    qa = inspect.check(pic, "workers on the dam", "", [], 12)
    assert qa["ok"] and not qa["problems"]
    qa = inspect.check(pic, "Reema on the dam", "", ["Reema"], 12)            # a main character → it matters
    assert not qa["ok"]


def _entry(project, step, kind, usd, note=""):
    return {"at": time.time() - 3600, "project": project, "step": step, "model": "m", "kind": kind, "in": 0, "out": 0,
            "seconds": 0, "usd": usd, **({"note": note} if note else {})}


def test_doctor_finds_waste_and_applies_a_setting_fix(studio, monkeypatch):
    from app.studio import doctor, prefs, storage
    storage.create_project("dam", {"slug": "dam", "topic": "dam", "stage": "images", "settings": {},
                                   "script": {"title_en": "Dam", "characters": [], "scenes": [
                                       {"id": 1, "shots": [{"id": f"1{c}"} for c in "abcd"]}]}})
    costs.DIR.mkdir(parents=True, exist_ok=True)
    rows = [_entry("dam", "images", "image", 0.08) for _ in range(30)]
    (costs.DIR / f"{time.strftime('%Y-%m')}.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    prefs.save({"IMAGE_MODE_DEFAULT": "now"})
    r = doctor.report()
    ids = {f["id"]: f for f in r["findings"]}
    assert "repeat-pictures" in ids and ids["repeat-pictures"]["saving_usd_month"] > 0
    full = ids["full-price-pictures"]
    assert full["fix"] == {"kind": "setting", "changes": {"IMAGE_MODE_DEFAULT": "economy"}, "label": "Make Economy the default",
                           "auto": True}
    doctor.apply("full-price-pictures")
    assert prefs.value("IMAGE_MODE_DEFAULT") == "economy"
    r = doctor.report()
    assert r["applied"][-1]["id"] == "full-price-pictures"
    doctor.snooze("repeat-pictures")
    assert "repeat-pictures" not in {f["id"] for f in doctor.report()["findings"]}


def test_doctor_turns_log_errors_into_a_brief_for_claude(studio, monkeypatch, tmp_path):
    from app.core import logs
    from app.studio import doctor
    monkeypatch.setattr(logs, "LOG_DIR", tmp_path / "logs")
    (tmp_path / "logs").mkdir()
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    (tmp_path / "logs" / "app.log").write_text(
        f"{now},001 ERROR   studio.shot: [abc123] Broken pipe\n"
        f"{now},002 ERROR   studio.shot: [abc124] Broken pipe\n"
        f"{now},003 ERROR   studio.api: [abc125] division by zero\n"
        "Traceback (most recent call last):\n  File \"/x/tests/test_x.py\", line 1, in t\n")
    found = doctor.check_errors()
    assert len(found) == 1                              # the test-made error is not a studio problem
    f = found[0]
    assert "2 times" in f["title"] and f["fix"]["kind"] == "code"
    assert "Broken pipe" in f["fix"]["prompt"] and "save resources" in f["fix"]["prompt"]


def test_doctor_api(studio):
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        r = c.post("/api/doctor/run").json()
        assert "findings" in r and "summary" in r
        assert c.post("/api/doctor/nothing/apply").status_code == 404


def test_fixed_error_closes_and_reopens_when_it_happens_again(studio, monkeypatch, tmp_path):
    from app.core import logs
    from app.studio import doctor
    monkeypatch.setattr(logs, "LOG_DIR", tmp_path / "logs")
    (tmp_path / "logs").mkdir()
    log = tmp_path / "logs" / "app.log"
    then = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 60))
    log.write_text(f"{then},001 ERROR   studio.shot: [abc123] Broken pipe\n")
    fid = doctor.check_errors()[0]["id"]
    doctor.resolve(fid)
    assert fid not in {f["id"] for f in doctor.report()["findings"]}       # marked fixed: the card closes
    later = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + 2))
    log.write_text(log.read_text() + f"{later},001 ERROR   studio.shot: [abc999] Broken pipe\n")
    again = [f for f in doctor.check_errors() if f["id"] == fid]
    assert again and "1 time" in again[0]["title"]                          # it happened again: back, counting anew
    with pytest.raises(KeyError):
        doctor.resolve("full-price-pictures")                               # only errors can be marked fixed


def test_waiting_lessons_are_raised_only_after_an_analysis_could_tidy_them(studio, monkeypatch):
    from app.studio import channels, doctor, growth, playbook
    monkeypatch.setattr(channels, "list_all", lambda: [])
    monkeypatch.setattr(playbook, "PER_AREA", 0)                            # every learned lesson waits
    for text in ["Open on a scream", "Show the monster's shadow first", "Ask a riddle before the title",
                 "Start with a ticking clock", "Name the victim in second one", "Cut to black after a whisper"]:
        playbook.add(None, "hook", text, source="youtube")
    assert doctor.check_memory() == []                                      # the next analysis tidies them: quiet
    growth._write("insights.json", {"at": time.time() + 1, "lessons_merged": 0})
    f = doctor.check_memory()
    assert f and "Rescan" not in " ".join(f[0]["fix"]["steps"])            # never advises a paid call
