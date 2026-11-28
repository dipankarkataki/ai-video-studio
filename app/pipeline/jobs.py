"""Background jobs for a project: one queue per project, progress, log, approvals and shared helpers."""
import contextvars
import math
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, Optional

from app.studio import channels
from app.studio import storage
from app.core import cancel, costs, logs
from app.core.errors import QuotaExhausted


_queues: Dict[str, ThreadPoolExecutor] = {}
_active: Dict[str, str] = {}   # slug → the step whose worker is running right now


def _queue(slug: str) -> ThreadPoolExecutor:
    if slug not in _queues:
        _queues[slug] = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"job-{slug}")
    return _queues[slug]


def _set_job(slug: str, **kw) -> None:
    def fn(d):
        job = d.setdefault("job", {})
        job.update(kw)
        job["updated_at"] = time.time()
    storage.update(slug, fn)


def shots_for(scene_seconds: float, settings: dict) -> tuple:
    """How many pictures a scene gets and each one's clip length. AI video: one clip per ≤8 s (the model's limit).
    Stills: one picture per ~STILL_SECONDS (the video's own choice), never held longer than the maximum - every
    picture drawn is one that is used, and none are drawn just to fill time."""
    from app.core.config import STILL_RANGE, STILL_SECONDS, STILLS_MODE, VEO_DURATIONS, VEO_MAX_SECONDS
    if STILLS_MODE:
        lo, hi = STILL_RANGE
        target = min(hi, max(lo, float(settings.get("still_seconds") or STILL_SECONDS)))
        n = max(1, round(scene_seconds / target), math.ceil(scene_seconds / hi))
        return n, round(scene_seconds / n, 1)
    n = max(1, math.ceil(scene_seconds / VEO_MAX_SECONDS))
    per = scene_seconds / n
    return n, next((x for x in VEO_DURATIONS if x >= per), VEO_MAX_SECONDS)


def _progress(slug: str, done: int, total: int, message: str) -> None:
    cancel.check()   # a checkpoint: stop here if the creator pressed Stop
    _set_job(slug, message=message, done=done, total=total)


def _log(slug: str, event: str) -> None:
    storage.log(slug, event)


def _after_stop(d: dict) -> None:
    """Shots and tests left half-way are put back to 'not done', so Resume picks them up."""
    for s in storage.all_shots(d):
        for k in ("image_status", "clip_status"):
            if s.get(k) == "running":
                s[k] = "pending"
    for t in (d.get("test") or {}).values():
        if isinstance(t, dict) and t.get("status") == "running":
            t["status"] = "failed"
            t["error"] = "Stopped by you"


def submit(slug: str, name: str, fn: Callable[[], None]) -> None:
    storage.update(slug, lambda d: d.setdefault("queue", []).append(name))
    tok = (slug, cancel.epoch(slug))   # stopping the project before this job starts cancels it too

    def wrapper():
        costs.project.set(slug)  # spend made by this job is recorded against this project
        costs.step.set(name)
        if cancel.stale(tok):
            return                # stopped while it was waiting in the queue
        cancel.token.set(tok)

        def start(d):
            q = d.get("queue", [])
            if name in q:
                q.remove(name)
        storage.update(slug, start)
        _active[slug] = name
        _set_job(slug, name=name, state="running", message="Starting…", done=0, total=0, error=None, warnings=None)
        try:
            fn()
            cancel.check()        # stopped during the last call: report it as stopped, not finished
            _set_job(slug, state="done", message="Finished")
        except cancel.Stopped:
            storage.update(slug, _after_stop)
            _set_job(slug, state="stopped", message="Stopped by you. Finished work is kept - Resume continues from here.",
                     error=None)
            _log(slug, f"STOPPED by the creator during '{name}'. Nothing more is spent until Resume.")
        except QuotaExhausted as e:
            _set_job(slug, state="paused", message=f"{e} - paused here. Click Resume when quota is available.",
                     error=None)
            _log(slug, f"PAUSED during '{name}': {e.provider} quota/rate limit. No other provider can produce "
                       f"this output at the same quality, so no substitution was made.")
        except Exception as e:  # noqa: BLE001
            eid = logs.record(f"job.{name}", e)  # full traceback → logs/app.log only
            _set_job(slug, state="error", message=f"{str(e)[:600]} (error {eid})", error=eid)
            _log(slug, f"FAILED during '{name}': {str(e)[:200]} (error {eid})")
        finally:
            _active.pop(slug, None)

    _queue(slug).submit(wrapper)


