"""Tracking: why a call failed (rules), the same problem counted once, secrets never stored, runs recorded, chats copied,
and chat memory that stays small without forgetting."""
import json

import pytest

from app.bhim import memory, store
from app.studio import tracking


@pytest.fixture
def events(monkeypatch, tmp_path):
    got = []
    monkeypatch.setattr(tracking, "_sink", got.append)
    monkeypatch.setattr(tracking, "SPOOL", tmp_path / "spool.jsonl")
    tracking._recent.clear()
    tracking._synced.clear()
    return got


def test_every_kind_of_failure_gets_a_reason_and_a_fix():
    cases = {
        "429 RESOURCE_EXHAUSTED quota": "quota",
        "Gemini declined this request (BLOCK_REASON_SAFETY). Rephrase": "safety_block",
        "No image returned: IMAGE_SAFETY": "safety_block",
        "Gemini's answer was cut off (too long)": "cut_off",
        "Expecting value: line 1 column 1 (char 0)": "bad_json",
        "Gemini returned no answer (STOP)": "empty_answer",
        "API key not valid. Please pass a valid API key. API_KEY_INVALID": "auth",
        "models/x is not found for API version": "model_missing",
        "503 Service Unavailable: the model is overloaded": "network",
        "ffmpeg failed: Conversion failed! Invalid argument": "ffmpeg",
        "OSError: [Errno 28] No space left on device": "disk",
        "FileNotFoundError: [Errno 2] No such file or directory: 'voice/3.wav'": "missing_file",
        "something nobody has seen": "other",
    }
    for text, want in cases.items():
        cat, why, fix = tracking.classify(text)
        assert cat == want, (text, cat)
        assert why and fix
    assert tracking.classify("boom", finish_reason="MAX_TOKENS")[0] == "cut_off"        # the finish reason counts too


def test_keys_and_passwords_never_reach_the_stored_prompt_or_error(events):
    secret = "AIza" + "a" * 35
    tracking.failure("prompt", f"request failed key={secret}", prompt=f"write a story\napi_key: hunter2hunter2\nBearer {'x' * 30}")
    ev = events[0]
    blob = json.dumps(ev)
    assert secret not in blob and "hunter2hunter2" not in blob and "x" * 30 not in blob
    assert "write a story" in ev["prompt_excerpt"]


def test_the_same_problem_is_one_record_whatever_the_numbers_in_it(events):
    a = tracking.fingerprint("quota", "script", "429 quota for project 123456 at 10:31")
    b = tracking.fingerprint("quota", "script", "429 quota for project 987654 at 11:02")
    assert a == b != tracking.fingerprint("quota", "voice", "429 quota for project 123456 at 10:31")
    tracking.failure("prompt", "Expecting value", agent="script", prompt="p" * 9000)
    ex = events[0]["prompt_excerpt"]
    assert len(ex) < 4200 and "middle left out" in ex and events[0]["prompt_chars"] == 9000


def test_a_run_that_fails_because_of_a_prompt_adopts_that_record_instead_of_adding_another(events):
    fp1 = tracking.failure("prompt", "Expecting value: line 1", agent="script", prompt="the prompt")
    fp2 = tracking.failure("step", "Expecting value: line 1", agent="script", project="p1")
    assert fp1 == fp2 and len([e for e in events if e["t"] == "failure"]) == 1


def test_a_video_step_offers_a_one_click_resume_but_a_key_problem_does_not(events):
    tracking.failure("step", "Expecting value", agent="voice", project="my-video")
    assert events[-1]["fix_action"]["url"] == "/api/projects/my-video/resume"
    tracking.failure("step", "API_KEY_INVALID", agent="voice2", project="my-video")
    assert events[-1]["fix_action"] is None


def test_agent_tasks_are_recorded_from_queued_to_failed(events):
    from app.core import tasks
    t = tasks.submit("doctor", "Studio Doctor", lambda say: (_ for _ in ()).throw(RuntimeError("503 overloaded")))
    tasks.wait(t["id"])
    states = [e["state"] for e in events if e["t"] == "run" and e["id"] == t["id"]]
    assert states == ["queued", "running", "error"]
    fail = next(e for e in events if e["t"] == "failure")
    assert fail["category"] == "network" and fail["agent"] == "doctor"
    assert next(e for e in events if e["t"] == "run" and e["state"] == "error")["fp"] == fail["fp"]


