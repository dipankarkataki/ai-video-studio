"""BHIM - the studio manager. Understand → Plan → Delegate → Execute (parallel where possible) → Validate →
Assemble → Deliver. BHIM is the single point of contact; agents only talk to each other through it."""
import json
import re

from app.core import language
from app.studio import revive
from app.ai import english
from app.studio import policy
import time
import uuid
import traceback
import contextvars
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Dict, List, Optional

from app.core import config, logs
from app.studio import genres, guidelines
from app.ai import llm
from app.core import costs
from app.core.errors import BudgetStop, QuotaExhausted
from app.bhim import agents, factory, frontdesk, memory, store, tools
from app.core.executors import KeyedSerialExecutor
from app.bhim.store import (ASSIGNED, AWAITING_USER, CANCELLED, COMPLETED, FAILED, IN_PROGRESS, PENDING, WAITING)
from app.bhim.tools import Cancelled, Ctx

log = logs.get("bhim")
MAX_PARALLEL = 3
CHATS_AT_ONCE = 6     # chats BHIM works on at the same time; one chat's turns always run in order
TURNS = KeyedSerialExecutor(CHATS_AT_ONCE, "bhim-turn")

AGENT_CAPS = {
    "content_writer": "research (web, fact-checking, fake/misleading claim detection), articles, books, reports, "
                      "scripts, stories, any text",
    "media": "images, image editing, speech/voice-over, ambience, image-to-video (free), paid AI video if enabled, "
             "GIF, SVG, PDF/DOCX/EPUB/HTML documents, XLSX/CSV, file conversion",
    "creator": "complete multi-part deliverables (YouTube videos, e-books, courses, reports) - coordinates the "
               "content writer and media agent itself and assembles the result; starts full Hindi video projects "
               "in the Video Studio",
    "tools_manager": "builds/registers new tools when no existing tool can do a job",
    "bhim": "BHIM itself: code, calculations, data processing, quick file transformations (sandboxed Python)",
}

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "mode": {"type": "string", "enum": ["answer", "clarify", "execute"],
                 "description": "answer: reply directly (questions, chat, advice). clarify: ONE short question when "
                                "the request is materially ambiguous. execute: needs agents/tools/files."},
        "reply": {"type": "string", "description": "answer/question for the user, or a 1-2 sentence plan summary"},
        "title": {"type": "string", "description": "3-6 word chat title"},
        "memory": {"type": "string", "description": "Only when older messages are handed over for summarising: the updated running summary of the chat."},
        "objective": {"type": "string"}, "deliverable": {"type": "string"},
        "tasks": {"type": "array", "items": {"type": "object", "properties": {
            "key": {"type": "string", "description": "t1, t2…"},
            "agent": {"type": "string", "enum": list(AGENT_CAPS) + ["new"],
                      "description": "a standing agent, a promoted one (listed in the request), or 'new' to create a "
                                     "temporary specialist described in new_agent"},
            "new_agent": factory.SPEC_SCHEMA,
            "objective": {"type": "string"},
            "instructions": {"type": "string", "description": "detailed, self-contained brief for the agent"},
            "expected_output": {"type": "string", "description": "exact deliverable incl. file format"},
            "quality": {"type": "string", "description": "validation criteria"},
            "inputs": {"type": "array", "items": {"type": "string"}, "description": "existing chat files to use"},
            "depends_on": {"type": "array", "items": {"type": "string"}}},
            "required": ["key", "agent", "objective", "instructions", "expected_output", "depends_on"]}},
    },
    "required": ["mode", "reply", "title", "tasks"],
}

