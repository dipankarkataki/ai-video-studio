"""The chat stays free while the agents work: a message sent during a turn is answered here, on its own threads, by
one quick call to the light model that can see what the agents are doing. It is then one of:
  answer      - replied to at once
  instruction - passed to the running agents (they read it between steps)
  new_task    - unrelated work: started in its own chat, which runs alongside this one
"""
import contextvars
import json
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from typing import List

from app.studio import guidelines
from app.ai import llm
from app.bhim import store
from app.core import costs, logs
from app.core.errors import BudgetStop

log = logs.get("frontdesk")
POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bhim-frontdesk")

SYSTEM = """You are BHIM answering your creator while your agents are busy with an earlier request in this chat.
Decide what the new message is and reply briefly, in simple English.
- "answer": a question or remark (progress, what is taking long, what was found, anything you can answer from the
  state given). Answer ONLY from that state: say what is being done now and how long ago it last moved. Never invent
  results or times, and never claim you changed something.
- "instruction": it changes or adds to the work that is running now. Reply that you are passing it to the agents,
  who read it at their next step.
- "new_task": a separate piece of work that does not belong to the running request. Reply that you are starting it
  in its own chat, so it runs alongside.
When unsure between instruction and new_task, choose instruction. Asking about progress is always "answer"."""

SCHEMA = {"type": "object", "properties": {"kind": {"type": "string", "enum": ["answer", "instruction", "new_task"]},
                                           "reply": {"type": "string"}}, "required": ["kind", "reply"]}


def _picture(d: dict) -> str:
    """What the agents are doing, small enough for a quick call."""
    now = time.time()
    turn = d.get("turn") or {}
    tasks = [{"agent": t.get("agent"), "status": t.get("status"), "objective": t.get("objective", "")[:300],
              "latest_steps": [{"minutes_ago": int((now - e["at"]) // 60), "step": e["text"][:220]}
                               for e in t.get("log", [])[-5:]]}
             for t in d["tasks"] if t.get("turn") == turn.get("turn")]
    return json.dumps({"state": turn.get("state"), "tasks": tasks, "files": [f["path"] for f in d["files"][-20:]],
                       "recent_messages": [{"from": m["role"], "text": m["text"][:600]} for m in d["messages"][-8:]]},
                      ensure_ascii=False)


def take(sid: str, text: str, files: List[str], at: float) -> None:
    store.update(sid, lambda d: d.__setitem__("replying", time.time()))
    POOL.submit(contextvars.copy_context().run, _handle, sid, text, files, at)


def _handle(sid: str, text: str, files: List[str], at: float) -> None:
    with costs.job("front desk"):
        _reply(sid, text, files, at)


def _reply(sid: str, text: str, files: List[str], at: float) -> None:
    from app.bhim import orchestrator
    costs.project.set(f"bhim:{sid}")
    costs.step.set("BHIM")
    links: List[str] = []
    try:
        r = llm._json(guidelines.get("bhim.front_desk"), f"State:\n{_picture(store.load(sid))}\n\nNew message from the creator:\n{text}",
                      SCHEMA, effort="low", max_tokens=2000)
        kind, reply = r["kind"], r["reply"]
        if kind == "new_task":
            links = [f"#chat/{_new_chat(sid, text, files)}"]
    except BudgetStop as e:
        kind, reply = "answer", f"⏸ {e}"
    except Exception as e:  # noqa: BLE001 - the message must not be lost
        log.warning("[chat %s] quick reply failed: %s", sid, e)
        kind, reply = "instruction", "I couldn't answer just now, so I passed your message to the agents."
    if kind == "instruction":
        _instruct(sid, text, at)
    orchestrator._say(sid, reply, links=links)
    store.update(sid, lambda d: d.__setitem__("replying", 0))


def _instruct(sid: str, text: str, at: float) -> None:
    from app.bhim import orchestrator
    if not orchestrator.busy(store.load(sid)):          # the work finished meanwhile: it is the next request
        orchestrator.start_turn(sid)
        return

    def fn(d):
        d["notes"].append({"at": time.time(), "text": text})
        for m in d["messages"]:
            if m["role"] == "user" and m["at"] == at:
                m["steer"] = True
    store.update(sid, fn)


def _new_chat(sid: str, text: str, files: List[str]) -> str:
    from app.bhim import orchestrator
    new = store.new_session(text.split("\n")[0][:60])["id"]
    project = store.load(sid).get("project")
    if project:                                         # keep reporting into the same video's assistant panel
        store.update(new, lambda d: d.__setitem__("project", project))
    carried = []
    for rel in files:
        src = store.fdir(sid) / rel
        if src.is_file():
            dst = store.unique_path(new, src.name)
            shutil.copyfile(src, dst)
            carried.append(store.register_file(new, dst, "user", "carried over from the other chat")["path"])
    orchestrator.post_message(new, text, carried)
    return new
