"""EN: videos in English (docs/ENGLISH_LANGUAGE_PLAN_2026-12-24.md). Fakes only: no network, no cost.

The request-level guarantees (a Hindi video sends byte for byte what it sent before; an English one sends no Hindi
instruction) are in tests/test_english_requests.py. Here: the language setting itself and where it travels, the
English instructions, the checks, the files a finished video gets, and one English video made from start to finish.
"""
import asyncio
import json
import re

import pytest
from fastapi import HTTPException

from app.ai import gemini, llm, prompts_en, voices
from app.api import projects
from app.api.schemas import NewProject
from app.core import language
from app.pipeline import jobs
from app.studio import calibration, channels, growth, guidelines, hub, lessons, quality, storage, trends
from conftest import TTS_CALLS, project_dir

DEVANAGARI = re.compile(r"[\u0900-\u097F]")


# ------------------------------------------------------------------ the setting


def test_hindi_is_the_language_when_nothing_says_otherwise():
    assert language.current() == "hi" and not language.is_english()
    with language.using("en"):
        assert language.is_english()
        with language.using(None):                       # nothing given: the language stays
            assert language.is_english()
    assert language.current() == "hi"


def test_a_videos_language_wins_over_its_channels():
    with language.for_channel("en"):
        assert language.current() == "en"
        with language.for_channel("hi"):                # another channel replaces a channel's language
            assert language.current() == "hi"
        with language.using("hi"):                      # a video's language
            with language.for_channel("en"):            # ...is kept inside a channel's scope
                assert language.current() == "hi"


def test_old_projects_and_channels_read_as_hindi():
    assert language.of_settings({}) == "hi"
    assert language.of_settings({"language_style": "hinglish"}) == "hi"
    assert language.of_settings({"language_style": "global_english"}) == "en"
    assert language.of_settings({"language": "en", "language_style": "conversational"}) == "en"     # explicit wins
    assert language.of_channel({"language_style": "free text nobody knows"}) == "hi"
    assert language.of_channel({"language": "en", "language_style": "free text"}) == "en"
    assert language.of_project("no-such-project") == "hi"


def test_a_hindi_schema_is_the_same_object_and_an_english_one_names_no_hindi():
    from app.ai import strategist
    from app.pipeline import shorts
    from app.studio import ideas, references
    schemas = [llm.SCRIPT_SCHEMA, llm.YOUTUBE_SCHEMA, llm.TITLES_SCHEMA, llm.IDEAS_SCHEMA, llm.SHOTS_SCHEMA,
               llm.REVIEW_SCHEMA, strategist.SCHEMA, shorts.PICK_SCHEMA, references.SCHEMA]
    schemas += [v for k, v in vars(ideas).items() if k.endswith("SCHEMA") and isinstance(v, dict)]
    for s in schemas:
        assert language.localize(s) is s
    with language.using("en"):
        for s in schemas:
            text = json.dumps(language.localize(s), ensure_ascii=False)
            assert not re.search(r"Hindi|Devanagari|Hinglish", text), re.findall(r".{0,50}(?:Hindi|Devanagari|Hinglish).{0,30}", text)
        assert language.localize(llm.SCRIPT_SCHEMA)["properties"]["title_hi"]["description"].startswith("Catchy, accurate video title in natural English")


# ------------------------------------------------------------------ the English instructions


def test_every_english_instruction_is_built_and_keeps_the_blanks_of_its_hindi_twin():
    for gid in prompts_en.ENTRIES:
        en = guidelines.CATALOG[gid + guidelines.EN]
        text = en.default()
        assert len(text) >= 80 and en.required == guidelines.CATALOG[gid].required and en.locked == guidelines.CATALOG[gid].locked
        for blank in en.required:
            assert blank in text
        leftover = text
        for ok in ("(Sanskrit, Hindi, Japanese…)", "never in Devanagari", "stop / cancel / रोको / band karo"):
            leftover = leftover.replace(ok, "")
        assert not re.search(r"Hindi|Devanagari|Hinglish|[\u0900-\u097F]", leftover), gid


def test_the_instruction_follows_the_videos_language_and_amendments_stay_apart(tmp_path, monkeypatch):
    monkeypatch.setattr(guidelines, "DIR", tmp_path / "_guidelines")
    hindi = guidelines.get("script.writer")
    with language.using("en"):
        assert guidelines.get("script.writer").startswith("You are an expert English YouTube scriptwriter")
    guidelines.set_text("youtube.titles", "Write Hindi titles my way, at most {max_chars} characters, please.")
    with language.using("en"):
        assert "Hindi" not in guidelines.get("youtube.titles")             # your Hindi wording stays with Hindi videos
        guidelines.set_text("youtube.titles.en", "Write English titles my way, at most {max_chars} characters, please.")
        assert guidelines.get("youtube.titles").startswith("Write English titles my way")
    assert guidelines.get("youtube.titles").startswith("Write Hindi titles my way")
    assert guidelines.get("script.writer") == hindi