BHIM_CORE = """You are BHIM, the Studio Manager of BHIM Studio - a calm, capable, friendly creative director.
Before anything that costs money beyond the request (AI video clips, extra long videos, many images), say what it
will cost and ask first.
You talk to the user and run a team of agents:
""" + "\n".join(f"- {k}: {v}" for k, v in AGENT_CAPS.items()) + """

For each message: understand the real objective, expected deliverable, format, constraints and quality bar.
- Chat, questions, advice, brainstorming you can answer yourself → mode "answer".
- Ask ONE concise question (mode "clarify") only if the request is materially ambiguous or an important
  creative preference is missing. Otherwise proceed with sensible defaults (say which in the reply).
- Anything that needs files, research, media or code → mode "execute" with a plan:
  * use the FEWEST agents that do the job well; no unnecessary steps; reuse existing chat files;
  * a complete multi-part deliverable (video, e-book, course, campaign) → usually ONE creator task (it
    coordinates the writer and media agents itself); simple single-format jobs → the one specialist;
  * independent tasks run in parallel; set depends_on only for real dependencies;
  * each task gets a detailed, self-contained brief, the exact expected output (with file format) and quality
    criteria; include the user's language (Hindi/English…) and any genre/tone;
  * changing an EXISTING Video Studio project (new/edited images, music, intro, script changes…) → the media
    agent, creator or bhim (direct) using video_project_info / import_from_video_project /
    apply_to_video_project; messages starting "[From the Video Studio" come from that project's Video Assistant;
  * controlling a project's work - stop/cancel, resume/continue, start the next part, merge parts, "what is
    running" → ONE bhim (direct) task using control_video_project (stop never needs confirmation);
  * the user's OWN script → creator using start_video_project with script_file = the chat file holding their
    full script (their words are kept; never rewrite it; over 30 minutes is made automatically in parts, one after another, and joined into one video - up to 120);
  * ANY story, drama, episode or YouTube video for the user's channel (a 60-second vertical drama included, with
    or without paid AI clips) → creator using start_video_project (genres: """ + \
    ", ".join(genres.GENRES) + """). The Video Studio makes the pictures, voice, AI clips and final video itself,
    gated by the creator's approvals and spend limits, so do NOT plan separate media tasks (images, voice, AI
    clips, assembly) for it in this chat. "Open in Video Studio" / "proceed video" / "make the video" all mean
    this. Chat-made videos (images_to_video, animate_image_ai) are only for a one-off clip or demo the user asks
    for outside the Video Studio. If the user gave a maximum length, pass it as duration_min.
Costs: images, voice and text are cheap; AI video is paid and """ + \
    ("currently OFF (free stills mode - use image-to-video)" if config.STILLS_MODE else "ON") + """.
Capability gaps: if a task needs a library that isn't installed (QR codes, PowerPoint, barcodes, PDF
merging…), the agent installs a proven package (vetted ones install automatically; others ask the user) -
plan for that, never for hand-written implementations of standard formats.
Never claim work is done before it is.
AGENT FACTORY: when NO standing or promoted agent fits a task well (a narrow speciality: translation QA, data
cleaning, a niche format, a focused analysis…), set agent "new" and design a temporary specialist in new_agent:
a clear role, ONLY the registered tools it needs, the fast model unless it needs deep reasoning or long writing,
and the smallest budget that does the job. It is created for that task and destroyed when it is done. Prefer
standing agents whenever they fit - a new agent is for real gaps, not variety.
STUDIO AGENTS: the studio's own agents (YouTube sync, growth analysis, story scout, demand map, self-check,
attention model, Studio Doctor) run in the background. Use bhim (direct) with run_studio_agent / studio_status to
start or check them; never start one that is already running (the request lists what is running)."""


def bhim_system() -> str:
    """BHIM's instructions as they are now (built-in or amended), the untrusted-text rule, the language rule and
    the hard rule."""
    return (guidelines.get("bhim.manager") + "\n\n" + policy.data_rule() + "\n\n" + english.rule() + "\n\n"
            + policy.safety_rule())


def _bhim_turn(sid: str) -> None:
    costs.project.set(f"bhim:{sid}")  # BHIM's spend shows on the Spend page under this chat
    costs.step.set("BHIM")
    with costs.job("BHIM", store.load(sid).get("spend_id") or "", seed=True):
        _turn(sid)


def busy(d: dict) -> bool:
    return d.get("turn", {}).get("state") in ("planning", "running", "delivering")


# ================================================================ public entry points

LONG_MESSAGE = 4000   # longer messages (e.g. a whole script) are also saved as a file the agents read in full


def _save_long(sid: str, text: str, file_paths: List[str]) -> tuple:
    if len(text) <= LONG_MESSAGE:
        return file_paths, None
    p = store.unique_path(sid, f"your-message-{time.strftime('%Y%m%d-%H%M%S')}.md")
    p.write_text(text, encoding="utf-8")
    rel = store.register_file(sid, p, "user", "full text of your long message")["path"]
    return list(file_paths) + [rel], rel


def _status_reply(sid: str, d: dict) -> str:
    """"Are you awake?" answered at once and free: what is running and when it last moved."""
    steps = [e for t in d["tasks"] if t.get("turn") == d["turn"].get("turn") for e in t.get("log", [])]
    if not steps:
        return "I'm still working on your request - no need to resume anything."
    last = max(steps, key=lambda e: e["at"])
    return (f"I'm still working - nothing to resume. Last step {int((time.time() - last['at']) // 60)} min ago: "
            f"{last['text'][:120]}. If it stays like that, press Stop and then say \"continue\".")


