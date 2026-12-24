"""Capture time-bounded observations and diagnose linked scene retention."""
import re
import time
import uuid

from app.core import costs, logs
from app.core.errors import BudgetStop, NeedsYou
from app.db.autonomy import AutonomyStore
from app.intelligence.ingestion import timestamp
from app.intelligence.predictor import video_features
from app.studio import autonomy, growth, storage

HORIZONS_HOURS = (6, 24, 72, 168, 672)
WINDOW_HOURS = 6
POSTMORTEM = "horizon_postmortem"
log = logs.get("horizons")
CONSTRAINTS = {
    "hook_mismatch": "Deliver the title and thumbnail promise before adding background.",
    "pacing_lull": "Test a shorter beat and introduce a new fact, choice, or turn earlier.",
    "visual_repetition": "Vary the camera angle, framing or focal subject rather than repeating a similar shot.",
    "audio_gap": "Listen to the flagged beat; fill unintended silence or trim the gap.",
    "midroll_drop": "Verify the recorded ad break and test a natural transition instead of interrupting the beat.",
}


def classify_scene_dropoffs(retention_curve: list, scenes: list, *, duration: float = 0) -> list:
    """Flag overlapping sharp drops; causes are hypotheses, not audience or ad telemetry."""
    if not scenes or len(retention_curve) < 2:
        return []
    duration = duration or max((scene["end"] for scene in scenes), default=0)
    if duration <= 0:
        return []
    out = {}
    curve = sorted(retention_curve, key=lambda p: p[0])
    for left, right in zip(curve, curve[1:], strict=False):
        delta = left[1] - right[1]
        if not 0 <= left[0] < right[0] <= 1 or right[0] - left[0] > 0.101 or delta < 0.05:
            continue
        at = (right[0] + left[0]) / 2 * duration
        scene = next((s for s in scenes if s["start"] <= at < s["end"]), None)
        if not scene:
            continue
        if any(abs(at - ad) <= (right[0] - left[0]) * duration for ad in scene.get("midroll_seconds", [])):
            cause = "midroll_drop"
        elif scene.get("audio_gap"):
            cause = "audio_gap"
        elif scene.get("visual_repetition"):
            cause = "visual_repetition"
        elif at < min(30, duration * 0.15):
            cause = "hook_mismatch"
        else:
            cause = "pacing_lull"
        score = round(delta * 100, 1)
        sid = scene["id"]
        if sid not in out or score > out[sid]["lost_pct"]:
            out[sid] = {"scene": sid, "at_s": round(at, 1), "lost_pct": score, "likely_cause": cause,
                        "constraint": CONSTRAINTS[cause]}
    return sorted(out.values(), key=lambda d: -d["lost_pct"])


def _age(video: dict, now: float) -> float:
    started = timestamp(video.get("published_at"))
    return (now - started) / 3600 if started and video.get("privacy") == "public" else -1


def _key(channel: str, video: str, hour: int) -> str:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"horizon:{channel}:{video}:{hour}").hex


