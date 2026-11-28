"""Background jobs for a project: one queue per project, progress, log, approvals and shared helpers."""
import contextvars
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, Optional

from app.studio import channels
from app.studio import storage
from app.core import costs, logs
from app.core.errors import QuotaExhausted


_queues: Dict[str, ThreadPoolExecutor] = {}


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


def _progress(slug: str, done: int, total: int, message: str) -> None:
    _set_job(slug, message=message, done=done, total=total)


def _log(slug: str, event: str) -> None:
    storage.log(slug, event)


def submit(slug: str, name: str, fn: Callable[[], None]) -> None:
    storage.update(slug, lambda d: d.setdefault("queue", []).append(name))

    def wrapper():
        costs.project.set(slug)  # spend made by this job is recorded against this project
        costs.step.set(name)

        def start(d):
            q = d.get("queue", [])
            if name in q:
                q.remove(name)
        storage.update(slug, start)
        _set_job(slug, name=name, state="running", message="Starting…", done=0, total=0, error=None, warnings=None)
        try:
            fn()
            _set_job(slug, state="done", message="Finished")
        except QuotaExhausted as e:
            _set_job(slug, state="paused", message=f"{e} - paused here. Click Resume when quota is available.",
                     error=None)
            _log(slug, f"PAUSED during '{name}': {e.provider} quota/rate limit. No other provider can produce "
                       f"this output at the same quality, so no substitution was made.")
        except Exception as e:  # noqa: BLE001
            eid = logs.record(f"job.{name}", e)  # full traceback → logs/app.log only
            _set_job(slug, state="error", message=f"{str(e)[:600]} (error {eid})", error=eid)
            _log(slug, f"FAILED during '{name}': {str(e)[:200]} (error {eid})")

    _queue(slug).submit(wrapper)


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
    total, done, errors, quota = len(ids), 0, [], None
    _progress(slug, 0, total, f"{label}: 0/{total}")
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(contextvars.copy_context().run, fn, slug, sid): sid for sid in ids}
        for fut in futures:
            sid = futures[fut]
            try:
                fut.result()
            except Exception as e:  # noqa: BLE001 - one failed shot must not kill the rest
                logs.record("shot", e)
                errors.append(sid)
                if isinstance(e, QuotaExhausted):
                    quota = e
                _update_shot(slug, sid, **{status_key: "failed", "error": str(e)[:400]})
            done += 1
            _progress(slug, done, total, f"{label}: {done}/{total}")
    if quota:
        raise quota
    if errors:
        _set_job(slug, warnings=f"{len(errors)} failed: {', '.join(errors)} - use Retry on those shots")
