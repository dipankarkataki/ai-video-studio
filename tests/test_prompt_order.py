"""The writer's and reviewer's prompts start with what stays the same, so the AI can bill that start at the cached price."""
from app.ai import llm, strategist
from app.bhim import orchestrator, store
from app.core import tasks
from app.intelligence import context


def sent(monkeypatch) -> list:
    got = []
    monkeypatch.setattr(llm, "_json", lambda system, user, schema, **k: got.append(system + "\\x00" + user) or {})
    return got


def same_start(a: str, b: str) -> str:
    n = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a[:n]


def test_the_script_writer_starts_the_same_for_every_video(monkeypatch):
    got = sent(monkeypatch)
    for topic, notes in (("owls at night", "keep it short"), ("a lamp at the gate", "")):
        REAL_WRITE(topic, 3, "conversational", "Hindi families", None, notes=notes, genre="horror",
                   channel_brief="CHANNEL BRIEF")
    start = same_start(*got)
    assert "CHANNEL BRIEF" in start and "Language style:" in start and "Hindi families" in start
    assert start.rstrip().endswith("Topic / story idea:") and "keep it short" in got[0][len(start):]


def test_the_checker_starts_the_same_for_every_draft(monkeypatch):
    got = sent(monkeypatch)
    for title, minutes, done in (("one", 3, []), ("two", 8, ["make it darker"])):
        script = {"title_hi": title, "scenes": [{"id": 1, "narration_hi": title, "visual_en": ""}]}
        REAL_REVIEW(script, "horror", {"duration_min": minutes, "language_style": "conversational"}, None,
                    channel_brief="CHANNEL BRIEF", already_done=done)
    assert "CHANNEL BRIEF" in same_start(*got)


def test_the_videos_own_plan_comes_last_in_the_brief(monkeypatch):
    monkeypatch.setattr(context.channels, "brief", lambda c: "THE CHANNEL")
    monkeypatch.setattr(context.lessons, "for_prompt", lambda p: "THE LESSONS")
    monkeypatch.setattr(strategist, "for_prompt", lambda b: "THE PLAN")
    text, names = context.build({"settings": {}, "brief": {}}, "script")
    assert names[-1] == "plan" and text.index("THE CHANNEL") < text.index("THE LESSONS") < text.index("THE PLAN")


def test_bhim_starts_the_same_when_other_agents_start_or_stop(studio, monkeypatch):
    got = sent(monkeypatch)
    running = []
    monkeypatch.setattr(tasks, "listing", lambda *a: running)
    for text in ("make a video about owls", "what is running?"):
        sid = store.new_session()["id"]
        store.update(sid, lambda d, t=text: d["messages"].append({"role": "user", "text": t, "at": 0}))
        orchestrator._plan(sid)
        running.append({"kind": "research", "state": next(iter(tasks.ACTIVE)), "title": "owls"})
    start = same_start(*got)
    assert "Registered tools:" in start and "Promoted agents" in start
    assert "Studio agents running now" in got[1][len(start) - 40:] and "what is running?" not in start


REAL_WRITE, REAL_REVIEW = llm.generate_script, llm.review_script      # taken before any fixture replaces them


def test_the_writer_is_told_what_the_creator_kept_asking_to_change():
    text = llm.script_system()
    for rule in ("Keep the speed after the cold open", "One hard term at a time", "Never recite a list",
                 "do not drop into a slow routine scene"):
        assert rule in text
