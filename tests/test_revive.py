"""Interrupted work carries on by itself; anything the creator stopped, or that keeps dying, waits."""
import time

import httpx2 as httpx

from app.ai import gemini
from app.bhim import orchestrator, store
from app import pipeline
from app.studio import revive, storage


def _video(slug, **job):
    storage.create_project(slug, {"topic": "t", "stage": "voice", "approvals": {}, "settings": {},
                                  "job": {"state": "error", "name": "voice", "updated_at": time.time(), **job}})


def test_only_interrupted_steps_resume_and_not_forever(studio, monkeypatch):
    ran = []
    monkeypatch.setattr(pipeline, "resume", ran.append)
    _video("cut", interrupted=True)
    _video("plain-failure", interrupted=False)
    _video("stopped", interrupted=True)
    storage.update("stopped", lambda x: x["job"].update(state="stopped"))
    _video("old", interrupted=True, updated_at=time.time() - 2 * revive.MAX_AGE)
    for _ in range(4):
        revive.videos()
    assert ran == ["cut"] * revive.MAX_TRIES


def test_a_revision_is_never_redone_without_its_feedback():
    assert not revive._safe_to_redo({"stage": "script", "script": {"scenes": []}, "job": {"name": "script"}})
    assert revive._safe_to_redo({"stage": "script", "job": {"name": "script"}})


def test_the_words_that_resume():
    for text in ("continue", "Resume", "wake up", "wakeup", "please continue the task", "जारी रखो"):
        assert revive.RESUME_WORDS.match(text), text
    for text in ("continue with a darker ending", "wake up the sleeping king in scene 3", "stop"):
        assert not revive.RESUME_WORDS.match(text), text


def test_a_chat_cut_off_by_a_restart_carries_on_once_marked(studio, monkeypatch):
    sent = []
    monkeypatch.setattr(orchestrator.TURNS, "submit", lambda sid, fn, *a: sent.append(sid))
    sid = store.new_session()["id"]
    store.update(sid, lambda d: d.__setitem__("turn", {"state": "running"}))
    orchestrator.recover_on_startup()
    assert revive.chats() == [sid] and sent == [sid]
    d = store.load(sid)
    assert d["resumable"] and d["messages"][-1]["text"] == revive.CONTINUE_MESSAGE


def test_wake_up_while_working_answers_with_the_status(studio, monkeypatch):
    monkeypatch.setattr(orchestrator.TURNS, "submit", lambda *a: None)
    sid = store.new_session()["id"]
    store.update(sid, lambda d: d.__setitem__("turn", {"state": "running", "turn": "p1"}))
    orchestrator.post_message(sid, "wake up", [])
    d = store.load(sid)
    assert "still working" in d["messages"][-1]["text"] and not d["notes"]


def test_dead_connections_are_probed():
    assert gemini._keepalive()[0][2] == 1 and len(gemini._keepalive()) > 1
    assert gemini._transient(httpx.ReadError("gone"))


def test_the_chat_stays_free_while_agents_work(studio, monkeypatch):
    from app.ai import llm
    from app.bhim import frontdesk
    started = []
    monkeypatch.setattr(orchestrator.TURNS, "submit", lambda sid, fn, *a: started.append(sid))
    monkeypatch.setattr(frontdesk.POOL, "submit", lambda fn, *a: fn(*a))
    kind = {}
    monkeypatch.setattr(llm, "_json", lambda *a, **k: {"kind": kind["is"], "reply": "ok"})
    sid = store.new_session()["id"]
    store.update(sid, lambda d: d.__setitem__("turn", {"state": "running", "turn": "p1"}))

    kind["is"] = "answer"
    orchestrator.post_message(sid, "how far are you?", [])
    d = store.load(sid)
    assert d["messages"][-1]["text"] == "ok" and not d["notes"] and not started and not d["replying"]

    kind["is"] = "instruction"
    orchestrator.post_message(sid, "make the ending shorter", [])
    d = store.load(sid)
    assert d["notes"][-1]["text"] == "make the ending shorter" and not started

    kind["is"] = "new_task"
    orchestrator.post_message(sid, "write captions for my last video", [])
    other = store.load(sid)["messages"][-1]["links"][0].split("/")[1]
    assert started == [other] and store.load(other)["messages"][0]["text"] == "write captions for my last video"

    orchestrator.post_message(sid, "stop", [])
    assert store.load(sid)["cancel"] and len(store.load(sid)["notes"]) == 1


def test_research_stops_when_there_is_enough(studio, monkeypatch):
    from app.ai import llm
    from app.bhim import research_limit, tools

    def brief(n):
        return {"summary_md": "", "facts": [{"source_ids": [f"S{i}"], "status": "single_source"} for i in range(n)],
                "sources": [{"id": f"S{i}", "url": f"https://x.org/{i}"} for i in range(40)],   # 40 listed
                "conflicts": [], "unverified": [], "caveats": [], "sufficient": True}
    calls = []
    monkeypatch.setattr(llm, "research", lambda *a, **k: calls.append(1) or brief(9 if len(calls) == 1 else 20))
    sid = store.new_session()["id"]
    store.update(sid, lambda d: d["tasks"].append({"id": "t1", "turn": "p1"}))
    ctx = tools.Ctx(sid, "t1", "content_writer")
    tools.web_research(ctx, "astrology")
    assert research_limit.stop(sid, "t1") is None          # only the 9 sources behind a fact count
    tools.web_research(ctx, "astrology again")
    again = tools.web_research(ctx, "one more")
    assert again["enough_evidence"] and len(again["files"]) == 2 and len(calls) == 2
    store.update(sid, lambda d: d["tasks"].append({"id": "t2", "turn": "p2"}))
    assert research_limit.stop(sid, "t2") is None          # a new request gets a new allowance


def test_an_english_script_is_not_narrated():
    from app.ai import english
    assert english.is_english_script("Indian astrology was not created by a single person; it is a tradition of the "
                                     "sages and the history of that tradition is long.")
    assert not english.is_english_script("ज्योतिष को वेदों की आँख कहा गया है। आज हम NASA और AI की बात भी करेंगे।")
    assert not english.is_english_script("Kya aap jaante hain ki jyotish ko vedon ki aankh kyun kaha gaya hai? "
                                         "Yeh kahani the science of time se shuru hoti hai.")