def stop(slug: str) -> dict:
    """Stop the running step and drop the queued ones. Safe to call when nothing runs."""
    d = storage.load(slug)
    job, queued = d.get("job") or {}, list(d.get("queue") or [])
    running = job.get("state") == "running"
    cancel.stop(slug)
    storage.update(slug, lambda x: x.__setitem__("queue", []))
    if running and slug in _active:
        _set_job(slug, message="Stopping… (the call already in progress finishes and is kept)")
    elif running:   # the record says running but no worker is alive (e.g. left over) - stopped at once
        storage.update(slug, _after_stop)
        _set_job(slug, state="stopped", message="Stopped by you. Resume continues from here.", error=None)
    elif queued:
        _set_job(slug, state="stopped", name=queued[0], message="Stopped by you before it started.", error=None)
    if running or queued:
        _log(slug, f"USER pressed Stop: {job.get('name') if running else ''}{' + queued: ' + ', '.join(queued) if queued else ''}")
    return {"stopped": running or bool(queued), "running": job.get("name") if running else None, "queued": queued}


def _channel_brief(d: dict) -> str:
    return channels.brief(channels.get((d.get("settings") or {}).get("channel_id")))


def _p(slug: str) -> Path:
    return storage.project_dir(slug)


def approve(slug: str, key: str, note: str = "") -> None:
    def fn(d):
        d.setdefault("approvals", {})[key] = {"status": "approved", "at": time.time(), "note": note}
        d.setdefault("log", []).append({"at": time.time(), "event": f"USER APPROVED: {key.replace('_', ' ')} {note}".strip()})
    storage.update(slug, fn)


def set_stage(slug: str, stage: str) -> None:
    storage.update(slug, lambda d: d.__setitem__("stage", stage))


def delete_rejected(slug: str, rel_path: Optional[str], what: str) -> None:
    """Delete a rejected file right away and record it."""
    if not rel_path:
        return
    f = _p(slug) / rel_path.split("?")[0]
    if f.exists():
        f.unlink()
        _log(slug, f"Rejected {what} deleted: {f.relative_to(_p(slug))}")


def _update_shot(slug: str, shot_id: str, **kw) -> None:
    def fn(d):
        storage.find_shot(d, shot_id).update(kw)
    storage.update(slug, fn)


def _parallel(slug: str, ids: List[str], fn, workers: int, label: str, status_key: str) -> None:
    total, done, errors, quota, stopped = len(ids), 0, [], None, None
    _progress(slug, 0, total, f"{label}: 0/{total}")
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(contextvars.copy_context().run, fn, slug, sid): sid for sid in ids}
        for fut in futures:
            sid = futures[fut]
            try:
                fut.result()
            except cancel.Stopped as e:   # not a failure: the shot goes back to 'not done'
                stopped = e
                _update_shot(slug, sid, **{status_key: "pending"})
                continue
            except Exception as e:  # noqa: BLE001 - one failed shot must not kill the rest
                logs.record("shot", e)
                errors.append(sid)
                if isinstance(e, QuotaExhausted):
                    quota = e
                _update_shot(slug, sid, **{status_key: "failed", "error": str(e)[:400]})
            done += 1
            if not stopped:
                _progress(slug, done, total, f"{label}: {done}/{total}")
    if stopped:
        raise stopped
    if quota:
        raise quota
    if errors:
        _set_job(slug, warnings=f"{len(errors)} failed: {', '.join(errors)} - use Retry on those shots")
