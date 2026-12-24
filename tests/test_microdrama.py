"""Micro-drama: a vertical, character-spoken episode with a five-rule story gate, show notes, a storyboard approved
before any video is bought, the seven-field shot prompt, name cards and a black-and-white end card."""
import pytest
from PIL import Image

from app.api import autopilot, projects
from app.api.schemas import NewProject
from app.media import dramacards, frame
from app.media import ffmpeg as media
from app.pipeline import clips, jobs, talking
from app.studio import microdrama, storage

RULES = [k for k, _, _ in microdrama.RULES]
NOTES = {"happened": "Mira was fired for a theft she did not commit.", "knows": [{"who": "Mira", "what": "she owns the hotel"}],
         "props": [{"prop": "bracelet", "holder": "Vera"}], "open_questions": ["Who is calling her ma'am?"],
         "next_opens_on": "Mira answering the phone"}


def found(failed=()):
    return {"beats": [{"time": "0:00", "what_happens": "guards grab her", "open_question": "why?", "hope_for": "Mira",
                       "viewer_knows": "the plant", "turn": "safe -> accused", "link": "first"}],
            "rules": [{"rule": r, "passed": r not in failed, "why": "w", "scene_id": 1 if r in failed else 0} for r in RULES],
            "notes": NOTES}


def make(studio, **kw):
    slug = projects.create(NewProject(topic="she owns the hotel", research=False, **kw))["slug"]
    studio.wait(slug)
    return slug


def checked(slug, failed=()):
    d = storage.load(slug)
    storage.update(slug, lambda x: x.__setitem__("review", {"version": d["script_version"], "issues": [],
                                                           "micro": found(failed)}))
    return storage.load(slug)


def test_a_micro_drama_is_vertical_spoken_by_characters_and_told_its_rules(studio):
    d = storage.load(make(studio, format="micro_drama"))
    s = d["settings"]
    assert (s["format"], s["orientation"], s["voices"], s["look"]) == ("micro_drama", "vertical", "characters", "cinematic")
    assert s["duration_min"] == microdrama.EPISODE_MIN and s["burn_subtitles"] is True
    brief = jobs._channel_brief(d, "script")
    assert "MICRO-DRAMA" in brief and "QUESTION FIRST" in brief and "PAY OFF, THEN REOPEN" in brief
    assert "ONE action" in brief and "NO NARRATOR" in brief
    assert microdrama.review_brief(d) and "viewer_knows_more" in microdrama.review_brief(d)


def test_any_other_video_is_untouched(studio):
    d = storage.load(make(studio, duration_min=0.5))
    assert "format" not in d["settings"] and microdrama.writer_note(d) == "" and microdrama.review_brief(d) == ""
    assert microdrama.gate(d) is None and microdrama.video_block(d["slug"], d) is None and microdrama.end_card(d) is None
    assert "MICRO-DRAMA" not in jobs._channel_brief(d, "script") and microdrama.view(d) == {"applies": False}


def test_the_five_rules_gate_an_unattended_release(studio):
    slug = make(studio, format="micro_drama")
    d = storage.load(slug)
    storage.update(slug, lambda x: x.__setitem__("review", {"version": d["script_version"], "issues": []}))
    assert "has not run" in autopilot._script_gate(storage.load(slug))
    d = checked(slug, failed=("every_beat_turns",))
    assert "Every beat turns" in autopilot._script_gate(d)
    assert [f["rule"] for f in microdrama.view(d)["failed"]] == ["every_beat_turns"]
    d = checked(slug)
    assert autopilot._script_gate(d) is None and microdrama.view(d)["beats"][0]["link"] == "first"
    d["review"]["micro"]["rules"].pop()                      # a rule the check did not report is not a pass
    assert "Pay off, then reopen" in microdrama.gate(d)
    d["script_version"] += 1                                 # a changed draft needs a new check
    assert "has not run" in microdrama.gate(d)


def test_the_next_episode_is_a_micro_drama_and_reads_the_show_notes(studio):
    e1 = make(studio, format="micro_drama")
    checked(e1)
    e2 = projects.create(NewProject(topic="the call", research=False, continue_from=e1))["slug"]
    d = storage.load(e2)
    assert d["settings"]["format"] == "micro_drama" and d["settings"]["orientation"] == "vertical"
    notes = d["settings"]["notes"]
    assert "SHOW NOTES" in notes and "Mira knows: she owns the hotel" in notes and "bracelet is with Vera" in notes
    assert "Open this episode on: Mira answering the phone" in notes
    assert d["episode"]["show_notes"] == NOTES and microdrama.show_notes(d) == NOTES


