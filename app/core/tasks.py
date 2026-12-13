"""Background tasks for the studio's agents (YouTube sync, analysis, story scout, demand map, self-check, the Doctor,
the autopilot): each runs on its own worker, so one agent never blocks another.

- Tasks that touch the same data share a `lock` name (e.g. "yt:<channel>" for a channel's YouTube data): the second
  one waits in the queue and starts the moment the first is done - nothing is refused, nothing collides.
- The same task asked for twice (same `key`) joins the one already queued or running, so nothing is paid twice.
- At most MAX_RUNNING agent tasks run at the same time (protects the API rate limits and this computer).
- Every task is listed on Runs & queue: queued, running, done or failed, with its latest message.
- History survives a restart (workspace/agent-tasks.json, last KEEP tasks); a task that was running when the studio
  stopped is listed as interrupted - never shown as still running.
- A queued or running task can be stopped: it uses the same checkpoints as a video's Stop (before every AI call and at
  each progress message), so nothing more is paid for; a call already in flight finishes.
Video steps have their own per-video queue (app/pipeline/jobs.py): different videos run side by side.
"""
import contextvars
import json
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import contextmanager
from typing import Callable, Dict, Iterable, List, Optional

from app.core import cancel, config, costs, logs
from app.core.errors import BudgetStop

MAX_RUNNING = 4
KEEP = 60                       # finished tasks kept for the Runs page
log = logs.get("tasks")

_tasks: "OrderedDict[str, dict]" = OrderedDict()
_guard = threading.RLock()
_locks: Dict[str, threading.Lock] = {}
_slots = threading.BoundedSemaphore(MAX_RUNNING)
ACTIVE = ("queued", "running")
FILE = config.ROOT / "workspace" / "agent-tasks.json"
_io = threading.Lock()


def _persist() -> None:
    """Save the task list (atomic write). Called on every state change - a handful per task."""
    with _guard:
        rows = [_public(t) for t in _tasks.values() if not t.get("_quiet") or t["state"] not in ACTIVE]
    with _io:
        try:
            FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = FILE.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
            tmp.write_text(json.dumps(rows[-KEEP:], ensure_ascii=False), encoding="utf-8")
            tmp.replace(FILE)
        except OSError as e:
            log.warning("agent history not saved: %s", e)


def restore() -> int:
    """Load the history at start-up; tasks cut off by a stop are marked interrupted."""
    try:
        rows = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    with _guard:
        for t in rows[-KEEP:]:
            if t.get("state") in ACTIVE:
                t.update(state="interrupted", message="The studio stopped while this was running - start it again",
                         finished=t.get("started") or t.get("created"))
            t.setdefault("_quiet", False)
            _tasks.setdefault(t["id"], t)
    return len(rows)


def _lock(name: str) -> threading.Lock:
    with _guard:
        return _locks.setdefault(name, threading.Lock())


@contextmanager
def hold(*names: str):
    """Hold named data locks (sorted - no deadlocks) for work done outside submit(), e.g. the autopilot."""
    got = [_lock(n) for n in sorted(set(n for n in names if n))]
    for lk in got:
        lk.acquire()
    try:
        yield
    finally:
        for lk in reversed(got):
            lk.release()


def _public(t: dict) -> dict:
    return {k: v for k, v in t.items() if not k.startswith("_")}


def _trim() -> None:
    done = [k for k, t in _tasks.items() if t["state"] not in ACTIVE]
    for k in done[:-KEEP] if len(done) > KEEP else []:
        _tasks.pop(k, None)


def find(key: str) -> Optional[dict]:
    with _guard:
        t = next((t for t in reversed(_tasks.values()) if t["key"] == key and t["state"] in ACTIVE), None)
        return _public(t) if t else None


def stop(tid: str) -> Optional[dict]:
    """Ask a queued or running task to stop. None = no such task; a finished one is returned unchanged."""
    with _guard:
        t = _tasks.get(tid)
        if not t:
            return None
        if t["state"] in ACTIVE:
            cancel.stop(f"task:{tid}")
            t["message"] = "Stopping… (the call already in progress finishes first)"
        return _public(t)


def _acquire(lock) -> None:
    """Wait for a lock or a free slot, giving up at once if the task is stopped meanwhile."""
    while not lock.acquire(timeout=0.2):
        cancel.check()


