"""Explicitly assigned video cohorts and opt-in, non-causal packaging rotations."""
import math
import statistics
import threading
import time
import uuid

from app.db.autonomy import AutonomyStore

TREATMENTS = {"hook_style", "pacing_target", "thumbnail_style", "title_pattern", "packaging_rotation"}
METRICS = {"ctr": 1, "avg_pct": 100, "views_7d": math.inf}
ARMS = ("control", "variant")
MIN_SAMPLES = 15
_lock = threading.RLock()


def _experiment(store, eid):
    row = store.get("experiments", eid)
    if not row:
        raise KeyError(eid)
    return row


def create_experiment(channel, name, hypothesis, treatment_type, control, variant, *, primary="ctr", store=None):
    if not channel or not name.strip() or not hypothesis.strip() or treatment_type not in TREATMENTS or primary not in METRICS:
        raise ValueError("Provide a channel, name, hypothesis, supported treatment and primary metric")
    if not isinstance(control, dict) or not isinstance(variant, dict) or control == variant:
        raise ValueError("Control and variant must be different configurations")
    return (store or AutonomyStore()).create(
        "experiments", channel_id=channel, name=name, hypothesis=hypothesis, treatment_type=treatment_type,
        control_json=control, variant_json=variant, status="draft",
        result_json={"primary": primary, "observations": {}, "exposures": []})


def start_experiment(experiment_id, *, store=None):
    store = store or AutonomyStore()
    with _lock:
        row = _experiment(store, experiment_id)
        if row["status"] != "draft":
            raise ValueError("Only a draft can be started")
        if row["treatment_type"] == "packaging_rotation":
            vid = row["control_json"].get("video_id")
            variants = row["variant_json"].get("variants")
            if not vid or not isinstance(variants, list) or not 0 < len(variants) <= 3 or any(
                    not isinstance(v, dict) or set(v) not in ({"title"}, {"thumbnail_path"})
                    or not all(isinstance(text, str) and text.strip() for text in v.values()) for v in variants):
                raise ValueError("Configure one video and up to three single-field rotations")
            running = store.list("experiments", channel_id=row["channel_id"], treatment_type="packaging_rotation", status="running")
            if any(item["control_json"].get("video_id") == vid for item in running):
                raise ValueError("This video already has a running rotation")
        return store.update("experiments", experiment_id, status="running",
                            result_json={**row["result_json"], "started_at": time.time()})


def record_observation(experiment_id, arm, video_id, metrics, *, store=None):
    if arm not in ARMS or not video_id or not metrics or set(metrics) - METRICS.keys():
        raise ValueError("Provide an arm, independent video ID and supported metrics")
    for metric, value in metrics.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= METRICS[metric]:
            raise ValueError(f"Invalid {metric} observation")
    store = store or AutonomyStore()
    with _lock:
        row = _experiment(store, experiment_id)
        if row["status"] != "running" or row["treatment_type"] == "packaging_rotation":
            raise ValueError("Only running controlled cohorts accept independent samples")
        result = row["result_json"]
        observations = result["observations"]
        existing = observations.get(video_id)
        if existing and existing["arm"] != arm:
            raise ValueError("One video cannot be in both arms")
        observations[video_id] = {**(existing or {}), "arm": arm, "metrics": {**(existing or {}).get("metrics", {}), **metrics}}
        return store.update("experiments", experiment_id, result_json=result)


def assign_video(experiment_id, video_id, *, store=None):
    """Enroll a video before applying the treatment. The caller applies the assigned configuration."""
    if not video_id:
        raise ValueError("A video ID is required")
    store = store or AutonomyStore()
    with _lock:
        row = _experiment(store, experiment_id)
        if row["status"] != "running" or row["treatment_type"] == "packaging_rotation":
            raise ValueError("Only running controlled cohorts can assign samples")
        result = row["result_json"]
        arm = ARMS[uuid.uuid5(uuid.NAMESPACE_URL, f"{experiment_id}:{video_id}").int % len(ARMS)]
        observation = result["observations"].setdefault(video_id, {"arm": arm, "metrics": {}, "assigned_at": time.time()})
        store.update("experiments", experiment_id, result_json=result)
        return observation["arm"]


def record_horizons(channel, *, store=None):
    store = store or AutonomyStore()
    with _lock:
        rows = store.list("experiments", channel_id=channel, status="running")
        if not any(r["treatment_type"] != "packaging_rotation" for r in rows):
            return
        snapshots = {s["video_id"]: s for s in store.list("horizon_snapshots", channel_id=channel, horizon_hours=168)}
        for row in rows:
            if row["treatment_type"] == "packaging_rotation":
                continue
            for video_id, observation in row["result_json"]["observations"].items():
                snap = snapshots.get(video_id)
                assigned = observation.get("assigned_at")
                if not (assigned and snap and not observation["metrics"]):
                    continue
                m = snap["metrics_json"]
                if assigned >= snap["captured_at"] - (m.get("observed_age_hours") or 168) * 3600:
                    continue
                metrics = {"ctr": m.get("ctr"), "avg_pct": m.get("avg_pct"), "views_7d": m.get("views")}
                metrics = {k: v for k, v in metrics.items() if not isinstance(v, bool) and isinstance(v, (int, float))
                           and math.isfinite(v) and 0 <= v <= METRICS[k]}
                if metrics:
                    record_observation(row["id"], observation["arm"], video_id, metrics, store=store)


