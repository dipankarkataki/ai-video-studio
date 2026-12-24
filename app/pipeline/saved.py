"""The queue, saved in each video's project.json so a restart does not lose it (PE4.1).

saved_queue: [{id, name, op, args, kwargs, priority, attempts, after, state, at}]. A step is saved as its operation and
arguments, not as code. `after` is the step it waits for (a video's steps run one at a time). An entry is removed when
its step ends in any way. After a restart, `revive` queues the ones that never started, once; the one that was cut off
is picked up from its checkpoint as before. Stop empties the queue: stopped stays stopped.
"""
import importlib
import time
import uuid
from typing import List, Optional

from app.studio import storage

# Only studio steps may be rebuilt. The upload wrapper rechecks the approved destination and release state.
MODULES = ("app.pipeline", "app.pipeline.shorts", "app.studio.series", "app.studio.speech_check",
           "app.api.autopilot")
UPLOAD = "app.studio.uploader:run_upload"


class Call:
    """A step as data: "module:function" and its arguments. Calling it looks the function up and runs it."""

    def __init__(self, op: str, *args, **kwargs):
        if ":" not in op:
            op = f"app.pipeline:{op}"
        module, _, name = op.partition(":")
        if op != UPLOAD and (module not in MODULES or not name.isidentifier() or name.startswith("_")):
            raise ValueError(f"Not a step that can be queued: {op}")
        self.op, self.args, self.kwargs = op, list(args), dict(kwargs)

    def __call__(self):
        module, _, name = self.op.partition(":")
        return getattr(importlib.import_module(module), name)(*self.args, **self.kwargs)

    def same(self, entry: dict) -> bool:
        return entry.get("op") == self.op and entry.get("args") == self.args and entry.get("kwargs") == self.kwargs


def entries(slug: str) -> List[dict]:
    return storage.load(slug).get("saved_queue") or []


def add(slug: str, name: str, fn, priority: int, *, unattended: bool = False,
        own_accord: bool = False) -> str:
    call = fn if isinstance(fn, Call) else None
    entry = {"id": uuid.uuid4().hex[:12], "name": name, "op": call.op if call else None,
             "args": call.args if call else [], "kwargs": call.kwargs if call else {}, "priority": priority,
             "attempts": 0, "state": "queued", "at": time.time(), "unattended": unattended, "own_accord": own_accord}

    def put(d):
        rows = d.setdefault("saved_queue", [])
        entry["after"] = rows[-1]["id"] if rows else None
        rows.append(entry)
    storage.update(slug, put)
    return entry["id"]


def started(slug: str, entry_id: str) -> None:
    def fn(d):
        for e in d.get("saved_queue") or []:
            if e["id"] == entry_id:
                e.update(state="running", attempts=e.get("attempts", 0) + 1)
    storage.update(slug, fn)


def finished(slug: str, entry_id: str) -> None:
    def fn(d):
        d["saved_queue"] = [e for e in d.get("saved_queue") or [] if e["id"] != entry_id]
    storage.update(slug, fn)


WAITING = ("queued", "held")          # held: its turn came while the queue was paused


def has(slug: str, entry_id: str) -> bool:
    return any(e["id"] == entry_id for e in entries(slug))


def duplicate(slug: str, call: Call) -> Optional[dict]:
    """An identical step already waiting or running."""
    return next((e for e in entries(slug) if call.same(e)), None)


def hold(slug: str, entry_id: str) -> None:
    def fn(d):
        for e in d.get("saved_queue") or []:
            if e["id"] == entry_id:
                e["state"] = "held"
    storage.update(slug, fn)


def cancel(slug: str, entry_id: str) -> Optional[dict]:
    """Take one waiting step out. None if it is not there or has already started."""
    gone: List[dict] = []

    def fn(d):
        rows = d.get("saved_queue") or []
        gone.extend(e for e in rows if e["id"] == entry_id and e["state"] in WAITING)
        d["saved_queue"] = [e for e in rows if e not in gone]
    storage.update(slug, fn)
    return gone[0] if gone else None


def take_waiting(slug: str, only: Optional[set] = None) -> List[dict]:
    """The steps that never started, removed from the saved queue for the caller to queue again (once).
    `only`: just these entries - not one queued a moment ago, which has not started either."""
    taken: List[dict] = []

    def fn(d):
        rows = d.get("saved_queue") or []
        taken.extend(e for e in rows if e["state"] in WAITING and (only is None or e["id"] in only))
        d["saved_queue"] = [e for e in rows if e not in taken]
    storage.update(slug, fn)
    return sorted(taken, key=lambda e: (e.get("priority", 0), e["at"]))


def rebuild(entry: dict) -> Optional[Call]:
    """The entry's step, or None if it was not saved in a form that can be run again."""
    if not entry.get("op"):
        return None
    try:
        return Call(entry["op"], *entry.get("args") or [], **entry.get("kwargs") or {})
    except (ValueError, TypeError):
        return None