def submit(kind: str, title: str, fn: Callable[[Callable[[str], None]], Optional[str]], *, key: str = "",
           locks: Iterable[str] = (), scope: Optional[str] = None, link: str = "", joins: Iterable[str] = (),
           quiet: bool = False, retry: Optional[dict] = None) -> dict:
    """Start `fn(say)` in the background and return the task at once.
    key   - identity: asking again while it's queued/running returns the same task (default: kind + scope);
    joins - other keys that already cover this work (e.g. an analysis is part of a running sync);
    locks - data it touches: tasks sharing a lock run one after the other;
    quiet - a routine check: forgotten when it finishes with nothing to report (fn returned None);
    retry - how to start it again (kept with the history, so a failed or interrupted task can be restarted even after
            the studio was restarted): {"type": "agent"|"story"|"sounds", ...}."""
    key = key or f"{kind}:{scope or 'all'}"
    with _guard:
        for k in (key, *joins):
            same = next((t for t in reversed(_tasks.values()) if t["key"] == k and t["state"] in ACTIVE), None)
            if same:
                return _public(same)
        t = {"id": uuid.uuid4().hex[:12], "kind": kind, "key": key, "title": title, "scope": scope, "link": link,
             "state": "queued", "message": "Waiting to start…", "created": time.time(), "started": None,
             "finished": None, "error": None, "result": None, "retry": retry, "_quiet": quiet}
        _tasks[t["id"]] = t
        _trim()
    _persist()
    from app.studio import tracking
    tracking.run(t["id"], "queued", kind=kind, name=title, scope=scope)
    ctx = contextvars.copy_context()           # keeps the caller's channel/YouTube account scope
    names = sorted(set(n for n in locks if n))

    token = (f"task:{t['id']}", cancel.epoch(f"task:{t['id']}"))

    def say(msg: str) -> None:
        cancel.check()                          # a checkpoint: stop here if the creator pressed Stop
        t["message"] = str(msg)[:300]

    def run_it():
        cancel.token.set(token)                 # inside ctx: every AI call of this task checks it too
        with costs.job(f"task: {kind}"):
            return fn(say)

    def work():
        cancel.token.set(token)
        try:
            for n in names:                    # wait for any task using the same data
                lk = _lock(n)
                if not lk.acquire(blocking=False):
                    say("Queued - waiting for another task on the same data to finish…")
                    _acquire(lk)
                t.setdefault("_held", []).append(lk)
            _acquire(_slots)
            try:
                cancel.check()
                t.update(state="running", started=time.time(), message="Starting…")
                _persist()
                tracking.run(t["id"], "running", kind=kind)
                result = ctx.run(run_it)
            finally:
                _slots.release()
            t.update(state="done", finished=time.time(), result=(str(result)[:300] if result else None),
                     message=(str(result)[:300] if result else "Finished"))
            tracking.run(t["id"], "done", kind=kind, message=t["message"])
        except cancel.Stopped:
            t.update(state="stopped", finished=time.time(), message="Stopped by you - nothing more is spent")
            tracking.run(t["id"], "stopped", kind=kind, message=t["message"])
        except BudgetStop as e:
            t.update(state="stopped", finished=time.time(), message=str(e)[:300])
            tracking.run(t["id"], "stopped", kind=kind, message=t["message"])
        except Exception as e:  # noqa: BLE001 - a failed task is reported, never crashes the studio
            eid = logs.record(f"task.{kind}", e)
            t.update(state="error", finished=time.time(), error=f"{str(e)[:300]} (error {eid})", message="Failed")
            tracking.run(t["id"], "error", kind=kind, error=str(e), fp=tracking.failure("agent-task", e, agent=kind, step=kind))
            log.warning("task %s failed: %s", kind, str(e)[:200])
        finally:
            for lk in reversed(t.pop("_held", [])):
                lk.release()
            if t.get("_quiet") and t["state"] == "done" and not t.get("result"):
                with _guard:
                    _tasks.pop(t["id"], None)
            _persist()

    threading.Thread(target=work, daemon=True, name=f"task-{kind}").start()
    return _public(t)


def get(tid: str) -> Optional[dict]:
    with _guard:
        t = _tasks.get(tid)
        return _public(t) if t else None


def listing(scope: Optional[str] = "*", kinds: Optional[Iterable[str]] = None) -> List[dict]:
    """Newest first. scope '*' = every channel; kinds limits to those agents."""
    ks = set(kinds) if kinds else None
    with _guard:
        rows = [_public(t) for t in _tasks.values()
                if (scope == "*" or t["scope"] in (scope, None)) and (ks is None or t["kind"] in ks)]
    return sorted(rows, key=lambda t: (t["state"] not in ACTIVE, -(t["created"] or 0)))


def wait(tid: str, timeout: float = 30.0) -> Optional[dict]:
    """For tests and scripts: wait until a task finishes."""
    end = time.time() + timeout
    while time.time() < end:
        t = get(tid)
        if not t or t["state"] not in ACTIVE:
            return t
        time.sleep(0.02)
    return get(tid)
