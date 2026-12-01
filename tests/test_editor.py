"""Professional picture rules: exact people per frame, labelled references, the inspector's one automatic redraw,
pictures timed to their own words, and stills cut between framings to hold attention."""
from app.ai import gemini, inspect
import importlib

from app.pipeline import images

assemble = importlib.import_module("app.pipeline.assemble")


def _d(tmp_path):
    for n in ("reema", "bimal", "mimi"):
        (tmp_path / f"char-{n}.png").write_bytes(b"x")
    return {"script": {"style_bible": "STYLE", "characters": [
        {"id": n, "name": n.title(), "description_en": f"{n} desc", "ref_image": f"char-{n}.png"}
        for n in ("reema", "bimal", "mimi")],
        "scenes": [{"id": 1, "characters": ["reema", "bimal", "mimi"], "shots": []}]}}


def test_only_the_people_in_the_frame_are_referenced(tmp_path, monkeypatch):
    monkeypatch.setattr(images, "_p", lambda slug: tmp_path)
    d = _d(tmp_path)
    shot = {"id": "1a", "image_prompt_en": "Bimal drives", "people_in_frame": ["bimal"], "extra_people": 0,
            "setting": "inside a moving car at night: dashboard glow, headlights"}
    d["script"]["scenes"][0]["shots"] = [shot]
    refs = images._image_refs(d, "s", shot, tmp_path / "out.png")
    assert [lab for lab, _ in refs] == ["character:Bimal"]          # not all three scene characters
    p = images._shot_prompt(d, shot, shot["image_prompt_en"], avoid="lantern inside the car")
    assert "Main character in the picture: Bimal" in p and "exactly once" in p and "character sheet" in p
    assert "dashboard glow" in p and "lantern" in p
    crowd = images._shot_prompt(d, {**shot, "extra_people": 12}, "workers on the dam")
    assert "any number" in crowd and "12" not in crowd        # background people: ambience, never a count
    none = {**shot, "people_in_frame": []}
    assert "No people in this picture" in images._shot_prompt(d, none, "an empty road")


def test_inspector_redraws_a_bad_picture_once(studio, monkeypatch):
    from app.api import projects
    from app.api.schemas import NewProject
    from app.studio import storage
    slug = projects.create(NewProject(topic="night drive", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    from app.api import approvals
    approvals.approve_script(slug); studio.wait(slug)
    approvals.approve_voice(slug); studio.wait(slug)
    checks = []

    def fake_check(*a, **k):
        checks.append(1)
        bad = len(checks) == 1
        return {"ok": not bad, "problems": [], "fix": "out of place: lantern inside the car" if bad else "", "focus": []}
    calls = []
    monkeypatch.setattr(inspect, "check", fake_check)
    real = gemini.image
    monkeypatch.setattr(gemini, "image", lambda prompt, out, **k: (calls.append(prompt), real(prompt, out, **k)))
    d = storage.load(slug)
    sid = storage.all_shots(d)[-1]["id"]
    images._render_image(slug, sid)
    assert len(calls) == 2 and "lantern inside the car" in calls[1]   # redrawn once, told what to avoid
    sh = storage.find_shot(storage.load(slug), sid)
    assert sh["qa"]["auto_fixed"].startswith("out of place") and sh["qa"]["ok"]


def test_pictures_follow_their_words():
    sc = {"scene_duration": 20.0, "audio_duration": 19.0, "shots": [
        {"narration_part": "a" * 30}, {"narration_part": "b" * 90}],
        "timeline": [{"kind": "line", "start": 0, "end": 5.1}, {"kind": "line", "start": 5.3, "end": 19}]}
    spans = assemble.shot_spans(sc)
    assert abs(sum(spans) - 20) < 0.01
    assert abs(spans[0] - 4.9) < 0.01            # snapped to the real pause at 5.1 s, then 0.2 s earlier: the picture leads the voice
    assert assemble.shot_spans({"scene_duration": 9, "shots": [{}]}) == [9]


def test_long_still_is_cut_between_framings(tmp_path, monkeypatch):
    from app.media import ffmpeg as media
    made = []
    monkeypatch.setattr(media, "still_to_clip", lambda img, secs, out, *a, **k: made.append(("wide", round(secs, 2))))
    monkeypatch.setattr(media, "run", lambda args: made.append(("punch", args[-1])))
    outs = media.still_edit(tmp_path / "i.png", 14, tmp_path / "c.mp4", focus=[{"x": .5, "y": .2, "w": .2, "h": .3}], beat=4.5)
    assert len(outs) == 3 and made[0][0] == "wide" and [m[0] for m in made[1:]] == ["punch", "punch"]
    assert len(media.still_edit(tmp_path / "i.png", 4, tmp_path / "d.mp4", focus=[{"x": 0, "y": 0, "w": .2, "h": .2}])) == 1
    assert len(media.still_edit(tmp_path / "i.png", 14, tmp_path / "e.mp4", focus=[])) == 1   # no focal point: one move
