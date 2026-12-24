"""Background jobs for a project: one queue per project, progress, log, approvals and shared helpers."""
import contextvars
import math
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.core.executors import KeyedSerialExecutor
from typing import Callable, Dict, List, Optional

from app.studio import channels
from app.media import frame
from app.pipeline import saved
from app.studio import assets, storage
from app.core import cancel, costs, language, logs
from app.core.errors import BudgetStop, QuotaExhausted, NeedsYou


VIDEOS_AT_ONCE = 8   # videos worked on at the same time (a long economy-batch wait holds one slot)
QUEUE = KeyedSerialExecutor(VIDEOS_AT_ONCE, "video-job")   # one video's steps in order; videos side by side
BY = contextvars.ContextVar("approved_by", default="")   # "autopilot" while it takes a step
AFTER_STEP: List[Callable[[str], None]] = []            # called when a step finished well (Autopilot)
_active: Dict[str, str] = {}   # slug → the step whose worker is running right now


def _set_job(slug: str, **kw) -> None:
    def fn(d):
        job = d.setdefault("job", {})
        job.update(kw)
        job["updated_at"] = time.time()
    storage.update(slug, fn)


OPENING_WINDOW = 30.0     # seconds: where most viewers decide to stay or leave


def opening_seconds(settings: dict) -> float:
    """Seconds per picture in the story's first 30 s (the video's snapshot, else the current setting; 0 = off)."""
    from app.studio import prefs
    snap = settings.get("studio") or {}
    v = snap.get("OPENING_PICTURE_SECONDS", prefs.value("OPENING_PICTURE_SECONDS"))
    return float(v or 0)


def shots_for(scene_seconds: float, settings: dict, start: float = 0.0) -> tuple:
    """How many pictures a scene gets and each one's clip length. AI video: one clip per ≤8 s (the model's limit).
    Stills: one picture per ~STILL_SECONDS (the video's own choice), never held longer than the maximum - every
    picture drawn is one that is used, and none are drawn just to fill time. `start` = where the scene begins in
    the story: the part inside the first 30 s gets a new picture every OPENING_PICTURE_SECONDS (retention)."""
    from app.core.config import STILL_RANGE, STILL_SECONDS, STILLS_MODE, VEO_DURATIONS, VEO_MAX_SECONDS
    if STILLS_MODE:
        lo, hi = STILL_RANGE
        target = min(hi, max(lo, float(settings.get("still_seconds") or STILL_SECONDS)))
        op = opening_seconds(settings)
        early = max(0.0, min(scene_seconds, OPENING_WINDOW - start)) if op > 0 else 0.0
        n_early = math.ceil(early / op - 0.25) if early > 0 else 0       # 4.5 s pictures; a short remainder joins
        rest = scene_seconds - early
        n_rest = max(round(rest / target), math.ceil(rest / hi)) if rest > 1 else 0
        n = max(1, n_early + n_rest)
        return n, round(scene_seconds / n, 1)
    n = max(1, math.ceil(scene_seconds / VEO_MAX_SECONDS))
    per = scene_seconds / n
    return n, next((x for x in VEO_DURATIONS if x >= per), VEO_MAX_SECONDS)


def _progress(slug: str, done: int, total: int, message: str) -> None:
    cancel.check()   # a checkpoint: stop here if the creator pressed Stop
    _set_job(slug, message=message, done=done, total=total)


def _log(slug: str, event: str) -> None:
    storage.log(slug, event)


def _after_stop(d: dict, why: str = "Stopped by you") -> None:
    """Shots and tests left half-way are put back to 'not done', so Resume picks them up."""
    for s in storage.all_shots(d):
        for k in ("image_status", "clip_status"):
            if s.get(k) == "running":
                s[k] = "pending"
        t = s.get("talk") or {}
        if t.get("status") == "running":          # never bought again by itself: what was there before stays
            s["talk"] = t.get("before") or {"status": "failed", "error": why}
    if (d.get("narrator") or {}).get("running"):     # clips already made stay; the rest wait for your click
        d["narrator"]["running"] = False
    for t in (d.get("test") or {}).values():
        if isinstance(t, dict) and t.get("status") == "running":
            t["status"] = "failed"
            t["error"] = why


