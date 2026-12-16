"""Long videos: split into parts, made one after another (started by the creator), merged into one video."""
import pytest
from fastapi import HTTPException

from app.ai import llm
from app.api import approvals, projects
from app.api.schemas import NewProject
from app.studio import series, storage, prefs

from conftest import project_dir

PARA = "बहुत समय पहले एक राजा था जो बहुत घमंडी था और उसकी प्रजा उससे डरती थी। " * 12
SCRIPT = "\n\n".join(f"अनुच्छेद {i}। " + PARA for i in range(1, 31))  # ≈ 47 minutes → 4 parts of ≤ 15 min
SCRIPT25 = "\n\n".join(f"अनुच्छेद {i}। " + PARA for i in range(1, 17))  # ≈ 25 minutes → 2 parts


def adapt(source, language_style, genre="", notes="", channel_brief="", feedback="", on_progress=None):
    k = 2 if "PART 2" in notes else 1
    paras = [p for p in source.split("\n\n") if p.strip()][:3]
    char = {"id": "raja" if k == 1 else "king_x", "name": "राजा वीरसेन", "description_en": f"king v{k}",
            "gender": "male", "age": "adult", "personality": "proud"}
    return {"title_hi": f"राजा की कहानी भाग {k}", "title_en": "The King", "slug_en": f"the-king-{k}",
            "style_bible": f"style from part {k}", "characters": [char],
            "scenes": [{"beats": [{"kind": "line", "speaker": "narrator", "text_hi": p[:60], "emotion": ""},
                                  {"kind": "line", "speaker": char["id"], "text_hi": "मैं राजा हूँ!", "emotion": ""}],
                        "visual_en": "palace", "space": "hall", "characters": [char["id"]], "est_seconds": 3,
                        "fact_ids": []} for p in paras],
            "source_check": {"words_kept": 1.0, "parts": []}}


def refused(fn):
    with pytest.raises(HTTPException) as e:
        fn()
    return e.value.detail


def test_long_video_in_parts(studio, monkeypatch):
    monkeypatch.setattr(llm, "adapt_script", adapt)
    r = projects.create(NewProject(topic="राजा की कहानी", script_text=SCRIPT25, genre="devotional", parts_mode="one"))
    main = r["slug"]
    m = storage.load(main)
    assert r["series"] and m["series"]["n"] == 2
    assert " ".join(" ".join(m["series"]["texts"]).split()) == " ".join(SCRIPT25.split())  # words unchanged

    p1 = m["series"]["parts"][0]["slug"]
    d1 = studio.wait(p1)
    assert d1["settings"]["intro_mode"] == "none" and d1["settings"]["title_card"]
    assert "Approve part 1" in refused(lambda: projects.start_part(main, 2))
    assert "Not all parts" in refused(lambda: projects.merge_parts(main))

    approvals.approve_script(p1)
    studio.wait(p1)
    assert storage.load(main)["series"]["parts"][1]["slug"] is None  # nothing starts by itself
    p2 = projects.start_part(main, 2)["slug"]
    assert (p1, p2) == (f"{main}-part-1", f"{main}-part-2")   # parts are named after their main project
    d2 = studio.wait(p2)
    assert not d2["settings"]["title_card"] and "Continue directly" in d2["settings"]["notes"]
    assert d2["script"]["style_bible"] == "style from part 1"
    assert [c["id"] for c in d2["script"]["characters"]] == ["raja"]  # same character, same id

    for p in (p1, p2):
        studio.to_review(p) if p == p2 else None
    # part 1 is already past its script; walk both to the end
    for p in (p1, p2):
        d = storage.load(p)
        if d["stage"] != "review":
            studio_walk(studio, p)
        studio.finish(p)
    assert storage.load(main)["stage"] == "parts"  # merge waits for the creator
    projects.merge_parts(main)
    m = studio.wait(main)
    assert m["stage"] == "done" and m["final"]["duration"] > 10
    assert (project_dir(p1) / "images").exists() and (project_dir(p2) / "images").exists()   # parts kept
    assert (project_dir(main) / "script/part-2/script-approved.md").exists()
    assert m["final"].get("youtube") and m["script"]["title_hi"] == "राजा की कहानी"

    # re-open part 2 after the merge: the long video waits for a new merge
    projects.reopen(p2)
    m = storage.load(main)
    assert storage.load(p2)["stage"] == "review" and m["stage"] == "parts"
    assert [p["status"] for p in m["series"]["parts"]] == ["done", "making"]
    assert "Not all parts" in refused(lambda: projects.merge_parts(main))
    assert "part by part" in refused(lambda: projects.reopen(main))
    studio.finish(p2)
    assert "finished video" in refused(lambda: projects.merge_parts(main))      # a complete video exists
    assert projects.merge_parts(main, replace=True)["ok"]
    m = studio.wait(main)
    assert m["stage"] == "done"


def studio_walk(studio, slug):
    from app.api import approvals as a
    d = storage.load(slug)
    steps = {"voice": a.approve_voice, "test_image": a.approve_test_image, "images": a.approve_images}
    while d["stage"] in steps:
        steps[d["stage"]](slug)
        d = studio.wait(slug)
    if d["stage"] != "review":
        a.use_stills(slug)
        studio.wait(slug)


def test_split_text_keeps_every_word():
    parts = series.split_text(SCRIPT, 3)
    assert len(parts) == 3 and " ".join(" ".join(parts).split()) == " ".join(SCRIPT.split())
    assert series.parts_needed(29) == 2 and series.parts_needed(90) == 6


def test_long_story_as_separate_episodes(studio, monkeypatch):
    """Over 15 min → parts of ≤ 15 min, each its own video: channel intro/ending, title card, recap, teaser, kit."""
    monkeypatch.setattr(llm, "adapt_script", adapt)
    usual = prefs.value
    monkeypatch.setattr(prefs, "value", lambda key: True if key == "PLAY_INTRO" else usual(key))     # intro switched on
    r = projects.create(NewProject(topic="राजा की कहानी", script_text=SCRIPT, genre="devotional"))
    main = r["slug"]
    m = storage.load(main)
    assert m["series"]["publish_as"] == "episodes" and m["series"]["n"] >= 4          # ~47 min → ≤ 15 min each
    p1 = m["series"]["parts"][0]["slug"]
    d1 = studio.wait(p1)
    assert d1["settings"]["intro_mode"] != "none" and d1["settings"]["title_card"]
    assert "its OWN video" in d1["settings"]["notes"] and "cliffhanger" in d1["settings"]["notes"]
    assert "Not all parts" in refused(lambda: projects.merge_parts(main))        # episodes can be joined too, later
    approvals.approve_script(p1)
    studio.wait(p1)
    if storage.load(p1)["stage"] != "review":
        studio_walk(studio, p1)
    d1 = studio.finish(p1)
    assert d1["stage"] == "done" and d1["final"]["youtube"]["title"]                   # its own upload kit
    assert storage.load(main)["series"]["parts"][0]["status"] == "done"
    p2 = projects.start_part(main, 2)["slug"]
    d2 = studio.wait(p2)
    assert "पिछले भाग में" in d2["settings"]["notes"] and d2["settings"]["title_card"]
    with pytest.raises(HTTPException):                                                  # parts approved → mode locked
        projects.publish_as(main, projects.PublishAs(mode="one"))
