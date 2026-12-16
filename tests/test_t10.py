"""T10: one context builder - the same text as before when there is nothing new, within a budget, one channel only."""
import pytest

from app.ai import strategist
from app.intelligence import context
from app.pipeline import jobs
from app.studio import channels, growth, lessons, playbook, policy, storage, youtube


@pytest.fixture
def two(studio, monkeypatch, tmp_path):
    monkeypatch.setattr(channels, "DIR", tmp_path / "_channels")
    a = channels.save({"name": "Alpha Tales", "genre": "horror", "about": "village mysteries"})["id"]
    b = channels.save({"name": "Beta Science", "genre": "educational", "about": "space facts"})["id"]
    return a, b


def video(cid, **kw):
    return {"slug": "v", "settings": {"channel_id": cid, "genre": "horror", "story_mode": "fiction"}, **kw}


def as_before(d, purpose=""):
    """The text the pipeline assembled before the context builder."""
    cid = (d.get("settings") or {}).get("channel_id")
    parts = [channels.brief(channels.get(cid)), playbook.for_prompt(cid), strategist.for_prompt(d.get("brief")),
             context.attention_line(d), policy.script_rule(d) if d.get("settings") else ""]
    brief = "\n\n".join(p for p in parts if p)
    return "\n\n".join(x for x in (brief, lessons.for_prompt(purpose) if purpose else "") if x)


def test_with_nothing_new_the_text_is_exactly_what_it_was(two, monkeypatch):
    a, _ = two
    monkeypatch.setattr(lessons, "for_prompt", lambda area: f"AVOID THESE: {area}")
    for purpose in ("", "script", "pictures"):
        assert jobs._channel_brief(video(a), purpose) == as_before(video(a), purpose)
    text, names = context.build(video(a), "script")
    assert names[0] == "channel" and names[-1] == "lessons" and "Alpha Tales" in text


def publish(slug, cid, youtube_id):
    storage.create_project(slug, {"topic": slug, "youtube_id": youtube_id, "settings": {"channel_id": cid}})


def test_recent_results_are_only_this_channels(two, monkeypatch):
    a, b = two
    publish("a1", a, "vidA")
    publish("b1", b, "vidB")
    monkeypatch.setattr(youtube, "data", lambda: {"videos": [
        {"id": "vidA", "title": "Alpha's owl story", "published": "2026-12-01", "a": {"avg_pct": 44, "views": 900}},
        {"id": "vidB", "title": "Beta's black holes", "published": "2026-12-02", "a": {"avg_pct": 61, "views": 50}},
        {"id": "other", "title": "Not made here", "published": "2026-12-03", "a": {"avg_pct": 12, "views": 5}}]})
    text, names = context.build(video(a))
    assert "performance" in names and "Alpha's owl story: 44% watched" in text
    assert "Beta" not in text and "Not made here" not in text
    assert "Alpha" not in context.build(video(b))[0]
    assert "performance" not in context.build(video(None))[1]                # no channel: nothing to be sure of


def test_over_budget_whole_sources_are_dropped_and_the_rule_never(two, monkeypatch):
    a, _ = two
    monkeypatch.setattr(playbook, "for_prompt", lambda cid, *a: "PLAYBOOK " + "x" * 3000)
    monkeypatch.setattr(lessons, "for_prompt", lambda area: "LESSONS " + "y" * 3000)
    full, names = context.build(video(a), "script", budget=100_000)
    assert {"playbook", "lessons"} <= set(names)
    text, kept = context.build(video(a), "script", budget=len(full) - 1000)          # more than the short lines can give
    assert "lessons" not in kept and "playbook" in kept and "LESSONS" not in text
    tight, kept = context.build(video(a), "script", budget=100)
    assert kept == [n for n in names if n in ("channel", "plan", "content rule")] and policy.script_rule(video(a)) in tight


def test_the_sources_go_on_the_calls_record(two):
    from app.core import trace
    a, _ = two
    trace.sources([])
    jobs._channel_brief(video(a))
    assert trace.describe("x", None)["sources"][0] == "channel"
    with growth.scope(a):
        pass