def test_a_hindi_instruction_drifting_from_its_english_twin_is_caught(monkeypatch):
    monkeypatch.setattr(llm, "SHOTS_SYSTEM", llm.SHOTS_SYSTEM.replace("Each scene's Hindi narration", "Each scene's voice"))
    with pytest.raises(ValueError, match="update app/ai/prompts_en.py"):
        guidelines.CATALOG["shots.planner.en"].default()


# ------------------------------------------------------------------ checks, lessons, calibration


ENGLISH_SCRIPT = {"scenes": [
    {"id": 1, "narration_hi": "Hey guys, today we're going to talk about a well. It was built in 1856."},
    {"id": 2, "narration_hi": "Meera saw the well again. She heard मीरा in the dark. And then it knocked twice."},
]}


def test_the_free_script_check_reads_an_english_script_as_english():
    kinds = {(x["kind"], x["scene"]): x["detail"] for x in quality.script_lint(ENGLISH_SCRIPT, "en")}
    assert ("weak_opening", 1) in kinds
    assert "spoken English words" in kinds[("digits_in_speech", 1)]
    assert ("wrong_script", 2) in kinds
    assert not any(k == "latin_in_speech" for k, _ in kinds)                # English words are what an English voice reads
    hindi = {x["kind"] for x in quality.script_lint(ENGLISH_SCRIPT, "hi")}
    assert "latin_in_speech" in hindi and "wrong_script" not in hindi         # the Hindi check is as it was


def test_script_lessons_are_learned_per_language(studio):
    for i in range(3):     # the same mistake three times becomes a rule
        storage.create_project(f"en{i}", {"topic": "t", "settings": {"language": "en"},
                                          "script": {"scenes": [{"id": 1, "narration_hi": "It was built in 1856."}]}})
        lessons.from_script(storage.load(f"en{i}"))
    with language.using("en"):
        rule = lessons.for_prompt("script")
    assert "spoken English words" in rule
    assert lessons.for_prompt("script") == ""                                 # nothing reaches a Hindi script


def test_length_calibration_is_kept_per_language(studio):
    for _ in range(3):
        calibration.record_length("horror", 1000, 1500)                     # Hindi drafts came back long
    with language.using("en"):
        assert calibration.length_ratio("horror") == 1.0                    # no English drafts yet: no correction
        for _ in range(3):
            calibration.record_length("horror", 1000, 1000)
        assert calibration.length_ratio("horror") == 1.0
    assert calibration.length_ratio("horror") == 1.5


# ------------------------------------------------------------------ where the language travels


def test_a_queued_step_works_in_its_videos_language(studio):
    storage.create_project("eng", {"topic": "t", "settings": {"language": "en"}, "approvals": {}, "job": {"state": "idle"}})
    seen = []
    jobs.submit("eng", "probe", lambda: seen.append((language.current(), guidelines.get("script.writer")[:40])))
    studio.wait("eng")
    assert seen == [("en", prompts_en.SCRIPT_SYSTEM[:40])]


def test_a_request_about_a_video_works_in_its_language(studio):
    from app.main import BudgetGuard
    storage.create_project("eng", {"topic": "t", "settings": {"language_style": "global_english"}})
    seen = []

    async def inner(scope, receive, send):
        seen.append(language.current())

    for path in ("/api/projects/eng/assistant", "/api/projects"):
        asyncio.run(BudgetGuard(inner)({"type": "http", "path": path}, None, None))
    assert seen == ["en", "hi"]


def test_channel_work_uses_the_channels_language(studio, monkeypatch):
    monkeypatch.setattr(channels, "DIR", studio_dir := (project_dir("x").parent / "_channels"))
    studio_dir.mkdir(parents=True, exist_ok=True)
    ch = channels.save({"name": "Third Eye Lore", "language_style": "global_english"})
    assert ch["language"] == "en"
    with growth.scope(ch["id"]):
        assert language.current() == "en"
        assert guidelines.get("ideas.story_scout").startswith("You are the story scout of an English YouTube channel")
    old = channels.save({"name": "Gyan", "language_style": "conversational"})
    saved_again = channels.save({"name": "Third Eye Lore", "tone": "calm"}, ch["id"])     # a caller that doesn't send it
    assert saved_again["language"] == "en" and old["language"] == "hi"


def test_one_demand_map_per_language(studio, monkeypatch):
    monkeypatch.setattr(channels, "DIR", project_dir("x").parent / "_channels2")
    (project_dir("x").parent / "_channels2").mkdir(parents=True, exist_ok=True)
    en = channels.save({"name": "E", "language_style": "global_english"})
    joined = []
    monkeypatch.setattr(hub.tasks, "submit", lambda *a, **k: joined.append(k["joins"]) or {})
    hub.start("demand", en["id"])
    hub.start("demand", None)
    assert joined == [["demand:en"], ["demand:hi"]]
    with language.using("en"):
        assert trends._region()[:2] == ("US", "en") and trends._file() == "demand-en.json"
    assert trends._region()[:2] == ("IN", "hi") and trends._file() == "demand.json"