def test_a_failed_chat_task_is_recorded_with_the_instructions_it_was_given(studio, events):
    s = store.new_session("t")
    task = store.add_task(s["id"], {"agent": "researcher", "objective": "find facts", "instructions": "do X carefully", "expected_output": "a file"})
    store.set_task(s["id"], task["id"], status=store.FAILED, result={"summary": "x", "errors": "Gemini returned no answer (STOP)", "files": []})
    f = next(e for e in events if e["t"] == "failure")
    assert f["source"] == "chat-task" and f["session"] == s["id"] and "do X carefully" in f["prompt_excerpt"] and f["category"] == "empty_answer"
    run = [e for e in events if e["t"] == "run" and e["source"] == "chat-task"]
    assert run[-1]["state"] == "error" and run[-1]["id"] == f"{s['id']}:{task['id']}"


def test_chats_are_copied_message_by_message_without_resending_everything(studio, events):
    s = store.new_session("hello")
    for i in range(6):
        store.update(s["id"], lambda d, i=i: d["messages"].append({"role": "user", "text": f"m{i}", "at": 1.0 + i, "files": []}))
    chats = [e for e in events if e["t"] == "chat" and e["id"] == s["id"]]
    assert chats[-1]["count"] == 6 and len(chats[-1]["messages"]) <= 4          # only the newest few again, not the whole chat
    tracking.chat_changed(s["id"], store.load(s["id"]), full=True)
    assert len(events[-1]["messages"]) == 6                                      # a full copy for the start-up catch-up


def test_nothing_is_lost_while_the_database_is_off_it_waits_in_a_file(monkeypatch, tmp_path):
    monkeypatch.setattr(tracking, "_sink", None)
    monkeypatch.setattr(tracking, "_db_on", lambda: False)
    monkeypatch.setattr(tracking, "SPOOL", tmp_path / "spool.jsonl")
    tracking.failure("prompt", "boom", agent="x", prompt="p")
    tracking.chat_changed("abc123", {"messages": [{"role": "user", "text": "hi"}]})          # chats are re-copied later, not spooled
    lines = (tmp_path / "spool.jsonl").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["t"] == "failure"


def test_chat_memory_keeps_the_newest_that_fit_and_summarises_the_rest_for_free():
    msgs = [{"role": "user" if i % 2 == 0 else "bhim", "text": f"message {i} " + "word " * 40} for i in range(60)]
    d = {"messages": msgs}
    win = memory.window(d, budget=3000)
    assert 4 <= len(win) < 30 and win[-1][0] == 59 and win[0][0] > 0           # newest kept, oldest dropped from the view
    older, covered = memory.to_summarise(d, win)
    assert "ONE updated running summary" in older and "message 0 " in older and covered == memory.OLD_BATCH - 1 < win[0][0]
    memory.store(d, "The user wants a horror story for the Hindi channel.", covered)
    assert d["memory"]["upto"] == covered
    assert "message 40 " in memory.to_summarise(d, win)[0]                      # the next batch continues exactly where this one stopped
    assert "horror story" in memory.block(d)
    memory.store(d, "S2", win[0][0] - 1)
    assert memory.to_summarise(d, win) == ("", -1)                                    # nothing new to fold in: no extra text, no extra cost
    d["messages"] += [{"role": "user", "text": "new " * 500} for _ in range(8)]
    win2 = memory.window(d, budget=3000)
    assert memory.to_summarise(d, win2)[0]                                      # newly scrolled-out ones are handed over
    assert len(memory.window({"messages": [{"role": "user", "text": "x" * 9000}] * 6}, budget=500)) == memory.MIN_MESSAGES   # long messages never empty the view
    assert memory.window({"messages": [{"role": "user", "text": "s", "steer": True}, {"role": "user", "text": "a"}]})[0][0] == 1  # steering notes are not conversation