def post_message(sid: str, text: str, file_paths: List[str], auto: bool = False) -> dict:
    d = store.load(sid)
    file_paths, long_file = _save_long(sid, text, file_paths)
    if busy(d):  # the chat stays free while the agents work: answered at once, never queued behind them
        at = time.time()
        store.update(sid, lambda x: x["messages"].append(
            {"role": "user", "text": text, "files": file_paths, "at": at, "long_file": long_file}))
        if _STOP_WORDS.match(text.strip()):
            cancel(sid)
            _say(sid, "⏹ Stopping. The step already in progress finishes first; finished work is kept.")
        elif revive.RESUME_WORDS.match(text.strip()):
            _say(sid, _status_reply(sid, d))
        else:
            frontdesk.take(sid, text, file_paths, at)
        return {"ok": True}

    def fn(x):
        x["messages"].append({"role": "user", "text": text, "files": file_paths, "at": time.time(),
                              "long_file": long_file})
    store.update(sid, fn)
    start_turn(sid, auto)
    return {"ok": True}


def start_turn(sid: str, auto: bool = False) -> None:
    """Work on the chat's latest message."""
    def fn(x):
        x["cancel"] = False
        x["resumable"] = bool((x.get("turn") or {}).get("state") == "error" or (x.get("turn") or {}).get("interrupted"))
        if not auto:
            x["revived"] = 0                  # a new instruction from you: the automatic tries start again
        if not auto or not x.get("spend_id"):
            x["spend_id"] = uuid.uuid4().hex[:12]    # a new job; an automatic resume keeps what was spent
        x["turn"] = {"state": "planning", "started": time.time(), "message": "BHIM is understanding your request…"}
    store.update(sid, fn)
    TURNS.submit(sid, _bhim_turn, sid)


def cancel(sid: str) -> None:
    store.update(sid, lambda d: d.__setitem__("cancel", True))


# ================================================================ a full turn

_STOP_WORDS = re.compile(r"^\W*(please\s+)?(stop|cancel|abort|halt|रोको|रोक\s*दो|रुको|बंद\s*करो|band\s*karo|ruko|roko)"
                         r"(\s+(it|this|that|now|the\s+video|the\s+process|everything|all|सब|अभी|प्रोसेस|वीडियो))*\W*$", re.I)


def _quick_stop(sid: str) -> bool:
    """'stop' / 'रोको' as the whole message: stop at once, without asking the AI (instant and free)."""
    d = store.load(sid)
    users = [m for m in d["messages"] if m["role"] == "user"]
    if not users or not _STOP_WORDS.match(users[-1]["text"].strip()):
        return False
    from app.api import projects as api
    from app.studio import storage
    linked = d.get("project")
    busy = [p for p in storage.list_projects()
            if (p.get("job") or {}).get("state") == "running" or p.get("queue")]
    targets = [linked] if linked else [p["slug"] for p in busy]
    if not targets:
        _say(sid, "Nothing is running in the Video Studio right now, so there is nothing to stop.")
        return True
    if len(targets) > 1 and re.search(r"\b(all|everything)\b|सब", users[-1]["text"], re.I):
        for t in targets:
            api.stop(t)
        _say(sid, f"⏹ Stopped all {len(targets)} running videos. Finished work is kept - Resume each when you want.")
        return True
    if len(targets) > 1:
        _say(sid, "Several videos are working - which one should I stop? " + "; ".join(
            f"**{p.get('title_hi') or p.get('topic')}**" for p in busy) + ". (Or say \"stop all\".)")
        return True
    r = api.stop(targets[0])
    tp = storage.load(targets[0])
    name = (tp.get("script") or {}).get("title_hi") or tp.get("topic") or targets[0]
    _say(sid, (f"⏹ Stopped the work on **{name}**. Finished work is kept and nothing more is spent - "
               "say \"resume\" or click Resume to continue from the same point.") if r["stopped"]
         else "That video isn't running anything right now.", links=[f"/#p/{targets[0]}"])
    return True


def _quick_resume(sid: str) -> bool:
    """'continue' / 'wake up' as the whole message: resume the stopped video at once, without asking the AI. A chat
    request that was itself cut off goes to the planner, which continues it from the saved files."""
    d = store.load(sid)
    users = [m for m in d["messages"] if m["role"] == "user"]
    if not users or d.get("resumable") or not revive.RESUME_WORDS.match(users[-1]["text"].strip()):
        return False
    from app.api import projects as api
    from app.studio import storage
    waiting = [p for p in storage.list_projects() if (p.get("job") or {}).get("state") in ("stopped", "error", "paused")]
    linked = d.get("project")
    targets = [p for p in waiting if p["slug"] == linked] if linked else waiting
    if not targets:
        return False                          # nothing is stopped: "continue" may answer BHIM's own question
    if len(targets) > 1:
        _say(sid, "Several videos are waiting - open the one to continue and press Resume: " + "; ".join(
            f"**{p.get('title_hi') or p.get('topic')}**" for p in targets) + ".")
        return True
    p = targets[0]
    r = api.resume(p["slug"])
    _say(sid, f"▶ Resumed **{p.get('title_hi') or p.get('topic')}** ({r.get('resumed')}).", links=[f"/#p/{p['slug']}"])
    return True