def submit(slug: str, name: str, fn: Callable[[], None]) -> bool:
    """Queue a step. False: the very same step is already waiting or running, so it is not queued twice."""
    if isinstance(fn, saved.Call):
        same = saved.duplicate(slug, fn)
        if same and busy(slug):
            storage.log(slug, f"'{name}' is already waiting or running - not queued a second time")
            return False
        if same:                                  # left over from before a restart: this request replaces it
            saved.cancel(slug, same["id"])
    storage.update(slug, lambda d: d.setdefault("queue", []).append(name))
    automatic = costs.automatic.get() or costs.own_accord.get() or BY.get() == "autopilot"
    unattended = costs.autonomy_spend.get() or bool(automatic and storage.load(slug).get("autonomy_job"))
    entry = saved.add(slug, name, fn, priority=1 if automatic or BY.get() else 0, unattended=unattended,
                      own_accord=automatic)
    import uuid

    from app.studio import tracking
    run_id = "v" + uuid.uuid4().hex[:11]
    tracking.run(run_id, "queued", source="video-step", kind=name, name=f"{name} · {slug[:40]}", project=slug)
    tok = (slug, cancel.epoch(slug))   # stopping the project before this job starts cancels it too

    held: list = []

    def wrapper():
        try:
            _run()
        except Exception:  # noqa: BLE001
            if not _gone(slug):
                raise
            # the project was removed while this step ran: any error from here on (a missing file, ffmpeg's
            # missing input, the next save) is a result of the removal, not a failure - the step just ends
            logs.get(f"job.{name}").info("[%s] project removed while '%s' was running - step ended", slug, name)
        finally:
            _active.pop(slug, None)
            if not _gone(slug) and not held:
                saved.finished(slug, entry)          # ended, however it ended (a kill never gets here)

    def _run():
        costs.project.set(slug)  # spend made by this job is recorded against this project
        costs.step.set(name)
        if cancel.stale(tok) or _gone(slug) or not saved.has(slug, entry):
            return                # stopped, removed or cancelled while it was waiting in the queue
        if storage.load(slug).get("queue_paused"):       # kept, and queued again when you continue
            held.append(True)
            saved.hold(slug, entry)
            _unlist(slug, name)
            return
        cancel.token.set(tok)
        BY.set("")

        before = storage.load(slug).get("job") or {}
        # a step the studio resumes by itself keeps what it had already spent: no fresh job allowance
        again = costs.automatic.get() and before.get("name") == name and before.get("spend_id")
        with costs.job(name, before["spend_id"] if again else "", seed=bool(again)) as spend:
            def start(d):          # one write: a project never looks idle between leaving the queue and running
                q = d.get("queue", [])
                if name in q:
                    q.remove(name)
                d.setdefault("job", {}).update(name=name, state="running", message="Starting…", done=0, total=0,
                                               error=None, warnings=None, interrupted=False, spend_id=spend.id, retry=None, waits=None,
                                               updated_at=time.time())
            _active[slug] = name
            storage.update(slug, start)
            saved.started(slug, entry)
            token, own = costs.autonomy_spend.set(unattended), costs.own_accord.set(automatic)
            try:
                _step()
            finally:
                costs.autonomy_spend.reset(token)
                costs.own_accord.reset(own)

    def _step():
        tracking.run(run_id, "running", source="video-step", kind=name, project=slug)
        try:
            d_ = storage.load(slug)
            if unattended and name != "upload":
                from app.studio.autonomy import require_enabled
                require_enabled()
            with frame.use(frame.of(d_)), language.using(language.of_settings(d_.get("settings"))):   # EN: its language
                fn()
            cancel.check()        # stopped during the last call: report it as stopped, not finished
            _set_job(slug, state="done", message="Finished")
            saved.finished(slug, entry)          # before the follow-ups, which may rightly queue the same step again
            tracking.run(run_id, "done", source="video-step", kind=name, project=slug)
            _active.pop(slug, None)
            for hook in AFTER_STEP:
                hook(slug)
        except cancel.Stopped:
            tracking.run(run_id, "stopped", source="video-step", kind=name, project=slug, message="Stopped by you")
            storage.update(slug, _after_stop)
            _set_job(slug, state="stopped", message="Stopped by you. Finished work is kept - Resume continues from here.",
                     error=None)
            _log(slug, f"STOPPED by the creator during '{name}'. Nothing more is spent until Resume.")
        except BudgetStop as e:
            tracking.run(run_id, "stopped", source="video-step", kind=name, project=slug, message=f"Paused: {e}")
            why = str(e)
            storage.update(slug, lambda d: _after_stop(d, why))
            again = ({"op": fn.op, "args": fn.args, "kwargs": fn.kwargs}
                     if e.scope == "approval" and isinstance(fn, saved.Call) else None)
            _set_job(slug, state="paused", interrupted=False, error=None, retry=again, waits=getattr(e, "wait", None),
                     message=f"{e} Finished work is kept - Resume continues from here.")
            _log(slug, f"PAUSED during '{name}' by the spending limit. {e}")
        except NeedsYou as e:
            tracking.run(run_id, "stopped", source="video-step", kind=name, project=slug, message=f"Paused: {e}")
            why = str(e)
            storage.update(slug, lambda d: _after_stop(d, why))
            _set_job(slug, state="paused", interrupted=False, error=None, message=why)
            _log(slug, f"PAUSED during '{name}', waiting for you. {why}")
        except QuotaExhausted as e:
            tracking.run(run_id, "stopped", source="video-step", kind=name, project=slug, message=f"Paused: {e}")
            _set_job(slug, state="paused", message=f"{e} - paused here. Click Resume when quota is available.",
                     error=None)
            _log(slug, f"PAUSED during '{name}': {e.provider} quota/rate limit. No other provider can produce "
                       f"this output at the same quality, so no substitution was made.")
        except Exception as e:  # noqa: BLE001
            if _gone(slug):
                raise             # the project was removed: handled in wrapper, not recorded as a failure
            eid = logs.record(f"job.{name}", e)  # full traceback → logs/app.log only
            tracking.run(run_id, "error", source="video-step", kind=name, project=slug, error=str(e),
                         fp=tracking.failure("step", e, agent=name, step=name, project=slug))
            from app.ai.gemini import _transient
            _set_job(slug, state="error", message=f"{str(e)[:600]} (error {eid})", error=eid, interrupted=_transient(e))
            _log(slug, f"FAILED during '{name}': {str(e)[:200]} (error {eid})")

    QUEUE.submit(slug, wrapper)
    return True