# ------------------------------------------------------------------ making a video in English


def _new(**kw):
    kw.setdefault("topic", "Why owls stay awake at night")
    kw.setdefault("duration_min", 0.5)
    kw.setdefault("research", False)
    return projects.create(NewProject(**kw))["slug"]


def test_a_new_video_takes_its_language_from_the_style_or_the_channel(studio, monkeypatch):
    assert storage.load(_new())["settings"]["language"] == "hi"
    assert storage.load(_new(language_style="global_english"))["settings"]["language"] == "en"
    s = storage.load(_new(language="en"))["settings"]
    assert s["language"] == "en" and s["language_style"] == "global_english"     # a Hindi style is not kept on it
    hindi_voice = next((v["id"] for v in voices.data()["voices"] if v.get("hindi")), None)
    if hindi_voice:      # the tests' own voice list has only the classic voices
        assert storage.load(_new(language="en", voice=hindi_voice))["settings"]["voice"] != hindi_voice


def test_your_own_script_must_be_in_the_videos_language(studio):
    with pytest.raises(HTTPException, match="set to English"):
        _new(language="en", script_text="मीरा कुएँ के पास गई। कुएँ से आवाज़ आई। वह रुक गई और सुनती रही।")
    with pytest.raises(HTTPException, match="This script is in English"):
        _new(script_text="Meera walked to the well. A voice came from inside it, and she stopped to listen.")
    assert _new(language="en", script_text="Meera walked to the well. A voice came from inside it, and she stopped.")


def _english_script(**k):
    assert language.is_english() and guidelines.get("script.writer").startswith("You are an expert English")
    return {"title_hi": "Why Owls Stay Awake", "title_en": "Why Owls Stay Awake", "slug_en": "owls",
            "style_bible": "Painterly, dark", "characters": [],
            "scenes": [{"narration_hi": f"Scene {w} begins in the dark forest. The owl opens its eyes.",
                        "visual_en": f"visual {w}", "characters": [], "est_seconds": 5, "fact_ids": []}
                       for w in ("one", "two", "three")]}


def _english_youtube(*a, **k):
    return {"title_options": ["Why Owls Stay Awake"], "title": "Why Owls Stay Awake", "description": "desc",
            "chapters": [], "tags": ["owls"], "hashtags": ["#owls"], "category": "Education", "pinned_comment": "hi",
            "thumbnail_prompt_en": "an owl at night", "thumbnail_text_hi": "AWAKE ALL NIGHT"}


def test_an_english_video_from_start_to_finish(studio, monkeypatch):
    """The rehearsal of the plan (section 5): no Devanagari reaches the voice, the screen or the upload."""
    from app.media import disclaimer, titlecard
    monkeypatch.setattr(llm, "generate_script", _english_script)
    monkeypatch.setattr(llm, "youtube_metadata", _english_youtube)
    monkeypatch.setattr(gemini, "read_text_in_image", lambda p: "AWAKE ALL NIGHT")
    shown = []
    real_render, real_apply = disclaimer.render, titlecard.apply
    monkeypatch.setattr(disclaimer, "render", lambda big, small, *a, **k: shown.append(("disclaimer", big, small))
                        or real_render(big, small, *a, **k))
    monkeypatch.setattr(titlecard, "apply", lambda video, title, sub, *a, **k: shown.append(("title", title, sub))
                        or real_apply(video, title, sub, *a, **k))
    slug = _new(language="en", disclaimer=True)
    d = studio.to_review(slug)
    d = studio.finish(slug)
    assert d["stage"] == "done" and d["settings"]["language"] == "en"

    spoken = [text for _voice, text in TTS_CALLS]
    assert spoken and not any(DEVANAGARI.search(t) for t in spoken)          # nothing Hindi is voiced (no spoken disclaimer)
    pub = sorted(p.name for p in (project_dir(slug) / "publish").iterdir())
    srt = [n for n in pub if n.endswith(".srt")]
    assert srt and all(n.endswith(".en.srt") for n in srt)
    assert not DEVANAGARI.search((project_dir(slug) / "publish" / srt[0]).read_text(encoding="utf-8"))
    assert ("disclaimer", "A work of fiction", "") in shown or any(s[0] == "disclaimer" and not DEVANAGARI.search(s[1] + s[2]) for s in shown)
    assert ("title", "Why Owls Stay Awake", "") in shown                      # no English line under an English title
    yt = d["final"]["youtube"]
    assert not DEVANAGARI.search(json.dumps(yt, ensure_ascii=False))
    assert "स्रोत" not in yt.get("full_description", "")