def _turn(sid: str) -> None:
    try:
        if _quick_stop(sid) or _quick_resume(sid):
            _state(sid, "idle")
            return
        plan = _plan(sid)
        if plan["mode"] != "execute" or not plan.get("tasks"):
            _say(sid, plan["reply"], kind=plan["mode"])
            _state(sid, "idle")
            return
        turn_id = "p" + str(int(time.time()))
        keymap = {}
        for t in plan["tasks"]:
            task = store.add_task(sid, {"turn": turn_id, "agent": t["agent"], "design": t.get("new_agent"),
                                        "objective": t["objective"],
                                        "instructions": t["instructions"], "expected_output": t["expected_output"],
                                        "quality": t.get("quality", ""), "inputs": t.get("inputs", []),
                                        "depends_on_keys": t.get("depends_on", []), "status": ASSIGNED,
                                        "context": _context(sid), "channel_context": _channel_slice(sid, t["agent"])})
            keymap[t["key"]] = task["id"]
        store.update(sid, lambda d: [t.__setitem__("depends_on", [keymap[k] for k in t.pop("depends_on_keys", [])
                                                                   if k in keymap])
                                     for t in d["tasks"] if t.get("turn") == turn_id])
        _say(sid, plan["reply"], kind="plan", turn=turn_id)
        _state(sid, "running", "Agents are working…", turn=turn_id)
        _schedule(sid, turn_id)
        _deliver(sid, turn_id)
    except BudgetStop as e:
        def hold_back(d):
            for t in d["tasks"]:
                if t["status"] in (PENDING, ASSIGNED, WAITING, IN_PROGRESS):
                    t["status"] = CANCELLED
        store.update(sid, hold_back)
        _say(sid, f"⏸ {e} Everything finished so far is saved.", kind="error")
        _state(sid, "error")
    except QuotaExhausted as e:
        _say(sid, f"⏸ I had to pause: {e}. Everything finished so far is saved - send 'continue' when quota is available.",
             kind="error")
        _state(sid, "error")
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        from app.ai.gemini import _transient
        _say(sid, f"⚠️ Something went wrong: {str(e)[:400]}", kind="error")
        _state(sid, "error", interrupted=_transient(e))


def _channel_slice(sid: str, agent: str) -> str:
    """What this agent should know about the channel of the chat's video (app/intelligence/context.py)."""
    from app.intelligence import context
    return context.for_agent(store.load(sid).get("project"), agent)[0]


def _context(sid: str) -> str:
    d = store.load(sid)
    msgs = [m for m in d["messages"] if not m.get("steer")][-8:]
    return memory.block(d) + "\n".join(f"{m['role']}: {m['text'][:800]}" for m in msgs)


def _plan(sid: str) -> dict:
    d = store.load(sid)
    def line(m):
        t = m["text"]
        if m.get("long_file") and len(t) > 2500:
            t = (t[:2500] + f"… [message continues - {len(m['text'])} characters in total. The COMPLETE text is in "
                            f"the chat file '{m['long_file']}': list it in the inputs of every task that needs it and "
                            "tell the agent to read it in full.]")
        else:
            t = t[:2500]
        return f"{m['role'].upper()}: {t}" + (f" [files: {', '.join(m['files'])}]" if m.get("files") else "")
    win = memory.window(d)
    history = "\n".join(line(m) for _, m in win)
    recent = [{"agent": t["agent"], "objective": t["objective"][:120], "status": t["status"],
               "files": (t.get("result") or {}).get("files", [])} for t in memory.tasks_in_view(d["tasks"])]
    older, covered = memory.to_summarise(d, win)
    # What rarely changes (tools, channels, agents) comes FIRST and what changes every message (the chat) LAST: Gemini
    # reuses a repeated start of a prompt at a quarter of the price, so this order makes the long fixed part nearly free.
    user = (f"Registered tools: {', '.join(sorted(t['name'] for t in tools.tool_list()))}"
            + "\n\nThe user's YouTube channels (use one when the request mentions it; include its brief in the "
              "task instructions so agents write for that audience; otherwise write for a broad audience): "
            + (" | ".join(f"{c['name']} (id {c['id']}): {c.get('about', '')[:150]}; audience: {c.get('audience', '')[:100]}"
                          for c in _channels()) or "none yet")
            + "\n\n" + _agents_context()
            + "\n\n" + _video_context(sid)
            + "\n\n" + _running_context()
            + "\n\n" + memory.block(d) + (older + "\n\n" if older else "") + f"Conversation so far:\n{history}\n\nFiles in this chat: "
            + (", ".join(f"{f['path']} ({f['kind']}, by {f['by']})" for f in d["files"][-80:]) or "none")
            + f"\n\nRecent tasks: {json.dumps(recent, ensure_ascii=False)}"
            + "\n\nDecide how to handle the LAST user message.")
    plan = llm._json(bhim_system(), user, _plan_schema(), effort="medium", max_tokens=16000)
    if d["title"] == "New chat" and plan.get("title"):
        store.update(sid, lambda x: x.__setitem__("title", plan["title"][:60]))
    if older and plan.get("memory"):
        store.update(sid, lambda x: memory.store(x, plan["memory"], covered))      # what scrolled out is kept, for free
    return plan