def _unlist(slug: str, name: str) -> None:
    def fn(d):
        rows = d.get("queue") or []
        if name in rows:
            rows.remove(name)
    storage.update(slug, fn)


def pause_queue(slug: str) -> None:
    """The running step finishes; what waits behind it is held until you continue."""
    storage.update(slug, lambda d: d.__setitem__("queue_paused", True))
    _log(slug, "Queue paused")


def continue_queue(slug: str) -> List[str]:
    storage.update(slug, lambda d: d.__setitem__("queue_paused", False))
    _log(slug, "Queue continued")
    return [] if busy(slug) else requeue(slug)          # still busy: nothing was held yet, it runs in its turn


def cancel_queued(slug: str, entry_id: str) -> bool:
    """Take one waiting step out of the queue. The running step is stopped with Stop, not here."""
    got = saved.cancel(slug, entry_id)
    if got:
        _unlist(slug, got["name"])
        _log(slug, f"You removed '{got['name']}' from the queue")
    return bool(got)


def retry_paused(slug: str) -> Optional[str]:
    """Queue the very step that waited for your approval once more (not the stage's first step). None if there is none."""
    job = storage.load(slug).get("job") or {}
    if job.get("state") != "paused" or not job.get("retry") or busy(slug):
        return None
    call = saved.rebuild(job["retry"])
    return job["name"] if call and submit(slug, job["name"], call) else None


def queue_of(slug: str) -> dict:
    d = storage.load(slug)
    return {"paused": bool(d.get("queue_paused")),
            "steps": [{k: e.get(k) for k in ("id", "name", "state", "attempts", "priority", "at")} for e in d.get("saved_queue") or []]}


def requeue(slug: str, only: Optional[set] = None) -> List[str]:
    """After a restart: queue the saved steps that never started. Each is taken out of the saved queue first, so it
    runs once. A step that could not be saved as data is dropped, and said so."""
    done = []
    for e in saved.take_waiting(slug, only):
        call = saved.rebuild(e)
        if not call:
            storage.log(slug, f"'{e['name']}' was waiting when the studio stopped and is not repeated by itself")
            continue
        if not _still_needed(slug, call):
            storage.log(slug, f"'{e['name']}' has nothing left to do - its work is already there")
            continue
        # A step saved before the origin flag existed: an automatic step on a commissioned video stays unattended.
        unattended = e["unattended"] if "unattended" in e else bool(e.get("priority") and storage.load(slug).get("autonomy_job"))
        token = costs.autonomy_spend.set(bool(unattended))
        own = costs.own_accord.set(e.get("own_accord", bool(e.get("priority"))))
        try:
            submit(slug, e["name"], call)
        finally:
            costs.autonomy_spend.reset(token)
            costs.own_accord.reset(own)
        done.append(e["name"])
    if done:
        storage.log(slug, f"Queued again after the restart: {', '.join(done)}")
    return done