def shots_with_pictures(slug):
    def fn(d):
        sc = d["script"]["scenes"][0]
        d["script"]["characters"] = [{"id": "mira", "name": "Mira", "description_en": "a cleaner, red ribbon"}]
        cid = "mira"
        sc["shots"] = [{"id": f"1.{k}", "scene": 1, "part": k, "duration": 5, "people_in_frame": [cid],
                        "motion_prompt_en": "she turns", "image_prompt_en": "x", "location": "hotel lobby",
                        "ledger": {"props": ["gold bracelet: thin"]}} for k in (1, 2)]
        d["script"]["scenes"] = [sc]
    storage.update(slug, fn)
    d = storage.load(slug)
    for sh in storage.all_shots(d):
        f = storage.image_file(slug, sh)
        f.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (90, 160), (40, 60, 80)).save(f)
    return d


def test_no_video_is_bought_before_the_storyboard_is_approved(studio, monkeypatch):
    slug = make(studio, format="micro_drama")
    d = shots_with_pictures(slug)
    b = projects.storyboard(slug)
    assert len(b["shots"]) == 2 and not b["approved"] and not b["missing"] and b["seconds"] == 10
    assert {(s["kind"], s["name"]) for s in b["sheets_needed"]} == {("prop", "gold bracelet"), ("place", "hotel lobby")}
    assert "Approve the storyboard" in microdrama.video_block(slug, d)
    bought = []
    monkeypatch.setattr(clips, "_animate", lambda *a: bought.append(a))
    with pytest.raises(RuntimeError, match="storyboard"):
        clips._render_clip(slug, "1.1")
    with pytest.raises(RuntimeError, match="storyboard"):
        talking.make_talking_clip(slug, "1.1")
    assert not bought
    with pytest.raises(Exception, match="changed"):
        projects.approve_storyboard(slug, {"mark": "stale"})
    assert projects.approve_storyboard(slug, {"mark": b["mark"]})["approved"]
    assert microdrama.video_block(slug, storage.load(slug)) is None
    Image.new("RGB", (90, 160), (200, 0, 0)).save(storage.image_file(slug, storage.all_shots(d)[0]))   # one frame redrawn
    assert "Approve the storyboard" in microdrama.video_block(slug, storage.load(slug))


def test_the_shot_prompt_has_seven_fields(studio):
    slug = make(studio, format="micro_drama")
    d = shots_with_pictures(slug)
    sc, sh = d["script"]["scenes"][0], storage.all_shots(d)[0]
    cid = d["script"]["characters"][0]["id"]
    p = talking.prompt_for(d, sc, sh, {"speaker": cid, "name": "Mira", "words": "I did not take it.", "beat": 0,
                                       "seconds": 5, "start": 0, "end": 3})
    assert [row.split(":")[0] for row in p.split("\n")] == ["LOOK", "CAST", "WHERE", "ACTION", "DIALOGUE", "CAMERA", "SOUND"]
    assert "and nobody else" in p and "exactly as written" in p and "no cuts" in p and "WHERE: hotel lobby" in p
    assert '"I did not take it."' in p and "no music" in p


def test_names_appear_once_and_the_episode_ends_on_a_black_and_white_card(studio, tmp_path):
    slug = make(studio, format="micro_drama")
    d = shots_with_pictures(slug)
    cards = microdrama.name_cards(d, [[4.0, 5.0]])
    assert len(cards) == 1 and cards[0]["at"] == 0.3            # first appearance only
    assert microdrama.end_card(d)["episode"] == "Episode 1"
    with frame.use(frame.VERTICAL):
        src = tmp_path / "src.mp4"
        pic = tmp_path / "p.png"
        Image.new("RGB", frame.size(), (200, 30, 30)).save(pic)
        media.still_to_clip(pic, 3.0, src, motion="static")
        named = tmp_path / "named.mp4"
        dramacards.add_names(src, [{"name": "Mira", "at": 0.3}], tmp_path, named)
        assert abs(media.duration(named) - 3.0) < 0.2
        end = dramacards.end_clip(named, "She Owns the Hotel", "Episode 1", 2.0, tmp_path, tmp_path / "end.mp4")
        assert abs(media.duration(end) - 2.0) < 0.2 and media.is_portrait(end)
        r, g, b = Image.open(tmp_path / "end-card.png").convert("RGB").getpixel((5, 5))
        assert r == g == b                                       # the freeze is black and white
