"""Quality upgrades from the research pass: free local picture checks (no redundancy), multi-angle character sheets
with an expression sheet, the continuity ledger, the variation guard, and what each video was made like."""
from PIL import Image

from app.ai import gemini, llm, local_checks
from app.pipeline import images
from app.studio import advisor, growth, storage, variation

REAL_PLAN_SHOTS = llm.plan_shots        # the studio fixture replaces it with a stub; one test needs the real one


def _pattern(path, kind="h", noise=0):
    """A picture with a clear brightness pattern: kind 'h' = bright to dark left to right, 'v' = top to bottom."""
    im = Image.new("L", (160, 90))
    px = im.load()
    for x in range(160):
        for y in range(90):
            px[x, y] = min(255, ((255 - x * 255 // 159) if kind == "h" else (255 - y * 255 // 89)) + (noise if (x + y) % 7 == 0 else 0))
    im.convert("RGB").save(path)
    return path


# ---------------------------------------------------------------- local picture checks

def test_a_near_copy_is_found_and_a_different_picture_is_not(tmp_path):
    a = _pattern(tmp_path / "a.png", "h")
    copy = _pattern(tmp_path / "copy.png", "h", noise=6)
    other = _pattern(tmp_path / "other.png", "v")
    flat = tmp_path / "flat.png"
    Image.new("RGB", (160, 90), (90, 90, 90)).save(flat)
    assert local_checks.near_duplicates(a, [("copy", copy), ("other", other)]) == ["copy"]
    assert local_checks.near_duplicates(flat, [("flat2", flat), ("a", a)]) == []     # nothing to compare in a flat picture
    assert local_checks.near_duplicates(a, [("gone", tmp_path / "missing.png")]) == []


def test_a_picture_like_another_shot_is_redrawn_once_with_a_different_framing(studio, monkeypatch):
    from app.api import approvals, projects
    from app.api.schemas import NewProject
    slug = projects.create(NewProject(topic="night drive", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    approvals.approve_script(slug); studio.wait(slug)
    approvals.approve_voice(slug); studio.wait(slug)
    shots = storage.all_shots(storage.load(slug))
    first, second = shots[0], shots[1]
    out1 = storage.image_file(slug, first)
    _pattern(out1, "h")
    storage.update(slug, lambda x: storage.find_shot(x, first["id"]).__setitem__("image_status", "done"))
    calls = []

    def draw(prompt, out, **k):
        calls.append(prompt)
        _pattern(out, "h" if len(calls) == 1 else "v")     # the first try copies shot 1, the redraw is different
    monkeypatch.setattr(gemini, "image", draw)
    images._render_image(slug, second["id"])
    assert len(calls) == 2 and "too similar to the picture of shot " + first["id"] in calls[1]
    qa = storage.find_shot(storage.load(slug), second["id"])["qa"]
    assert "too similar" in qa["auto_fixed"] and qa["ok"]


# ---------------------------------------------------------------- character sheets and the ledger

def _character_project(slug="cast"):
    storage.create_project(slug, {"stage": "images", "topic": "t", "settings": {}, "script": {
        "style_bible": "STYLE", "title_hi": "t", "scenes": [{"id": 1, "characters": ["reema"], "shots": []}],
        "characters": [{"id": "reema", "name": "Reema", "description_en": "a tall girl in a red shawl"}]}})
    return slug


def test_each_character_gets_a_turnaround_and_an_expression_sheet_drawn_from_it(studio):
    slug = _character_project()
    d = storage.load(slug)
    studio.image_calls.clear()
    images._draw_character(slug, d, d["script"]["characters"][0])
    prompts = [c["prompt"] for c in studio.image_calls]
    assert len(prompts) == 2
    assert "front, three-quarter, side profile and back" in prompts[0]
    assert "six head-and-shoulders portraits" in prompts[1]
    assert studio.image_calls[1]["refs"] and "character:Reema" in studio.image_calls[1]["refs"][0]   # same person
    c = storage.load(slug)["script"]["characters"][0]
    assert c["ref_image"].startswith("images/char-reema") and c["face_image"].startswith("images/face-reema")


def test_the_expression_sheet_can_be_switched_off(studio):
    slug = _character_project("cast2")
    d = storage.load(slug)
    d["settings"] = {"studio": {"EXPRESSION_SHEETS": False}}      # a video keeps the settings it was created with
    studio.image_calls.clear()
    images._draw_character(slug, d, d["script"]["characters"][0])
    assert len(studio.image_calls) == 1
    assert "face_image" not in storage.load(slug)["script"]["characters"][0]


def test_shots_use_the_expression_sheet_unless_a_crowd_of_references_would_dilute_it(tmp_path, monkeypatch):
    monkeypatch.setattr(images, "_p", lambda slug: tmp_path)
    for n in ("a", "b", "c"):
        (tmp_path / f"char-{n}.png").write_bytes(b"x")
        (tmp_path / f"face-{n}.png").write_bytes(b"x")
    d = {"script": {"style_bible": "S", "characters": [
        {"id": n, "name": n.upper(), "description_en": "d", "ref_image": f"char-{n}.png", "face_image": f"face-{n}.png"}
        for n in ("a", "b", "c")], "scenes": [{"id": 1, "characters": ["a", "b", "c"], "shots": []}]}}
    two = images._image_refs(d, "s", {"id": "1a", "people_in_frame": ["a", "b"]}, tmp_path / "o.png")
    assert [lab for lab, _ in two] == ["character:A", "character:B", "expressions:A", "expressions:B"]
    three = images._image_refs(d, "s", {"id": "1a", "people_in_frame": ["a", "b", "c"]}, tmp_path / "o.png")
    assert [lab for lab, _ in three] == ["character:A", "character:B", "character:C"]
    assert "EXPRESSION SHEET - A" in gemini.ref_caption("expressions:A")
    assert "CHARACTER SHEET - A" in gemini.ref_caption("character:A")


def test_the_continuity_ledger_travels_with_every_shot_and_into_the_prompt(monkeypatch):
    ledger = {"location": "the village well", "time_of_day": "night, moonlight only", "props": ["a rusty bucket"],
              "wardrobe": [{"character": "reema", "outfit": "a red shawl and a brass anklet"},
                           {"character": "bimal", "outfit": "a grey coat"}]}
    monkeypatch.setattr(llm, "_json", lambda *a, **k: {"scenes": [{"scene_id": 1, "ledger": ledger, "shots": [
        {"image_prompt_en": "x", "motion_prompt_en": "m", "narration_part": "n", "continuity": "", "people_in_frame": ["reema"],
         "extra_people": 0, "setting": "well"}]}]})
    out = REAL_PLAN_SHOTS({"characters": []}, [{"scene_id": 1, "narration_hi": "n", "visual_en": "v", "n_shots": 2}])
    assert len(out[1]) == 2 and all(s["ledger"] == ledger for s in out[1])        # padded shots keep it too
    d = {"script": {"style_bible": "S", "characters": [{"id": "reema", "name": "Reema", "description_en": "tall"},
                                                      {"id": "bimal", "name": "Bimal", "description_en": "short"}],
                    "scenes": [{"id": 1, "shots": []}]}}
    shot = {"id": "1a", "people_in_frame": ["reema"], "extra_people": 0, "setting": "well", "ledger": ledger}
    p = images._shot_prompt(d, shot, "Reema draws water")
    assert "the village well" in p and "a rusty bucket" in p and "Reema wears a red shawl" in p
    assert "grey coat" not in p                                    # Bimal isn't in this picture


# ---------------------------------------------------------------- variation guard

def _script_project(slug, text, scenes=4, channel="ch1"):
    storage.create_project(slug, {"stage": "script", "topic": slug, "settings": {"channel_id": channel}, "script_version": 1,
                                  "script": {"title_hi": slug, "scenes": [
                                      {"id": i + 1, "narration_hi": text if i == 0 else f"अलग बात {slug} {i} " * 12,
                                       "beats": [{"kind": "sfx", "sound_en": "knock"}]} for i in range(scenes)]}})
    return storage.load(slug)


def test_a_script_that_copies_the_channels_last_video_is_flagged(studio):
    opening = "रात के बारह बजे कुएं के अंदर से खटखट की आवाज़ आई और पूरा गाँव सहम गया " * 3
    _script_project("old", opening)
    new = _script_project("new", opening)
    keys = {t["key"] for t in variation.check(new)}
    assert "variation-open" in keys
    tips = advisor.review(new)
    assert any(t["key"] == "variation-open" and t["action"] for t in tips)       # one click asks for a different version


def test_a_fresh_script_or_another_channel_is_not_flagged(studio):
    _script_project("old", "रात के बारह बजे कुएं के अंदर से खटखट की आवाज़ आई और पूरा गाँव सहम गया " * 3)
    other = _script_project("other-topic", "समुद्र की गहराई में एक अजीब रोशनी चमकती है जिसे किसी ने कभी नहीं देखा " * 3)
    assert not [t for t in variation.check(other) if t["key"] in ("variation-open", "variation-text")]
    same_text_other_channel = _script_project("elsewhere", "रात के बारह बजे कुएं के अंदर से खटखट की आवाज़ आई और पूरा गाँव सहम गया " * 3,
                                              channel="ch2")
    assert variation.check(same_text_other_channel) == []


# ---------------------------------------------------------------- what a video was made like

def test_video_features_are_counted_from_the_project(studio):
    d = {"script": {"characters": [{"id": "a"}], "scenes": [
        {"id": 1, "scene_duration": 30, "narration_hi": "एक दो तीन चार",
         "beats": [{"kind": "sfx", "sound_en": "door"}, {"kind": "line", "speaker": "narrator", "text_hi": "x", "emotion": "whispering"},
                   {"kind": "line", "speaker": "a", "text_hi": "y"}],
         "shots": [{}, {}, {}]},
        {"id": 2, "scene_duration": 30, "narration_hi": "पाँच छह", "beats": [], "shots": [{}, {}, {}]}]}}
    f = growth.video_features(d)
    assert f["opens_with"] == "sound effect" and f["scenes"] == 2
    assert f["pictures_per_minute"] == 6.0 and f["sound_effects_per_minute"] == 1.0
    assert f["dialogue_share_pct"] == 50 and f["emotional_lines"] == 1 and f["opening_pictures"] == 3
    assert growth.video_features(None) == {}


def test_the_advisor_list_shrinks_as_drafts_improve_instead_of_growing():
    from app.pipeline import script as sp
    mk = lambda p, sev="warn", cat="language": {"scene_id": 1, "severity": sev, "category": cat, "problem": p, "suggestion": "x"}
    first = [mk(f"problem number {i} is different", "warn") for i in range(10)] + [mk("tiny polish", "info")]
    shown = sp.converge(first, [], [])
    assert len(shown) == 8                                           # the first check is capped
    applied = ["Apply these fixes: Scene 1: problem number 0 is different -> x"]
    again = [mk("problem number 0 is different"), mk("problem number 1 is different"), mk("small taste point", "info"),
             mk("graphic content for kids", "info", "safety"), mk("new real issue here", "important")]
    out = sp.converge(again, applied, shown)
    texts = [x["problem"] for x in out]
    assert "problem number 0 is different" not in texts              # already applied
    assert "problem number 1 is different" not in texts              # shown last time, not a new finding
    assert "small taste point" not in texts                          # polish is dropped after the first revision
    assert "new real issue here" in texts and "graphic content for kids" in texts


def test_a_failed_agent_task_can_be_restarted_from_runs_and_queue(studio, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as m
    c = TestClient(m.app, base_url="http://127.0.0.1:8000")
    from app.core import tasks
    from app.studio import hub
    started = []
    monkeypatch.setattr(hub, "start", lambda kind, profile=None, **k: (started.append((kind, profile)), {"state": "queued"})[1])
    t = tasks.submit("doctor", "Studio Doctor", lambda say: (_ for _ in ()).throw(RuntimeError("boom")), retry={"type": "agent", "kind": "doctor", "profile": None})
    done = tasks.wait(t["id"])
    assert done["state"] == "error"
    assert c.post(f"/api/tasks/{t['id']}/retry").status_code == 200 and started == [("doctor", None)]
    ok = tasks.submit("x", "fine", lambda say: None, retry={"type": "agent", "kind": "doctor"})
    tasks.wait(ok["id"])
    assert c.post(f"/api/tasks/{ok['id']}/retry").status_code == 409          # only a failed one can be restarted


def test_the_advisor_offers_one_rewrite_for_everything_and_never_lists_long_scenes_twice():
    from app.studio import advisor
    long_text = " ".join(["शब्द"] * 150)
    d = {"slug": "v", "stage": "script", "settings": {"genre": "horror", "duration_min": 0}, "script_version": 2,
         "script": {"scenes": [{"id": 1, "narration_hi": long_text, "beats": []}], "characters": []},
         "review": {"version": 2, "issues": [{"scene_id": 1, "severity": "warn", "problem": "weak hook", "suggestion": "open on a sound"},
                                             {"scene_id": 0, "severity": "warn", "problem": "flat ending", "suggestion": "add a question"}]}}
    tips = advisor.review(d)
    keys = [t["key"] for t in tips]
    assert "long-scenes" in keys
    assert not any("long time" in t["detail"] for t in tips if t["key"] == "script-lint")
    fix = next(t for t in tips if t["key"] == "fix-everything")
    fb = fix["action"]["body"]["feedback"]
    assert "weak hook" in fb and "flat ending" in fb and "Split scene(s) 1" in fb


def test_too_many_characters_for_the_length_and_a_clean_result_are_both_said(studio):
    from app.studio import advisor
    chars = [{"id": f"c{i}", "name": f"N{i}"} for i in range(5)]
    d = {"slug": "v", "stage": "script", "settings": {"genre": "horror", "duration_min": 2}, "script_version": 1,
         "script": {"scenes": [{"id": 1, "narration_hi": "एक दो तीन चार पाँच छह सात आठ नौ दस " * 3, "beats": []}], "characters": chars}}
    assert any(t["key"] == "character-count" for t in advisor.review(d))
    d["settings"]["duration_min"] = 10
    assert not any(t["key"] == "character-count" for t in advisor.review(d))          # five is fine for ten minutes
    ok = {"slug": "v", "stage": "review", "settings": {"genre": "horror"}, "script": {"scenes": []},
          "final": {"checks": [{"name": "a", "ok": True}, {"name": "b", "ok": True}]}}
    assert any(t["key"] == "checks-passed" for t in advisor.review(ok))
    ok["final"]["checks"][1]["ok"] = False
    assert not any(t["key"] == "checks-passed" for t in advisor.review(ok))


def test_the_new_skills_load_and_the_loudness_check_reads_the_meter(tmp_path, monkeypatch):
    from app.bhim import skillbook
    from app.media import ffmpeg
    assert {"accept-or-reject", "youtube-ai-rules"} <= set(skillbook.skills())
    monkeypatch.setattr(ffmpeg, "probe", lambda p: {"streams": [{"codec_type": "video", "width": 1920, "height": 1080}, {"codec_type": "audio"}],
                                                    "format": {"duration": "10"}})
    quiet = "    I:         -27.0 LUFS\n    Peak:       -9.0 dBFS\n"
    monkeypatch.setattr(ffmpeg, "_analyse", lambda p, f: quiet if any("ebur128" in x for x in f)
                        else "silence_start: 0\n" if any("silencedetect" in x for x in f) else "")
    checks = {c["name"]: c for c in ffmpeg.quality_check(tmp_path / "x.mp4", 10, 10)}
    assert not checks["Overall loudness suits YouTube"]["ok"] and not checks["Starts without dead air"]["ok"]


def _scene(i, text, chars=()):
    return {"id": i, "narration_hi": text, "visual_en": f"v{i}", "characters": list(chars), "space": "none", "est_seconds": 5,
            "fact_ids": [], "beats": [{"kind": "line", "speaker": "narrator", "text_hi": text, "emotion": ""}]}


def test_a_section_rewrite_changes_only_those_scenes_and_keeps_the_links(studio, monkeypatch):
    from app.pipeline import script as sp
    from app.ai import llm
    script = {"title_hi": "t", "characters": [{"id": "meera", "name": "M"}],
              "scenes": [_scene(i, f"scene {i} words here and more words " * 3, ["meera"]) for i in range(1, 6)]}
    untouched = {i: script["scenes"][i - 1] for i in (1, 2, 5)}
    assert llm.scene_blocks([4, 3, 1]) == [[1], [3, 4]]
    new34 = [_scene(0, "a new scene three with enough words to be a fair replacement " * 2, ["meera"]),
             _scene(0, "a new scene four that picks up where three ends, also long enough " * 2)]
    out = sp.splice_scenes(script, [3, 4], [{"first": 3, "last": 4, "scenes": new34}])
    texts = [sc["narration_hi"] for sc in out["scenes"]]
    assert len(texts) == 5 and texts[0] == untouched[1]["narration_hi"] and texts[1] == untouched[2]["narration_hi"]
    assert texts[4] == untouched[5]["narration_hi"] and "new scene three" in texts[2] and "picks up" in texts[3]
    assert script["scenes"][2]["narration_hi"].startswith("scene 3")                  # the original is not modified
    import pytest
    with pytest.raises(ValueError, match="not in the story"):                         # a made-up character is refused
        sp.splice_scenes(script, [3], [{"first": 3, "last": 3, "scenes": [_scene(0, "word " * 20, ["ghost"])]}])
    with pytest.raises(ValueError, match="instead of about"):                         # a rewrite that loses the scene is refused
        sp.splice_scenes(script, [3], [{"first": 3, "last": 3, "scenes": [_scene(0, "one")]}])
    with pytest.raises(ValueError, match="does not match"):
        sp.splice_scenes(script, [3], [{"first": 2, "last": 2, "scenes": [_scene(0, "word " * 20)]}])


def test_the_review_does_not_raise_new_points_about_scenes_it_already_passed():
    from app.pipeline import script as sp
    mk = lambda sid, p, sev="warn", cat="language": {"scene_id": sid, "severity": sev, "category": cat, "problem": p, "suggestion": "x"}
    got = sp.converge([mk(2, "fresh taste point on a passed scene"), mk(3, "a real problem in a changed scene"),
                       mk(2, "unsafe detail", "important", "safety"), mk(0, "whole script opinion")],
                      ["Apply: something else"] * 2, [], passed_ids=[1, 2])
    texts = [x["problem"] for x in got]
    assert texts == ["unsafe detail", "a real problem in a changed scene"] or set(texts) == {"unsafe detail", "a real problem in a changed scene"}
    assert sp.scene_hash(_scene(1, "a")) == sp.scene_hash(_scene(1, "a")) != sp.scene_hash(_scene(1, "b"))


def test_every_script_fix_names_the_scenes_it_needs_and_the_api_accepts_them(studio):
    from app.studio import advisor
    d = {"slug": "v", "stage": "script", "settings": {"genre": "horror", "duration_min": 0}, "script_version": 2,
         "script": {"scenes": [_scene(i, "शब्द " * 20) for i in range(1, 5)], "characters": []},
         "review": {"version": 2, "issues": [{"scene_id": 2, "severity": "warn", "category": "hook", "problem": "p2", "suggestion": "s"},
                                             {"scene_id": 4, "severity": "warn", "category": "hook", "problem": "p4", "suggestion": "s"}]}}
    by = {t["key"]: t["action"]["body"]["scenes"] for t in advisor.review(d) if t["action"] and t["action"]["url"].endswith("revise")}
    assert by["ai-0"] == [2] and by["ai-1"] == [4] and by["ai-all"] == [2, 4] and by["fix-everything"] in ([2, 4], [])   # [] when a point is about the whole script
    from app.api.schemas import Feedback
    assert Feedback(feedback="fix it", scenes=[2, 4]).scenes == [2, 4] and Feedback(feedback="fix it").scenes == []


def test_write_script_with_scenes_rewrites_only_them_and_keeps_the_draft_if_the_rewrite_is_unsafe(studio, monkeypatch):
    import pytest
    from app.ai import llm
    from app.pipeline import script as sp
    from app.studio import storage
    scenes = [_scene(i, f"scene {i} " + "word " * 25, ["a"]) for i in range(1, 5)]
    storage.create_project("sec", {"stage": "script", "topic": "t", "script_version": 3,
                                   "settings": {"genre": "horror", "language_style": "conversational", "duration_min": 2, "AUTO_SCRIPT_REVIEW": False},
                                   "script": {"title_hi": "t", "title_en": "t", "slug_en": "t", "style_bible": "s",
                                              "characters": [{"id": "a", "name": "A"}], "scenes": scenes}})
    seen = []
    monkeypatch.setattr(llm, "revise_scenes", lambda script, ids, fb, **k: (seen.append((ids, fb)), [
        {"first": 2, "last": 2, "scenes": [_scene(0, "fresh scene two " + "word " * 25, ["a"])]}])[1])
    sp.write_script("sec", "fix scene two", [2])
    d = storage.load("sec")
    assert [sc["id"] for sc in d["script"]["scenes"]] == [1, 2, 3, 4] and d["script_version"] == 4
    assert d["script"]["scenes"][1]["narration_hi"].startswith("fresh scene two")
    assert d["script"]["scenes"][0]["narration_hi"].strip() == scenes[0]["narration_hi"].strip() and d["script"]["scenes"][2]["narration_hi"].strip() == scenes[2]["narration_hi"].strip()
    assert d["revisions"][-1]["scenes"] == [2] and seen[0][0] == [2]
    monkeypatch.setattr(llm, "revise_scenes", lambda *a, **k: [{"first": 3, "last": 3, "scenes": [_scene(0, "x")]}])
    with pytest.raises(RuntimeError, match="unchanged"):
        sp.write_script("sec", "fix scene three", [3])
    assert storage.load("sec")["script_version"] == 4                                   # nothing was replaced


def test_switching_channel_shows_only_that_channels_videos_and_queues(studio, monkeypatch):
    """Projects, counts, queues and agents of other channels never show while one channel is selected."""
    from app.studio import channels, overview, storage as st
    monkeypatch.setattr(channels, "get", lambda cid: {"id": cid, "name": cid} if cid in ("chA", "chB") else None)
    for slug, ch in (("va", "chA"), ("vb", "chB"), ("vn", None)):
        st.create_project(slug, {"stage": "script", "topic": slug, "settings": {"channel_id": ch} if ch else {}, "queue": ["images"] if ch == "chB" else []})
    st.create_project("pb", {"stage": "script", "topic": "pb", "settings": {}, "part_of": {"id": "vb", "k": 1}})
    assert {c["slug"] for c in overview.cards("chA")} == {"va"}
    assert {c["slug"] for c in overview.cards("chB")} == {"vb", "pb"}            # a part follows its long video
    assert len(overview.cards()) == 4
    rows = overview.runs(overview.cards("chA"), [], "chA")["rows"]
    assert all(r["id"] != "vb" for r in rows)                                    # chB's queued step is not in chA's queue
    assert any(r["id"] == "vb" for r in overview.runs(overview.cards("chB"), [], "chB")["rows"])


def test_two_browsers_can_work_on_two_channels_at_the_same_time(studio, monkeypatch):
    """The channel choice lives in each browser's own cookie: a private window never follows the other window."""
    from fastapi.testclient import TestClient
    import app.main as m
    from app.studio import channels, storage as st
    monkeypatch.setattr(channels, "get", lambda cid: {"id": cid, "name": cid} if cid in ("chA", "chB") else None)
    for slug, ch in (("va", "chA"), ("vb", "chB")):
        st.create_project(slug, {"stage": "script", "topic": slug, "settings": {"channel_id": ch}})
    one = TestClient(m.app, base_url="http://127.0.0.1:8000")
    two = TestClient(m.app, base_url="http://127.0.0.1:8000")          # its own cookie jar = a private window
    assert one.post("/api/active-channel", json={"channel_id": "chA"}).status_code == 200
    assert two.post("/api/active-channel", json={"channel_id": "chB"}).status_code == 200
    slugs = lambda c: {p["slug"] for p in c.get("/api/overview").json()["projects"]}
    assert slugs(one) == {"va"} and slugs(two) == {"vb"}               # not the last one that switched
    assert one.get("/api/active-channel").json()["channel_id"] == "chA" and two.get("/api/active-channel").json()["channel_id"] == "chB"
    assert one.post("/api/active-channel", json={"channel_id": None}).status_code == 200
    assert slugs(one) == {"va", "vb"} and slugs(two) == {"vb"}         # "All channels" in one window leaves the other alone


def test_the_script_writer_is_told_the_exact_sentence_limit_with_a_wrong_and_a_right_example():
    """The Doctor's finding: scripts keep writing 31-42 word sentences. The instruction now gives the number and examples that match the checker."""
    import re
    from app.ai import llm
    from app.studio import quality
    text = llm.SCRIPT_SYSTEM
    assert "SENTENCE LENGTH" in text and "never more than 25 words" in text
    assert 25 < quality.LONG_SENTENCE_WORDS                                 # the instruction is stricter than the check, so obeying it always passes
    pairs = re.findall(r'WRONG \((\d+) words[^)]*\): "([^"]+)"\n\s+RIGHT: "([^"]+)"', text)
    assert len(pairs) == 2
    assert all(int(n) == len(w.split()) for n, w, _ in pairs)                  # the labels tell the truth
    pairs = [(w, r) for _, w, r in pairs]
    for wrong, right in pairs:
        bad = quality.script_lint({"scenes": [{"id": 1, "narration_hi": wrong}]})
        good = quality.script_lint({"scenes": [{"id": 1, "narration_hi": right}]})
        assert any(f["kind"] == "long_sentence" for f in bad)                # the wrong example really is flagged by the checker
        assert not any(f["kind"] == "long_sentence" for f in good)           # the right one passes
        assert max(len(s.split()) for s in quality._sentences(right)) <= 25


def test_a_fix_on_your_own_script_rewrites_only_the_named_scenes(studio, monkeypatch):
    import pytest
    from app.ai import llm
    from app.pipeline import script as sp
    from app.studio import advisor, storage
    scenes = [_scene(i, f"scene {i} " + "word " * 25, ["a"]) for i in range(1, 4)]
    storage.create_project("own", {"stage": "script", "topic": "t", "script_version": 1,
                                   "settings": {"genre": "horror", "language_style": "conversational", "duration_min": 2,
                                                "own_script": True, "AUTO_SCRIPT_REVIEW": False},
                                   "script": {"title_hi": "t", "title_en": "t", "slug_en": "t", "style_bible": "s",
                                              "characters": [{"id": "a", "name": "A"}], "scenes": scenes}})
    source = storage.PROJECTS_DIR / "own" / "script" / "source-script.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("my own words", encoding="utf-8")
    monkeypatch.setattr(llm, "adapt_script", lambda *a, **k: pytest.fail("the whole script must not be redone"))
    monkeypatch.setattr(llm, "revise_scenes", lambda *a, **k: [
        {"first": 2, "last": 2, "scenes": [_scene(0, "shorter countdown " + "word " * 20, ["a"])]}])
    sp.write_script("own", "shorten the countdown", [2])
    d = storage.load("own")
    assert d["script"]["scenes"][1]["narration_hi"].startswith("shorter countdown") and d["words_changed"] == [2]
    assert source.read_text(encoding="utf-8") == "my own words"                     # your script file is never touched

    issue = lambda sid: {"scene_id": sid, "severity": "important", "category": "hook", "problem": f"p{sid}", "suggestion": "s"}
    d["review"] = {"version": d["script_version"], "issues": [issue(0), issue(1), issue(3)]}
    tips = {t["key"]: t for t in advisor.review(d)}
    whole = next(t for t in tips.values() if t["title"] == "p0")
    assert whole["action"] is None and "by hand" in whole["detail"]
    assert tips["ai-all"]["action"]["body"]["scenes"] == [1, 3] and "YOUR OWN WORDS" in tips["ai-all"]["action"]["confirm"]
    assert all(t["action"]["body"]["scenes"] for t in tips.values()
               if t["action"] and t["action"]["url"].endswith("/script/revise"))