DRAWING = {"app.pipeline:generate_images": "image_status", "app.pipeline:generate_clips": "clip_status"}


def _still_needed(slug: str, call) -> bool:
    """A picture or clip step that waited is narrowed to the shots still missing: finished ones are never paid again."""
    key = DRAWING.get(call.op)
    if not key or len(call.args) < 2:
        return True
    missing = {s["id"] for s in storage.all_shots(storage.load(slug)) if s.get(key) != "done"}
    call.args[1] = [i for i in call.args[1] if i in missing]
    return bool(call.args[1])


def _gone(slug: str) -> bool:
    """The project no longer exists (deleted, or its folder removed) - a running step has nothing left to update."""
    return not (storage.project_dir(slug) / "project.json").exists()


def busy(slug: str) -> bool:
    """A step for this project is queued or running in this process (the live truth, not the saved record)."""
    return QUEUE.busy(slug)


def stop(slug: str) -> dict:
    """Stop the running step and drop the queued ones. Safe to call when nothing runs."""
    d = storage.load(slug)
    job, queued = d.get("job") or {}, list(d.get("queue") or [])
    running = job.get("state") == "running"
    cancel.stop(slug)
    storage.update(slug, lambda x: x.update(queue=[], saved_queue=[], queue_paused=False))      # stopped stays stopped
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


def _channel_brief(d: dict, purpose: str = "") -> str:
    """Everything an AI step should know about who this video is for (app/intelligence/context.py)."""
    from app.intelligence import context
    from app.studio import cinema, microdrama
    brief = context.for_step(d, purpose)
    brief = brief + "\n\n" + frame.SCRIPT_NOTE if frame.of(d) == frame.VERTICAL else brief
    return "\n\n".join(x for x in (brief, cinema.notes(d), microdrama.writer_note(d)) if x)


def _attention_line(d: dict) -> str:
    from app.intelligence import context
    return context.attention_line(d)


def _safety_gate(slug: str) -> None:
    """Never make a forbidden topic. The plan's own verdict is used; a plan made before verdicts existed gets one
    fast check (the only extra call - compliance can't be skipped)."""
    from app.studio import policy
    d = storage.load(slug)
    b = d.get("brief") or {}
    if not b.get("safety"):
        try:
            b["safety"] = policy.check(d.get("topic", ""), (d.get("settings") or {}).get("notes", ""))
        except cancel.Stopped:
            raise
        except Exception as e:  # noqa: BLE001 - can't check now: don't block, the writer still has the hard rule
            _log(slug, f"Safety check skipped: {str(e)[:120]}")
            return
        storage.update(slug, lambda x: x.setdefault("brief", {}).__setitem__("safety", b["safety"]))
    reasons = policy.refused(b["safety"])
    if reasons:
        _log(slug, "REFUSED by the content rules: " + "; ".join(reasons))
        raise RuntimeError("This topic can't be made under the studio's content rules (Indian law and YouTube's "
                           "guidelines): " + "; ".join(reasons) + ". Try a different topic or a fictional version.")
    if b["safety"].get("verdict") == "adjust" and b["safety"].get("how_to_make_safe"):
        storage.update(slug, lambda x: x["settings"].__setitem__("notes", (
            x["settings"].get("notes", "") + "\n\nSAFETY (follow it): " + b["safety"]["how_to_make_safe"]).strip()))