def _comparison(observations, metric):
    control, variant = ([o["metrics"][metric] for o in observations.values()
                         if o["arm"] == arm and metric in o["metrics"]] for arm in ARMS)
    result = {"winner": "inconclusive", "lift_pct": None, "confidence": 0.0,
              "control_n": len(control), "variant_n": len(variant)}
    if not control or not variant:
        return result
    a, b = statistics.mean(control), statistics.mean(variant)
    result["lift_pct"] = (b - a) / a * 100 if a else None
    if min(len(control), len(variant)) >= MIN_SAMPLES:
        se = math.sqrt(statistics.variance(control) / len(control) + statistics.variance(variant) / len(variant))
        if se:
            result["confidence"] = math.erf(abs(b - a) / (se * math.sqrt(2)))
        if result["confidence"] >= 0.95 and b != a:
            result["winner"] = "variant" if b > a else "control"
    return result


def evaluate_experiment(experiment_id, *, store=None):
    row = _experiment(store or AutonomyStore(), experiment_id)
    result = row["result_json"]
    metrics = {m: _comparison(result["observations"], m) for m in METRICS}
    return {**metrics[result["primary"]], "primary": result["primary"], "metrics": metrics}


def conclude_experiment(experiment_id, *, store=None):
    store = store or AutonomyStore()
    with _lock:
        row = _experiment(store, experiment_id)
        if row["status"] != "running":
            raise ValueError("Only a running experiment can be concluded")
        result = {**row["result_json"], "evaluation": evaluate_experiment(experiment_id, store=store)}
        return store.update("experiments", experiment_id, status="concluded", result_json=result, completed_at=time.time())


def maybe_rotate_packaging(channel, video_id, experiment_id, *, store=None, now=None):
    """Apply the next configured variant once per early window; an ambiguous write is never replayed."""
    from app.studio import autonomy, prefs, uploader

    if not (autonomy.is_autonomy_enabled() and prefs.value("YOUTUBE_PACKAGING_EDITS")
            and prefs.value("AUTONOMY_PACKAGING_ROTATION")):
        return None
    store = store or AutonomyStore()
    now = time.time() if now is None else now
    with _lock:
        row = _experiment(store, experiment_id)
        if (row["channel_id"] != channel or row["treatment_type"] != "packaging_rotation" or row["status"] != "running"
                or row["control_json"].get("video_id") != video_id):
            raise ValueError("No running rotation for this channel and video")
        result = row["result_json"]
        exposures = result["exposures"]
        variants = row["variant_json"].get("variants") or []
        if len(exposures) >= len(variants) or (exposures and exposures[-1]["status"] != "applied"):
            return None
        history = store.list("horizon_snapshots", channel_id=channel)
        eligible = [s for s in history if s["video_id"] == video_id and s["horizon_hours"] in (6, 24, 72)
                    and max(result["started_at"], exposures[-1]["at"] if exposures else 0) < s["captured_at"] <= now
                    and now - s["captured_at"] < 6 * 3600]
        if not eligible:
            return None
        early = max(eligible, key=lambda s: s["captured_at"])
        metrics = early["metrics_json"]

        def comparable(item):
            m = item["metrics_json"]
            return m.get("ctr") is not None and (m.get("reach") or {}).get("impressions", 0) >= 500

        baseline = [s["metrics_json"]["ctr"] for s in history if s["video_id"] != video_id
                    and s["horizon_hours"] == early["horizon_hours"] and s["captured_at"] < early["captured_at"]
                    and s["metrics_json"].get("format") == metrics.get("format") and comparable(s)]
        if len(baseline) < 3 or not comparable(early) or metrics["ctr"] >= 0.8 * statistics.median(baseline):
            return None
        change = variants[len(exposures)]
        if not change or set(change) not in ({"title"}, {"thumbnail_path"}):
            raise ValueError("Each rotation must change exactly one of title or thumbnail")
        exposure = {"at": now, "snapshot_id": early["id"], "change": change, "status": "pending",
                    "ctr": metrics["ctr"], "baseline_ctr": statistics.median(baseline)}
        exposures.append(exposure)
        store.update("experiments", experiment_id, result_json=result)
        try:
            autonomy.require_enabled()
            if "title" in change:
                uploader.update_video_metadata(channel, video_id, title=change["title"])
            else:
                uploader.set_video_thumbnail(channel, video_id, change["thumbnail_path"])
        except Exception:  # noqa: BLE001 - any uncertain remote write stops the rotation
            exposure["status"] = "needs_review"
            store.update("experiments", experiment_id, result_json=result)
            raise
        exposure["status"] = "applied"
        store.update("experiments", experiment_id, result_json=result)
        return exposure


def rotate_enrolled(channel, *, store=None):
    from app.core import logs
    from app.studio import prefs

    if not prefs.value("AUTONOMY_PACKAGING_ROTATION"):
        return
    store = store or AutonomyStore()
    for row in store.list("experiments", channel_id=channel, status="running", treatment_type="packaging_rotation"):
        try:
            maybe_rotate_packaging(channel, row["control_json"]["video_id"], row["id"], store=store)
        except (ValueError, OSError, RuntimeError) as e:
            logs.get("experiments").info("Packaging rotation stopped: %s", type(e).__name__)