def test_the_planner_gets_the_summary_and_hands_one_back(studio, monkeypatch):
    from app.ai import llm
    from app.bhim import orchestrator
    s = store.new_session("t")
    store.update(s["id"], lambda d: d["messages"].extend({"role": "user", "text": f"old message {i} " + "w " * 400, "at": 1.0} for i in range(30)))
    store.update(s["id"], lambda d: d.__setitem__("memory", {"summary": "EARLIER FACT: channel is Horror Hindi", "upto": -1}))
    seen = {}

    def fake(system, user, schema, **k):
        seen["user"] = user
        return {"mode": "answer", "reply": "ok", "title": "T", "tasks": [], "memory": "NEW SUMMARY: horror channel, two stories made"}
    monkeypatch.setattr(llm, "_json", fake)
    orchestrator._plan(s["id"])
    assert "EARLIER FACT" in seen["user"] and "ONE updated running summary" in seen["user"] and "old message 0" in seen["user"]
    d = store.load(s["id"])
    assert d["memory"]["summary"].startswith("NEW SUMMARY") and d["memory"]["upto"] >= 0
    seen.clear()
    orchestrator._plan(s["id"])
    assert "ONE updated running summary" not in seen["user"]                    # already summarised: no repeat, no extra tokens


def test_the_planner_prompt_puts_what_never_changes_first_so_the_cache_can_reuse_it(studio, monkeypatch):
    from app.ai import llm
    from app.bhim import orchestrator
    s = store.new_session("t")
    store.update(s["id"], lambda d: d["messages"].append({"role": "user", "text": "make me a story", "at": 1.0, "files": []}))
    seen = {}
    monkeypatch.setattr(llm, "_json", lambda system, user, schema, **k: (seen.update(user=user), {"mode": "answer", "reply": "ok", "title": "T", "tasks": []})[1])
    orchestrator._plan(s["id"])
    u = seen["user"]
    assert u.index("Registered tools") < u.index("The user's YouTube channels") < u.index("Conversation so far") < u.index("Decide how to handle")


def test_open_and_failed_tasks_stay_in_view_however_many_newer_ones_finish():
    tasks = [{"id": "old", "status": "Failed"}, {"id": "wait", "status": "Awaiting User Approval"}] + \
            [{"id": f"d{i}", "status": "Completed"} for i in range(30)]
    ids = [t["id"] for t in memory.tasks_in_view(tasks)]
    assert "old" in ids and "wait" in ids and len(ids) == 2 + 8 and ids[-1] == "d29" and "d0" not in ids


def test_the_doctor_flags_a_costly_uncached_prompt_but_not_a_cheap_one(monkeypatch):
    from app.studio import doctor
    from app.core import config
    monkeypatch.setitem(config.PRICES, "text", (2.0, 12.0))     # the volumes below are priced at this
    row = lambda step, n, tin: [{"kind": "text", "step": step, "in": tin, "out": 100, "usd": 1.0, "at": 1.0} for _ in range(n)]
    big = doctor.check_ai_efficiency(row("BHIM", 400, 40000))                      # 16M tokens: worth caching
    assert [f["id"] for f in big] == ["ai-prefix-bhim"] and big[0]["saving_usd_month"] >= 1
    assert doctor.check_ai_efficiency(row("script", 141, 6400)) == []                # your real volume: under $1 a month, so no noise
    cached = [{**e, "note": f"{e['in']} cached input tokens"} for e in row("BHIM", 400, 40000)]
    assert doctor.check_ai_efficiency(cached) == []                                  # already cached: nothing to do


def test_the_doctor_surfaces_prompts_that_keep_failing(monkeypatch):
    from app.studio import doctor
    monkeypatch.setattr(tracking, "_db_on", lambda: True)
    monkeypatch.setattr(tracking, "failures", lambda status="open", limit=100: [
        {"id": 7, "occurrences": 5, "agent": "script", "source": "prompt", "why": "The answer was cut off", "fix": "Shorten the video",
         "error": "MAX_TOKENS"}, {"id": 8, "occurrences": 1, "agent": "voice", "source": "prompt", "why": "x", "fix": "y", "error": "z"}])
    got = doctor.check_ai_failures()
    assert [f["id"] for f in got] == ["track-7"] and "Shorten the video" in got[0]["evidence"][0]


