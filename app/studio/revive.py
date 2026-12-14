"""Pick up work that was cut off - the Mac slept, the network dropped or the studio restarted - and act on a plain
"continue" / "wake up" in a chat.

Only work marked `interrupted` is resumed by itself: never a step the creator stopped, a quota pause, a budget stop
or an ordinary failure. At most MAX_TRIES times for the same step or request, so a step that keeps dying cannot keep
spending, and not at all once the monthly budget is used up. Switch: Settings → "Resume interrupted work by itself".
"""
import re
import threading
import time
from contextlib import contextmanager
from typing import List, Optional

from app.core import costs, logs
from app.studio import prefs, storage

log = logs.get("revive")

MAX_TRIES = 2
MAX_AGE = 24 * 3600          # older interrupted work waits for the creator
SETTLE = 30                  # seconds after a start or a wake before resuming: the network needs a moment
TICK, SLEPT = 20, 90         # the watcher's pace; a gap this long between two ticks means the computer slept

RESUME_WORDS = re.compile(r"^\W*(please\s+)?(continue|resume|wake\s*up|wakeup|carry\s+on|go\s+on|start\s+again|"
                          r"जारी\s*(रखो|रखें)|चालू\s*करो|chalu\s*karo|jari\s*rakho|jaari\s*rakho)"
                          r"(\s+(it|this|that|now|please|the\s+(work|task|process|video|research)|bhim))*\W*$", re.I)

# steps that can be started again from their checkpoint without throwing anything away
# never "test video" or "videos": paid AI video starts only when the creator asks for it
SAFE_STEPS = ("research", "script", "voice", "test image", "images", "assemble", "finalize")

CONTINUE_MESSAGE = ("⏯ Resumed automatically after an interruption: continue my last request from where it stopped. "
                    "Use the files already saved in this chat and do not repeat finished work.")


def _fresh(at: Optional[float]) -> bool:
    return bool(at) and time.time() - at < MAX_AGE


def _allowed() -> bool:
    if not prefs.value("AUTO_RESUME"):
        return False
    budget = prefs.budget()
    return not (budget and costs.month_total() >= budget)


def _safe_to_redo(d: dict) -> bool:
    step, stage = (d.get("job") or {}).get("name"), d.get("stage")
    if step not in SAFE_STEPS:
        return False
    # an interrupted *revision* would be redone without the creator's feedback, replacing what is there
    return not (stage == "script" and d.get("script") or stage == "research" and (d.get("research") or {}).get("facts"))


@contextmanager
def _by_itself():
    """Everything started inside is marked as the studio's own doing, so it can't start paid video."""
    token = costs.automatic.set(True)
    try:
        yield
    finally:
        costs.automatic.reset(token)


def videos() -> List[str]:
    from app import pipeline
    from app.pipeline import jobs
    done = []
    for p in storage.list_projects():
        slug = p["slug"]
        try:
            d = storage.load(slug)
            job = d.get("job") or {}
            cut = job.get("state") == "error" and job.get("interrupted") and _fresh(job.get("updated_at"))
            waiting = [] if d.get("queue_paused") else [
                e for e in d.get("saved_queue") or [] if e.get("state") in ("queued", "held") and _fresh(e.get("at"))]
            if waiting and not jobs.busy(slug) and not cut:
                with _by_itself():
                    if jobs.requeue(slug):
                        done.append(slug)
                continue
            if not cut:
                continue
            tried = d.get("revived") or {}
            n = tried.get("n", 0) if tried.get("step") == job.get("name") else 0
            if jobs.busy(slug):
                continue
            if n >= MAX_TRIES or not _safe_to_redo(d):
                if waiting:                     # the cut step needs you; what was waiting behind it still runs
                    with _by_itself():
                        if jobs.requeue(slug):
                            done.append(slug)
                continue
            storage.update(slug, lambda x: x.__setitem__("revived", {"step": job.get("name"), "n": n + 1}))
            storage.log(slug, f"Resuming '{job.get('name')}' by itself after an interruption (try {n + 1} of {MAX_TRIES})")
            behind = {e["id"] for e in waiting}       # noted first: the resumed step is waiting too until it starts
            with _by_itself():
                pipeline.resume(slug)                  # the cut step first, from its checkpoint…
                if behind:
                    jobs.requeue(slug, behind)         # …then what was waiting behind it
            done.append(slug)
        except Exception as e:  # noqa: BLE001 - one video must not stop the others
            log.warning("[%s] could not resume: %s", slug, e)
    return done


def chats() -> List[str]:
    from app.bhim import orchestrator, store
    done = []
    for s in store.list_sessions():
        sid = s["id"]
        try:
            d = store.load(sid)
            turn = d.get("turn") or {}
            if not (turn.get("state") == "error" and turn.get("interrupted") and _fresh(turn.get("at"))):
                continue
            n = d.get("revived", 0)
            if n >= MAX_TRIES:
                continue
            store.update(sid, lambda x: x.__setitem__("revived", n + 1))
            with _by_itself():
                orchestrator.post_message(sid, CONTINUE_MESSAGE, [], auto=True)
            done.append(sid)
        except Exception as e:  # noqa: BLE001
            log.warning("[chat %s] could not resume: %s", sid, e)
    return done


def run(reason: str) -> None:
    if not _allowed():
        return
    done = videos() + chats()
    if done:
        log.info("resumed after %s: %s", reason, ", ".join(done))


def start() -> None:
    """Resume what a restart cut off, then watch for the computer waking up."""
    def loop():
        time.sleep(SETTLE)
        reason, seen = "a restart", time.time()
        while True:
            try:
                if reason:
                    run(reason)
            except Exception as e:  # noqa: BLE001 - the watcher must keep going
                log.warning("resume check failed: %s", e)
            seen = time.time()
            time.sleep(TICK)
            if time.time() - seen > SLEPT:
                time.sleep(SETTLE)
                reason = "sleep"
            else:
                reason = "a dropped connection"      # work that failed on the network is picked up too
    threading.Thread(target=loop, daemon=True, name="revive").start()