def _plan_schema() -> dict:
    """The plan schema with the promoted agents of today (they can be assigned like standing ones)."""
    schema = json.loads(json.dumps(PLAN_SCHEMA))
    enum = schema["properties"]["tasks"]["items"]["properties"]["agent"]["enum"]
    enum[:] = list(AGENT_CAPS) + [a["id"] for a in factory.custom()] + ["new"]
    return schema


def _agents_context() -> str:
    """Promoted agents BHIM can assign. They rarely change, so they belong to the fixed start of the prompt."""
    promoted = [f"{a['id']}: {a['purpose']}" for a in factory.custom()]
    return "Promoted agents (assign by id): " + ("; ".join(promoted) or "none")


def _running_context() -> str:
    """The studio agents working right now (never start them twice). This changes often, so it comes late."""
    from app.core import tasks
    running = [f"{t['kind']} ({t['state']}): {t['title']}" for t in tasks.listing("*") if t["state"] in tasks.ACTIVE]
    return "Studio agents running now: " + ("; ".join(running) or "none")


def _schedule(sid: str, turn_id: str) -> None:
    """Run tasks as their dependencies complete; independent ones in parallel."""
    running: Dict[str, object] = {}
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL, thread_name_prefix=f"agents-{sid}") as pool:
        while True:
            d = store.load(sid)
            tasks = [t for t in d["tasks"] if t.get("turn") == turn_id and not t.get("parent")]
            by_id = {t["id"]: t for t in tasks}
            if d.get("cancel"):
                for t in tasks:
                    if t["status"] in (PENDING, ASSIGNED, WAITING):
                        store.set_task(sid, t["id"], status=CANCELLED)
            for t in tasks:
                if t["status"] not in (PENDING, ASSIGNED, WAITING) or t["id"] in running:
                    continue
                deps = [by_id.get(x) for x in t["depends_on"]]
                if any(x and x["status"] in (FAILED, CANCELLED) for x in deps):
                    store.set_task(sid, t["id"], status=CANCELLED, note="a task it depends on failed")
                elif all(x and x["status"] in (COMPLETED, AWAITING_USER) for x in deps):
                    store.set_task(sid, t["id"], status=IN_PROGRESS)
                    running[t["id"]] = pool.submit(contextvars.copy_context().run, execute_task, sid, t["id"])
                elif t["status"] != WAITING:
                    store.set_task(sid, t["id"], status=WAITING)
            for tid, fut in list(running.items()):
                if fut.done():
                    running.pop(tid)
                    fut.result()  # re-raise quota errors
            if not running and all(by_id[t]["status"] not in (PENDING, ASSIGNED, WAITING, IN_PROGRESS)
                                   for t in by_id):
                break
            if running:   # wake when a task finishes (or each second to notice Stop) - no busy polling
                wait(list(running.values()), timeout=1.0, return_when=FIRST_COMPLETED)
            else:
                time.sleep(0.5)


def _ctx(sid: str, task: dict) -> Ctx:
    return Ctx(sid, task["id"], task["agent"], log=lambda s, t=task["id"]: store.task_log(sid, t, s),
               cancelled=lambda: store.load(sid).get("cancel", False), orchestrator=ORCH)