# ------------------------------------------------------------------ automatic improvements

def test_the_studio_learns_that_scripts_come_back_too_long_and_asks_for_less(studio):
    from app.studio import calibration as cal
    assert cal.words_to_ask(1000, "horror") == 1000                         # no history: no change
    cal.record_length("horror", 1000, 1600)
    cal.record_length("horror", 1000, 1580)
    assert cal.words_to_ask(1000, "horror") == 1000                         # two drafts are not yet a habit
    cal.record_length("horror", 1000, 1620)
    assert cal.length_ratio("horror") == 1.6 and cal.words_to_ask(1000, "horror") == 625
    assert cal.status("horror")["asks"] == 0.62
    cal.record_length("horror", 625, 1000)                                   # measured against what was asked: still ~1.6, so it keeps correcting
    assert cal.words_to_ask(1000, "horror") == 625


def test_a_small_miss_or_a_wild_one_never_makes_the_studio_overcorrect(studio):
    from app.studio import calibration as cal
    for got in (1050, 1080, 1040):
        cal.record_length("kids", 1000, got)
    assert cal.length_ratio("kids") == 1.0 and cal.words_to_ask(1000, "kids") == 1000      # within 12%: left alone
    for got in (5000, 5200, 4900):
        cal.record_length("odd", 1000, got)
    assert cal.words_to_ask(1000, "odd") == 550                                              # never asks for less than 55%
    for got in (400, 420, 380):
        cal.record_length("short", 1000, got)
    assert cal.words_to_ask(1000, "short") == 1250                                           # nor more than 125%


def test_it_can_be_switched_off(studio):
    from app.studio import calibration as cal, prefs
    for _ in range(3):
        cal.record_length("horror", 1000, 1600)
    assert cal.words_to_ask(1000, "horror") < 1000
    prefs.save({"AUTO_CALIBRATE": False})
    assert cal.words_to_ask(1000, "horror") == 1000


def test_a_fresh_draft_is_recorded_and_the_next_request_uses_the_correction(studio, monkeypatch):
    from app.ai import llm
    from app.api import projects
    from app.api.schemas import NewProject
    from app.studio import calibration as cal
    asked = []

    def long_script(**k):
        asked.append(k["duration_min"])
        out = {"title_hi": "t", "title_en": "t", "slug_en": "t", "style_bible": "s", "characters": [],
               "scenes": [{"narration_hi": "शब्द " * 400, "visual_en": "v", "characters": [], "est_seconds": 5, "fact_ids": []}]}
        return out
    monkeypatch.setattr(llm, "generate_script", long_script)
    slug = projects.create(NewProject(topic="owls", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    rows = cal._read()["length"]
    assert len(rows) == 1 and rows[0]["got"] == 400 and rows[0]["target"] > 0


def test_the_doctor_tells_you_what_the_studio_corrected(studio):
    from app.studio import calibration as cal, doctor
    assert doctor.check_auto_corrections() == []
    for _ in range(3):
        cal.record_length("horror", 1000, 1600)
    f = doctor.check_auto_corrections()
    assert len(f) == 1 and f[0]["severity"] == "good" and "60% too long" in f[0]["title"]


def test_the_corrected_length_reaches_the_prompt_for_a_fresh_draft_but_not_for_a_rewrite(tmp_path, monkeypatch):
    from app.ai import llm
    from app.studio import calibration as cal, genres
    for _ in range(3):
        cal.record_length("horror", 1000, 1600)
    seen = []
    monkeypatch.setattr(llm, "_json", lambda system, user, schema, **k: (seen.append(user), {})[1])
    wpm = genres.get("horror")["wpm"]
    llm.generate_script("t", 10, "conversational", "", None, genre="horror")
    fresh = int(10 * wpm / 1.6)
    assert f"roughly {fresh} Hindi words" in seen[-1]
    llm.generate_script("t", 10, "conversational", "", None, genre="horror", previous={"scenes": []}, feedback="shorter")
    assert f"roughly {10 * wpm} Hindi words" in seen[-1]             # a rewrite follows the creator's feedback, no extra shrinking