def ensure_brief(slug: str) -> None:
    """The Strategist's plan for this video, made once before research/script (a part uses its long video's)."""
    d = storage.load(slug)
    if d.get("brief"):
        _safety_gate(slug)
        return
    from app.ai import strategist
    main = (d.get("part_of") or {}).get("id")
    if main and storage.project_dir(main).exists() and storage.load(main).get("brief"):
        storage.update(slug, lambda x: x.__setitem__("brief", storage.load(main)["brief"]))
        return
    _progress(slug, 0, 1, "BHIM is studying the idea: viewer, promise, hook, structure…")
    own = _p(slug) / "script" / "source-script.md"
    try:
        b = strategist.plan(d["topic"], d["settings"].get("duration_min"), d["settings"].get("genre", ""),
                            d["settings"].get("notes", ""),
                            channels.brief(channels.get(d["settings"].get("channel_id"))) + "\n\n" + _attention_line(d),
                            own.read_text(encoding="utf-8") if own.exists() else "")
    except cancel.Stopped:
        raise
    except Exception as e:  # noqa: BLE001 - the plan helps; it never blocks the video
        _log(slug, f"Content plan skipped: {str(e)[:150]}")
        return
    storage.update(slug, lambda x: x.__setitem__("brief", b))
    _safety_gate(slug)
    _log(slug, f"Content plan: promise '{b.get('promise', '')[:120]}' · hook: {b['hooks'][b['best_hook']]['type'] if b.get('hooks') else '-'}")


def _p(slug: str) -> Path:
    return storage.project_dir(slug)


def approve(slug: str, key: str, note: str = "") -> None:
    def fn(d):
        auto = BY.get() == "autopilot"
        d.setdefault("approvals", {})[key] = {"status": "approved", "at": time.time(), "note": note,
                                              **({"by": "autopilot"} if auto else {})}
        d.setdefault("log", []).append({"at": time.time(), "event": f"{approver()} APPROVED: {key.replace('_', ' ')} {note}".strip()})
    storage.update(slug, fn)
    assets.approved(slug, key, by=approver())
    _note_step(slug, key)


def _note_step(slug: str, key: str) -> None:
    from app.studio import takes
    try:
        takes.note_step(slug, key, by=approver())
    except Exception as e:  # noqa: BLE001 - an approval never fails over its bookkeeping
        logs.record("assets", e)


def approver() -> str:
    """Who is approving, for the project log."""
    return "AUTOPILOT" if BY.get() == "autopilot" else "USER"


def set_stage(slug: str, stage: str) -> None:
    storage.update(slug, lambda d: d.__setitem__("stage", stage))


def delete_rejected(slug: str, rel_path: Optional[str], what: str) -> Optional[str]:
    """Take a rejected file out of use and record it. Nothing is lost: it is preserved under takes/ first. Video clips
    are moved to video/kept (in every video mode), and the new place is returned."""
    if not rel_path:
        return None
    assets.require_unlocked(slug, [rel_path], what)
    f = _p(slug) / rel_path.split("?")[0]
    if not f.exists():
        return None
    assets.rejected(f, by=f"{approver()}: {what}")
    if _is_clip(slug, f):
        kept = _kept_name(f)
        f.replace(kept)
        assets.became(f, kept)
        _log(slug, f"Rejected {what} kept: {kept.relative_to(_p(slug))}")
        return str(kept.relative_to(_p(slug)))
    kept = assets.keep(f)
    assets.discard(f)
    _log(slug, f"Rejected {what} removed from use" + (f", kept: {kept}" if kept else ""))
    return None


def keep_clip(slug: str, path: Path) -> None:
    """A copy of a clip that is about to be written over."""
    if path.exists() and _is_clip(slug, path):
        kept = _kept_name(path)
        shutil.copy2(path, kept)
        assets.copied(path, kept)          # so its record still finds it after it is made over
        _log(slug, f"Earlier clip kept: {kept.relative_to(_p(slug))}")


def _is_clip(slug: str, f: Path) -> bool:
    return f.suffix.lower() == ".mp4" and f.parent == _p(slug) / "video"


def _kept_name(f: Path) -> Path:
    folder = f.parent / "kept"
    folder.mkdir(exist_ok=True)
    n, stamp = 1, time.strftime("%Y%m%d-%H%M%S")
    while (folder / f"{f.stem}-{stamp}-{n}{f.suffix}").exists():
        n += 1
    return folder / f"{f.stem}-{stamp}-{n}{f.suffix}"


def _update_shot(slug: str, shot_id: str, **kw) -> None:
    def fn(d):
        sh = storage.find_shot(d, shot_id)
        sh.update(kw)
        if "motion_prompt_en" in kw and "camera" not in kw:
            sh["camera"] = None          # new motion words decide the move (an old planner choice would override them)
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
            except (cancel.Stopped, BudgetStop, assets.Locked, assets.Busy) as e:   # not a failure: back to 'not done'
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
