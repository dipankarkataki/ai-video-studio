"""Opt-in commissioning and private draft delivery for the local studio."""
import os
import threading
from dataclasses import dataclass
from typing import Optional

from app.core import config, costs, logs, provider_health
from app.core.errors import BudgetStop, NeedsYou
from app.db.autonomy import AutonomyStore
from app.studio import channels, growth, ideas, policy, preflight, prefs, storage

log = logs.get("autonomy")
TABLE = "autonomy_jobs"
COMMISSION = "commission"
_commission_lock = threading.Lock()


def is_autonomy_enabled() -> bool:
    saved = prefs.saved()
    if "AUTONOMY_ENABLED" in saved:
        return saved["AUTONOMY_ENABLED"] is True
    return os.getenv("AUTONOMY_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def set_autonomy_enabled(enabled: bool) -> None:
    prefs.save({"AUTONOMY_ENABLED": enabled})


@dataclass(frozen=True)
class AutonomyPolicy:
    daily_spend_cap: float = 5.0
    monthly_spend_cap: float = 25.0
    max_concurrent: int = 1
    upload_privacy: str = "private"
    require_hard_qa_gates: bool = True

    def __post_init__(self):
        if self.upload_privacy not in ("private", "unlisted"):
            raise ValueError("Unattended uploads can only be private or unlisted")

    @classmethod
    def current(cls):
        monthly = float(prefs.value("AUTONOMY_MONTHLY_USD"))
        if prefs.budget():
            monthly = min(monthly, prefs.budget())
        return cls(float(prefs.value("AUTONOMY_DAILY_USD")), monthly, int(prefs.value("AUTONOMY_MAX_CONCURRENT")))

    def check_spend(self, need: float = 0.0) -> None:
        costs.autonomy_room(self.daily_spend_cap, self.monthly_spend_cap, need)


def require_enabled() -> None:
    if not is_autonomy_enabled():
        raise NeedsYou("Unattended work is disabled in Settings.")
    if not config.STILLS_MODE:
        raise NeedsYou("Unattended commissioning is only available in stills mode.")


def guard_spend(slug: Optional[str], need: float) -> None:
    if costs.autonomy_spend.get():
        if not is_autonomy_enabled():
            raise NeedsYou("Unattended work is disabled in Settings.")
        if provider_health.blocked("Gemini"):
            raise NeedsYou("Gemini is cooling down after repeated provider failures.")
        AutonomyPolicy.current().check_spend(need)
        return
    if not slug or slug == "other":
        return
    try:
        d = storage.load(slug)
    except FileNotFoundError:
        return
    except (OSError, ValueError) as e:
        raise BudgetStop("autonomy", "Stopped before a paid call: the project record is unreadable.") from e
    if d.get("autonomy_job"):
        require_enabled()
        if provider_health.blocked("Gemini"):
            raise NeedsYou("Gemini is cooling down after repeated provider failures.")
        AutonomyPolicy.current().check_spend(need)


def _projects() -> list:
    projects = []
    for p in storage.list_projects():
        try:
            d = storage.load(p["slug"])
        except FileNotFoundError:  # the project may have been moved to the Trash since the listing
            continue
        if d.get("autonomy_job"):
            projects.append(d)
    return projects


def _candidates(cid: str, store: AutonomyStore) -> list:
    from app.intelligence import predictor
    from app.studio import trends

    candidates = []
    demand = trends.demand()
    for item in ideas.load(cid)["ideas"]:
        iid = item["id"]
        if store.get(TABLE, iid):
            continue
        detail = ideas.get(iid) or {}
        video = detail.get("video") or {}
        if (detail.get("state") == "done" and detail.get("profile") == cid and not detail.get("made")
                and not policy.refused(detail.get("safety")) and video.get("episodes", 1) == 1
                and 0.5 <= float(video.get("minutes") or 0) <= config.VIDEO_TARGET_MIN):
            candidates.append({**detail, "features": predictor.idea_features(detail, demand)})
    if not candidates:
        return []
    return predictor.ImpactPredictor(store).rank_ideas(growth.yt_for(cid) or cid, candidates)


def commission_next_video(channel_id: str, store: Optional[AutonomyStore] = None) -> Optional[str]:
    if not is_autonomy_enabled() or not config.STILLS_MODE or provider_health.blocked():
        return None
    store = store or AutonomyStore()
    with _commission_lock:
        rules = AutonomyPolicy.current()
        current = _projects()
        # An interrupted commission is never reissued: project creation and this queue do not share a transaction.
        linked = {d["autonomy_job"]: d["slug"] for d in current}
        for running in store.list(TABLE, stage=COMMISSION, status="running"):
            slug = linked.get(running["id"])
            store.finish(running, project_slug=slug, error=None if slug else "Commission interrupted; review before retrying")
        if sum(d.get("stage") != "done" and d.get("settings", {}).get("autopilot") and not d.get("autopilot_note")
               and (d.get("job") or {}).get("state") not in ("error", "paused", "stopped") for d in current) >= rules.max_concurrent:
            return None
        pending = store.list(TABLE, stage=COMMISSION, status="queued")
        if not pending:
            if not channels.get(channel_id):
                return None
            blocked = None
            for detail in _candidates(channel_id, store):
                minutes = float(detail["video"]["minutes"])
                story = detail["idea"]
                mode = detail.get("story_mode") or policy.default_mode(story["genre"], story["kind"])
                research = policy.MODES[mode]["research"]
                estimate = preflight.new_video(minutes, story["genre"], research)
                need = max(estimate["remaining"][preflight.HIGH], estimate["largest_hold"])
                try:
                    rules.check_spend(need)
                except BudgetStop as e:
                    blocked = e
                    continue
                store.enqueue(COMMISSION, {"channel_id": channel_id, "minutes": minutes, "estimate": need},
                              job_id=detail["id"], max_attempts=1)
                break
            else:
                if blocked:
                    raise blocked
                return None
        require_enabled()
        job = store.claim(COMMISSION)
        if not job:
            return None
        try:
            payload = job["payload_json"]
            rules.check_spend(payload["estimate"])
            if not channels.get(payload["channel_id"]):
                raise ValueError("The studio channel no longer exists")
            with growth.scope(payload["channel_id"]):
                slug = ideas.approve(job["id"], payload["minutes"], autonomy_job=job["id"])
        except Exception as e:  # noqa: BLE001 - don't reissue an uncertain commission
            store.finish(job, error=type(e).__name__)
            raise
        store.finish(job, project_slug=slug)
        return slug


def _draft(d: dict, rules: AutonomyPolicy) -> None:
    from app import pipeline
    from app.api import autopilot
    from app.api.deps import _busy
    from app.studio import uploader

    if (_busy(d) or d.get("saved_queue") or d.get("queue_paused") or (d.get("job") or {}).get("state") != "done"
            or (d.get("uploads") or {}).get("video") or not d.get("settings", {}).get("autopilot")):
        return
    slug = d["slug"]
    if d.get("stage") not in ("review", "done"):
        return
    blocker = autopilot.evaluate_release_gate(d)
    if blocker:
        autopilot.note(slug, blocker)
        return
    if d["stage"] == "review":
        if not (d.get("approvals") or {}).get("final", {}).get("status") == "approved":
            autopilot.advance(slug)
        return
    profile = channels.get(d["settings"].get("channel_id")) or {}
    dest = uploader.destination(d)
    if not dest or profile.get("youtube_channel_id") != dest["id"] or not dest.get("can_upload"):
        autopilot.note(slug, "Link an upload-enabled YouTube channel to this profile before sending its draft.")
        return
    require_enabled()
    pipeline.submit(slug, "upload", pipeline.Call("app.studio.uploader:run_upload", slug, rules.upload_privacy,
                                                  expected_channel=dest["id"], expected_video=d["final"]["video"],
                                                  autonomous=True))


class AutonomyScheduler:
    def __init__(self, interval: float = 60):
        self.interval = interval
        self._stop = threading.Event()

    def tick(self) -> None:
        if not is_autonomy_enabled() or not config.STILLS_MODE or provider_health.blocked():
            return
        for d in _projects():
            _draft(d, AutonomyPolicy.current())
        for c in channels.list_all():
            try:
                if commission_next_video(c["id"]):
                    break
            except BudgetStop as e:
                log.info("%s", e)

    def start(self) -> None:
        def loop():
            while not self._stop.wait(self.interval):
                try:
                    self.tick()
                except (BudgetStop, NeedsYou) as e:
                    log.info("%s", e)
                except Exception as e:  # noqa: BLE001 - a failed tick must not stop scheduling
                    logs.record("autonomy", e)

        threading.Thread(target=loop, daemon=True, name="studio-autonomy").start()

    def stop(self) -> None:
        self._stop.set()


def learn_from_measurement(profile, channel, store):
    from app.intelligence.self_learn import SelfLearningController

    SelfLearningController(store).tick(profile, channel)