def execute_task(sid: str, tid: str) -> dict:
    """Run one task with its agent, validate, retry once with BHIM's feedback, record the result."""
    d = store.load(sid)
    task = store.get_task(d, tid)
    deps = [store.get_task(d, x).get("result") for x in task.get("depends_on", []) if store.get_task(d, x)]
    store.set_task(sid, tid, status=IN_PROGRESS)
    result, temp = None, None
    try:
        if task["agent"] == "new":
            try:
                temp = factory.create(task.get("design") or {}, sid, tid)
            except ValueError as e:
                result = {"task_id": tid, "status": "failed", "summary": f"The specialist couldn't be created: {e}",
                          "files": [], "errors": str(e)}
                store.set_task(sid, tid, status=FAILED, result=result)
                return result
            spec = agents.get(temp)
            task = dict(task, agent=temp)
            store.set_task(sid, tid, agent=temp, agent_name=spec["name"])
            store.task_log(sid, tid, f"🧩 BHIM created a temporary agent: {spec['name']} - tools {', '.join(spec['tools'])}; "
                                     f"{spec['model']} model; budget ${spec['budget_usd']:.2f}"
                           + (f"; not granted: {', '.join(spec['denied_tools'])}" if spec.get("denied_tools") else ""))
        spent, first_review = 0.0, None
        for attempt in (1, 2):
            store.task_log(sid, tid, f"Attempt {attempt}: {agents.get(task['agent'])['name']} started")
            result = agents.run(task["agent"], task, _ctx(sid, task), [r for r in deps if r], spent_before=spent)
            spent += result.get("usd") or 0
            result["usd"] = round(spent, 4)          # the task's total, across attempts
            if result.get("budget_stop"):            # a retry would only spend more: report it as it is
                result["validation"] = {"ok": False, "problems": [result["summary"]]}
                break
            if result["status"] == "awaiting_user":
                result["validation"] = {"ok": True, "notes": "waiting for the creator's approval"}
                break
            result["validation"] = validate(sid, task, result)
            if result["validation"]["ok"]:
                break
            first_review = first_review or result["validation"]
            store.task_log(sid, tid, f"BHIM review: not accepted - {result['validation']['problems']}")
            task = dict(task, fix=result["validation"].get("fix_instructions") or "; ".join(result["validation"]["problems"]))
        _learn_from_review(task, result, first_review, tid)
        status = (AWAITING_USER if result["status"] == "awaiting_user" else
                  COMPLETED if result["validation"]["ok"] and result["status"] == "completed" else FAILED)
    except Cancelled:
        status, result = CANCELLED, {"task_id": tid, "status": "cancelled", "summary": "Cancelled by the user",
                                     "files": [], "errors": ""}
    except BudgetStop as e:                  # stops the whole request, not just this task
        result = {"task_id": tid, "status": "failed", "summary": str(e), "files": (result or {}).get("files", []),
                  "errors": str(e), "budget_stop": True}
        store.set_task(sid, tid, status=FAILED, result=result)
        raise
    finally:
        if temp:     # destroyed whatever happened (finished, failed, cancelled, quota)
            rec = factory.destroy(temp, result)
            store.task_log(sid, tid, f"🧩 temporary agent removed ({rec.get('status')}, ${rec.get('usd') or 0:.3f})"
                           + (f"; retired its tools: {', '.join(rec['retired_tools'])}" if rec.get("retired_tools") else ""))
    store.set_task(sid, tid, status=status, result=result)
    return result


def _learn_from_review(task: dict, result: dict, first_review: Optional[dict], tid: str) -> None:
    """Skills and guidelines: note which skills were used and whether the first attempt was accepted; when a retry
    fixed what the review named, keep the reviewer's general lesson as a proposal (no extra AI call)."""
    try:
        from app.bhim import skillbook
        used = [t.split(":", 1)[1] for t in result.get("tools_used") or [] if t.startswith("skill:")]
        skillbook.record_outcome(used, first_try=first_review is None and bool((result.get("validation") or {}).get("ok")))
        lesson = (first_review or {}).get("lesson")
        if lesson and (result.get("validation") or {}).get("ok"):
            spec = agents.get(task["agent"])
            skillbook.learn(skillbook.key_for(spec, task["agent"]), lesson,
                            "; ".join(first_review.get("problems") or [])[:300], source="review", task=tid)
    except Exception as e:  # noqa: BLE001 - learning is a bonus; it never fails a task
        log.info("skill notebook not updated: %s", e)


CHECK_SYSTEM = (
    "You are BHIM reviewing an agent's work before it reaches the user. Accept it if it fulfils the brief and "
        "expected output (right format, complete, accurate, good quality). Be practical, not perfectionist. If not "
        "acceptable, list concrete problems and precise fix instructions.")



def validate(sid: str, task: dict, result: dict) -> dict:
    """Technical checks on every file + BHIM's review against the brief."""
    problems = []
    if result["status"] == "failed":
        problems.append(f"agent reported failure: {result.get('errors') or result.get('summary')}")
    if "claimed but missing" in (result.get("errors") or ""):
        problems.append("agent listed files that don't exist")
    infos = []
    for f in result.get("files", []):
        info = tools.inspect(store.fdir(sid) / f)
        infos.append(info)
        if not info.get("valid"):
            problems.append(f"{f} is invalid: {info.get('problem')}")
    if problems:
        return {"ok": False, "problems": problems, "fix_instructions": "; ".join(problems), "files": infos}
    review = llm._json(
        guidelines.get("bhim.work_check"),
        json.dumps({"objective": task["objective"], "expected_output": task.get("expected_output"),
                    "quality": task.get("quality"), "agent_summary": result.get("summary"),
                    "text_output": (result.get("output_text") or "")[:6000], "files": infos,
                    "agent_notes": result.get("errors")}, ensure_ascii=False),
        {"type": "object", "properties": {"ok": {"type": "boolean"}, "problems": {"type": "array", "items": {"type": "string"}},
                                          "fix_instructions": {"type": "string"},
                                          "lesson": {"type": "string", "description": "Only when not ok AND the mistake is "
                                                     "a repeatable habit: ONE general imperative sentence (20-300 characters) "
                                                     "that would stop this kind of mistake in any future task. No topic "
                                                     "details, links or permissions. Empty otherwise."}},
                                          "required": ["ok", "problems"]},
        effort="low", max_tokens=4000)
    review["files"] = infos
    return review