class HorizonTracker:
    def __init__(self, store=None):
        self.store = store or AutonomyStore()

    def needs_sync(self, data: dict, *, now=None) -> bool:
        now = time.time() if now is None else now
        channel = (data.get("channel") or {}).get("id")
        seen = _keys(self.store, channel) if channel else set()
        synced = data.get("synced_at") or 0
        return any(h <= _age(v, now) < h + WINDOW_HOURS and _age(v, synced) < h
                   and _key(channel, v["id"], h) not in seen
                   for v in data.get("videos", []) for h in HORIZONS_HOURS)

    def capture(self, data: dict, links=None, *, now=None) -> int:
        now = time.time() if now is None else now
        channel = (data.get("channel") or {}).get("id")
        synced = data.get("synced_at") or 0
        if not channel or not 0 < synced <= now:
            return 0
        links = links or {}
        seen = _keys(self.store, channel)
        count = 0
        for v in data.get("videos", []):
            for h in HORIZONS_HOURS:
                if not h <= _age(v, synced) < h + WINDOW_HOURS:
                    continue
                key = _key(channel, v["id"], h)
                if key in seen:
                    continue
                slug = links.get(v["id"])
                d = storage.load(slug) if slug and (storage.project_dir(slug) / "project.json").is_file() else None
                ret = growth.retention_story(v, d)
                if d and ret and growth.timeline_matches(v, d):
                    script = {s["id"]: s for s in d["script"]["scenes"]} if d.get("script") else {}
                    gaps = {m for check in (d.get("final") or {}).get("checks", [])
                            if check.get("name") == "No long silences" and not check.get("ok")
                            for m in re.findall(r"\bscene ([\w-]+):", check.get("detail") or "")}
                    timeline = [{**s, "audio_gap": str(s["id"]) in gaps,
                                "visual_repetition": any(any(p.get("kind") == "duplicate"
                                for p in (shot.get("qa") or {}).get("problems", []))
                                for shot in script.get(s["id"], {}).get("shots", []))}
                                for s in growth.scene_timeline(d)]
                    ret["scene_diagnostics"] = classify_scene_dropoffs(v["retention"], timeline, duration=v.get("duration") or 0)
                a, reach = v.get("a") or {}, v.get("reach") or {}
                exposure = dict((d or {}).get("learning_exposure") or {})
                if exposure.pop("kit_title", None) != v["title"]:
                    exposure.pop("kit", None)
                metrics = {"title": v["title"], "views": v.get("views"), "avg_pct": a.get("avg_pct"),
                           "format": "short" if v.get("short") else "long",
                           "features": video_features(v, d, timestamp(v.get("published_at"))),
                           "learning_exposure": exposure,
                           "analytics": a, "ctr": reach.get("ctr"), "reach": reach,
                           "retention": ret, "retention_at": v.get("retention_at"),
                           "observed_age_hours": round(_age(v, synced), 2), "horizon_hours": h}
                row = self.store.create("horizon_snapshots", record_id=key, channel_id=channel, video_id=v["id"],
                                        project_slug=d["slug"] if d else None, horizon_hours=h, metrics_json=metrics,
                                        captured_at=synced)
                count += bool(row)
        return count

    def postmortems(self, channel: str, limit: int = 2) -> int:
        if not autonomy.is_autonomy_enabled():
            return 0
        done = attempts = 0
        for row in sorted(self.store.list("horizon_snapshots", channel_id=channel), key=lambda r: r["captured_at"], reverse=True):
            slug, metrics = row["project_slug"], row["metrics_json"]
            if (not slug or row["horizon_hours"] not in (168, 672) or metrics.get("avg_pct") is None
                    or not metrics.get("retention") or not (storage.project_dir(slug) / "project.json").is_file()):
                continue
            stage = f"{POSTMORTEM}:{row['id']}"
            if self.store.get("autonomy_jobs", row["id"]) or costs.video_blocker(slug):
                continue
            if not autonomy.is_autonomy_enabled() or attempts >= limit:
                break
            autonomy.AutonomyPolicy.current().check_spend(growth.review_estimate(1))
            if not self.store.enqueue(stage, {}, job_id=row["id"], max_attempts=1):
                continue
            job = self.store.claim(stage)
            if not job:
                continue
            attempts += 1
            project = costs.project.set(slug)
            step = costs.step.set("horizon post-mortem")
            unattended = costs.autonomy_spend.set(True)
            try:
                with costs.job("horizon post-mortem") as spend:
                    growth.postmortem(slug, metrics)
            except (BudgetStop, NeedsYou) as e:
                if spend.calls:
                    self.store.finish(job, error=type(e).__name__)
                else:
                    self.store.delete("autonomy_jobs", job["id"])
                log.info("Horizon review blocked: %s", type(e).__name__)
                if not spend.calls and getattr(e, "scope", "") in ("approval", "video"):    # only this video waits
                    attempts -= 1
                    continue
                break
            except Exception as e:  # noqa: BLE001 - never automatically reissue an uncertain paid review
                self.store.finish(job, error=type(e).__name__)
                log.info("Horizon review failed for %s: %s", slug, type(e).__name__)
            else:
                self.store.finish(job, project_slug=slug)
                done += 1
            finally:
                costs.autonomy_spend.reset(unattended)
                costs.step.reset(step)
                costs.project.reset(project)
        return done


def _keys(store: AutonomyStore, channel: str) -> set:
    return {r["id"] for r in store.list("horizon_snapshots", channel_id=channel)}
