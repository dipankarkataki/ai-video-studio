"""T11: BHIM's agents get the part of the channel context that fits their work, bounded, one channel only."""
from app.bhim import agents, orchestrator, store
from app.intelligence import context
from app.studio import lessons, playbook, storage
from test_t10 import two  # noqa: F401 - a pytest fixture
# ruff: noqa: F811


def project(cid, slug="v1"):
    storage.create_project(slug, {"topic": "a well", "settings": {"channel_id": cid, "genre": "horror", "story_mode": "fiction"}})
    return slug


def test_each_agent_gets_only_what_fits_its_work(two, monkeypatch):
    a, b = two
    monkeypatch.setattr(playbook, "for_prompt", lambda cid, *a: "PLAYBOOK: open on a sound")
    monkeypatch.setattr(lessons, "for_prompt", lambda area: f"LESSONS for {area}")
    slug = project(a)
    writer, names = context.for_agent(slug, "content_writer")
    assert "Alpha Tales" in writer and "PLAYBOOK" in writer and "LESSONS for script" in writer and "Beta" not in writer
    media, names = context.for_agent(slug, "media")
    assert "LESSONS for pictures" in media and "PLAYBOOK" not in media and names == ["channel", "content rule", "lessons"]
    assert context.for_agent(slug, "bhim")[1] == ["channel", "content rule"]
    assert context.for_agent(None, "media") == ("", []) and context.for_agent("gone", "media") == ("", [])
    assert "Beta Science" in context.for_agent(project(b, "v2"), "creator")[0]


def test_the_slice_stays_within_its_limit(two, monkeypatch):
    a, _ = two
    monkeypatch.setattr(playbook, "for_prompt", lambda cid, *a: "PLAYBOOK " + "x" * 9000)
    text, names = context.for_agent(project(a), "content_writer")
    assert len(text) <= context.AGENT_BUDGET and "playbook" not in names and "channel" in names


def test_the_task_brief_carries_it(two):
    a, _ = two
    project(a)
    sid = store.new_session("t")["id"]
    store.update(sid, lambda d: d.__setitem__("project", "v1"))
    slice_ = orchestrator._channel_slice(sid, "media")
    assert slice_ and slice_ == context.for_agent("v1", "media")[0]
    task = {"id": "t1", "objective": "draw a well", "instructions": "draw", "expected_output": "a picture", "channel_context": slice_}
    text = agents.brief(task, [], [])
    assert "About the channel and video this is for:" in text and slice_ in text
    assert "About the channel" not in agents.brief({**task, "channel_context": ""}, [], [])
    store.update(sid, lambda d: d.__setitem__("project", None))
    assert orchestrator._channel_slice(sid, "media") == ""