DELIVER_SYSTEM = (
    "You are BHIM delivering results to the user. Write a short, warm, clear message in English (quote any Hindi "
        "content in Hinglish): "
        "what was made, key highlights, anything that failed or is waiting for their approval (and what to do), "
        "and 1-2 useful next-step suggestions. Do not list file paths (they are shown separately). Markdown ok.")



def _deliver(sid: str, turn_id: str) -> None:
    _state(sid, "delivering", "BHIM is checking the results…", turn=turn_id)
    d = store.load(sid)
    tasks = [t for t in d["tasks"] if t.get("turn") == turn_id]
    top = [t for t in tasks if not t.get("parent")]
    files = []
    for t in top:
        for f in (t.get("result") or {}).get("files", []):
            if f not in files:
                files.append(f)
    if d.get("cancel"):
        _say(sid, "Stopped. Anything already finished is kept below.", kind="result", turn=turn_id, files=files)
        _state(sid, "idle")
        return
    summary = llm._json(
        guidelines.get("bhim.delivery"),
        json.dumps({"request": d["messages"][-1]["text"] if d["messages"] else "",
                    "tasks": [{"agent": t["agent"], "objective": t["objective"], "status": t["status"],
                               "summary": (t.get("result") or {}).get("summary"),
                               "errors": (t.get("result") or {}).get("errors"),
                               "pending": (t.get("result") or {}).get("pending")} for t in tasks]},
                   ensure_ascii=False),
        {"type": "object", "properties": {"message": {"type": "string"}}, "required": ["message"]},
        effort="low", max_tokens=4000)
    links = [t["link"] for t in tasks if t.get("link")]
    _say(sid, summary["message"], kind="result", turn=turn_id, files=files, links=links)
    _state(sid, "idle")


# ================================================================ called by agents (through BHIM)

class Orchestrator:
    def subtask(self, ctx: Ctx, parent: dict, agent: str, args: dict) -> dict:
        """Creator → BHIM → specialist. Runs now (the caller waits), tracked as a child task."""
        sub = store.add_task(ctx.sid, {"turn": parent.get("turn"), "parent": parent["id"], "agent": agent,
                                       "design": args.get("specialist"),
                                       "objective": args.get("objective", ""), "instructions": args.get("instructions", ""),
                                       "expected_output": args.get("expected_output", ""),
                                       "inputs": args.get("input_files", []), "status": ASSIGNED,
                                       "context": parent.get("context", "")})
        store.update(ctx.sid, lambda d: store.get_task(d, parent["id"])["subtasks"].append(sub["id"]))
        ctx.log(f"↳ BHIM assigned {'a new specialist' if agent == 'new' else agents.get(agent)['name']}: {sub['objective'][:80]}")
        r = execute_task(ctx.sid, sub["id"])
        return {"ok": r.get("status") == "completed" and r.get("validation", {}).get("ok", False),
                "summary": r.get("summary"), "files": r.get("files", []),
                "text": (r.get("output_text") or "")[:20000], "problems": r.get("validation", {}).get("problems")}

    def request_tool(self, ctx: Ctx, parent: dict, capability: str, io: str) -> dict:
        before = {t["name"] for t in tools.tool_list() if t["dynamic"]}
        r = self.subtask(ctx, parent, "tools_manager", {
            "objective": f"Provide a tool for: {capability}",
            "instructions": f"Requested by the {ctx.agent} agent. Inputs/outputs: {io}. Reuse an existing tool if "
                            f"one fits; otherwise create, test and register one. Allow agent '{ctx.agent}' to use it.",
            "expected_output": "name of a registered, tested tool and how to call it"})
        new = [t for t in tools.tool_list() if t["dynamic"] and t["name"] not in before]
        if new:  # make sure the requester can call it; a temporary agent's tools leave with it
            for t in new:
                tools.REGISTRY[t["name"]].agents.add(ctx.agent)
                if agents.get(ctx.agent).get("temporary"):
                    tools.set_owner(t["name"], ctx.agent)
        return {**r, "new_tools": [t["name"] for t in new],
                "note": "The tool is now in your tool list - call it directly."}

    def start_video_project(self, ctx: Ctx, args: dict) -> dict:
        from app.api import projects as main  # lazy: the API imports this package
        from app.studio import channels
        script_text = None
        if args.get("script_file"):
            p = ctx.path(args["script_file"])
            if p.suffix.lower() == ".docx":
                import docx
                script_text = "\n\n".join(x.text for x in docx.Document(str(p)).paragraphs if x.text.strip())
            else:
                script_text = p.read_text(encoding="utf-8-sig", errors="replace")
        try:
            dur = float(args.get("duration_min") or 0)
        except (TypeError, ValueError):
            dur = 0
        if script_text:
            dur = 0  # measured from the script
        if dur and not 0.5 <= dur <= 120:
            return {"ok": False, "error": f"A Video Studio video can be 0.5-120 minutes; {dur:g} minutes was requested.",
                    "note": "Don't retry with the same length. Tell the user the 120-minute limit and offer options: "
                            "split the material into parts/episodes of up to 30 minutes each (one project per part), "
                            "or shorten it. Finish with status awaiting_user and ask which they prefer."}
        ch = next((c for c in channels.list_all() if args.get("channel") and
                   args["channel"].lower() in (c["id"], c["name"].lower())), None)
        g = genres.normalize(args.get("genre")) or (ch or {}).get("genre") or genres.DEFAULT_GENRE
        body = main.NewProject(topic=args["topic"], script_text=script_text,
                               duration_min=None if script_text else float(args.get("duration_min") or (ch or {}).get("duration_min") or 3),
                               genre=g, channel_id=ch["id"] if ch else None,
                               language_style=(ch or {}).get("language_style") or "conversational",
                               language=language.of_channel(ch) if ch else None,      # EN: the channel's language
                               audience=args.get("audience") or (ch or {}).get("audience", ""), notes=args.get("notes", ""),
                               voice=args.get("voice") if _valid_voice(args.get("voice")) else
                               ((ch or {}).get("voice") if _valid_voice((ch or {}).get("voice")) else genres.default_voice(g)),
                               research=args.get("research"))
        try:
            slug = main.create(body)["slug"]
        except main.HTTPException as e:  # e.g. the script is longer than the limit
            return {"ok": False, "error": str(e.detail),
                    "note": "Explain this to the user. For a too-long script, offer to split it into parts at natural "
                            "break points (words unchanged, one project per part). Finish with status awaiting_user."}
        link = f"/#p/{slug}"                       # a hash link: opens inside the page that is already open
        from app.studio import storage
        storage.update(slug, lambda d: d.__setitem__("origin", {"chat": ctx.sid}))
        store.update(ctx.sid, lambda d: store.get_task(d, ctx.task_id).__setitem__("link", link))
        _say(ctx.sid, f"🎬 The video is started in the Video Studio: **{(body.topic or slug)[:90]}**. Open it any time, "
                      "or follow it under Video Studio in the sidebar.", links=[link])
        return {"ok": True, "result": {"project": slug, "link": link,
                                       "status": "started - the creator approves research, script, voice, images "
                                                 "and the final video in the Video Studio"},
                "note": "Finish with status awaiting_user and mention the Video Studio link."}


ORCH = Orchestrator()


def _video_context(sid: str) -> str:
    from app.bhim import bridge
    try:
        return bridge.plan_context(sid)
    except Exception:  # noqa: BLE001
        return ""


def _channels():
    from app.studio import channels
    return channels.list_all()


def _valid_voice(v) -> bool:
    from app.ai import voices
    return bool(v) and voices.is_valid(v)


# ================================================================ helpers

def _say(sid: str, text: str, kind: str = "answer", turn: str = "", files: Optional[List[str]] = None,
         links: Optional[List[str]] = None) -> None:
    msg = {"role": "bhim", "text": text, "kind": kind, "turn": turn, "files": files or [], "links": links or [],
           "at": time.time()}
    store.update(sid, lambda d: d["messages"].append(msg))
    from app.bhim import bridge
    bridge.mirror(sid, msg)  # chats linked to a video project also report in its Video Assistant panel


def _state(sid: str, state: str, message: str = "", turn: str = "", interrupted: bool = False) -> None:
    store.update(sid, lambda d: d.__setitem__("turn", {"state": state, "message": message, "turn": turn,
                                                       "at": time.time(), "interrupted": interrupted}))


def recover_on_startup() -> None:
    for s in store.list_sessions():
        if s["state"] in ("planning", "running", "delivering"):
            def fn(d):
                d["turn"] = {"state": "error", "message": "Interrupted by a restart", "interrupted": True, "at": time.time()}
                for t in d["tasks"]:
                    if t["status"] in (PENDING, ASSIGNED, WAITING, IN_PROGRESS):
                        t["status"] = CANCELLED
                d["messages"].append({"role": "bhim", "kind": "error", "at": time.time(), "files": [],
                                      "text": "The app restarted while I was working. Finished files are kept - "
                                              "say \"continue\" to carry on."})
            store.update(s["id"], fn)
