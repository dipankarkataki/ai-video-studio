"""Evidence-backed, reversible guidance trials. Never executes external text or changes source code."""
import statistics
import threading
import time
import uuid

from app.db.autonomy import AutonomyStore
from app.intelligence import amendments, evaluate, horizons
from app.studio import autonomy, channels, guidelines, playbook, prefs

TABLE = "upgrade_proposals"
SOURCE = "autonomy_learning"
MIN_BASELINE = 5
MIN_LIVE = 3
TRIAL_SIZE = 8
TITLE_RULES = {
    "question": "Try an honest title question whose answer is delivered in the video.",
    "number": "Try a number in the title only when the video delivers that exact count.",
    "direct": "State the video's concrete payoff directly in the title without exaggerating it.",
}
COHORT_RULES = {
    ("hook_style", "cold_open"): ("hook", "Open on a concrete scene before giving background."),
    ("hook_style", "question"): ("hook", "Open with a concrete question the story will answer."),
    ("pacing_target", "earlier_payoff"): ("pacing", "Deliver the first payoff early and trim beats that repeat context."),
}
SCENE_AREAS = {"hook_mismatch": "hook", "pacing_lull": "pacing", "visual_repetition": "visuals",
               "audio_gap": "voice", "midroll_drop": "pacing"}
_lock = threading.Lock()


def _quality(row, metric):
    m = row["metrics_json"]
    value = m.get(metric)
    enough = (m.get("reach") or {}).get("impressions", 0) >= 500 if metric == "ctr" else (m.get("views") or 0) >= 100
    return value if enough and isinstance(value, (float, int)) and 0 <= value <= (1 if metric == "ctr" else 100) else None


class SelfLearningController:
    def __init__(self, store=None):
        self.store = store or AutonomyStore()

    def status(self, channel):
        return [r for r in self.store.list(TABLE, source=SOURCE) if r["eval_json"]["channel"] == channel]

    def _propose(self, cid, channel, key, **trial):
        record_id = uuid.uuid5(uuid.NAMESPACE_URL, f"studio-learning:{cid}:{channel}:{key}").hex
        return self.store.create(TABLE, record_id=record_id, source=SOURCE, category=trial["kind"],
                                 title=trial["rule"], description=trial["evidence"], status="proposed",
                                 eval_json={"channel": channel, "profile": cid, **trial})

    def propose(self, cid, channel):
        proposed = []
        for experiment in self.store.list("experiments", channel_id=channel, status="concluded"):
            result = (experiment["result_json"] or {}).get("evaluation") or {}
            winner = result.get("winner")
            if winner not in ("control", "variant"):
                continue
            config = experiment[f"{winner}_json"]
            pattern = config.get("pattern")
            if config.get("format") != "long":
                continue
            treatment = experiment["treatment_type"]
            evidence = f"Controlled experiment {experiment['id']}: {winner} won on {result['primary']}"
            if treatment == "title_pattern" and pattern in TITLE_RULES and result["primary"] == "ctr":
                proposed.append(self._propose(cid, channel, experiment["id"], kind="guideline", rule=TITLE_RULES[pattern],
                                              gid=guidelines.resolve("youtube.kit"), metric="ctr", evidence=evidence))
            if (treatment, pattern) in COHORT_RULES and result["primary"] == "avg_pct":
                area, rule = COHORT_RULES[treatment, pattern]
                proposed.append(self._propose(cid, channel, experiment["id"], kind="playbook", area=area, rule=rule,
                                              metric="avg_pct", evidence=evidence))
        causes = {}
        for row in self.store.list("horizon_snapshots", channel_id=channel):
            if row["horizon_hours"] not in (168, 672) or row["metrics_json"].get("format") != "long":
                continue
            review = self.store.get("autonomy_jobs", row["id"])
            if not review or review["status"] != "done" or not review["stage"].startswith(horizons.POSTMORTEM + ":"):
                continue
            for item in (row["metrics_json"].get("retention") or {}).get("scene_diagnostics", []):
                if item["likely_cause"] in SCENE_AREAS:
                    causes.setdefault(item["likely_cause"], set()).add(row["video_id"])
        for cause, videos in causes.items():
            if len(videos) >= 3:
                proposed.append(self._propose(cid, channel, cause, kind="playbook", area=SCENE_AREAS[cause],
                                              rule=horizons.CONSTRAINTS[cause], metric="avg_pct",
                                              evidence=f"{len(videos)} distinct videos with reviewed {cause} hypotheses"))
        return [r for r in proposed if r]

    def _evaluate(self, trial):
        scene_rules = {(area, horizons.CONSTRAINTS[cause]) for cause, area in SCENE_AREAS.items()} | set(COHORT_RULES.values())
        if trial["kind"] == "playbook":
            return evaluate.learning_rule_problems(trial["area"], trial["rule"], scene_rules)
        gid = trial["gid"]
        if gid != guidelines.resolve("youtube.kit") or trial["rule"] not in TITLE_RULES.values():
            return ["Not an approved guideline amendment"]
        if guidelines.CATALOG[gid].locked or gid != guidelines.resolve(gid):
            return ["Locked or out-of-scope guideline"]
        guidelines.check_text(gid, trial["text"])
        fixture = evaluate.fixture("titles")
        return evaluate.problems("titles", fixture["answer"], fixture["case"])

    def _snapshots(self, channel):
        rows = self.store.list("horizon_snapshots", channel_id=channel, horizon_hours=168)
        return sorted((r for r in rows if r["metrics_json"].get("format") == "long"),
                      key=lambda r: r["captured_at"], reverse=True)

    def promote(self, record, *, now=None):
        if not self.enabled():
            return None
        current = self.store.get(TABLE, record["id"])
        if not current or current["source"] != SOURCE or current["status"] != "proposed":
            return None
        record = current
        t = dict(record["eval_json"])
        cid = t["profile"]
        now = time.time() if now is None else now
        if any(r["status"] in ("active", "applying") for r in self.status(t["channel"])):
            return None
        if t["kind"] == "guideline":
            if {c["id"] for c in channels.list_all()} != {cid}:
                return None
            gid = t["gid"]
            t["base_version"] = guidelines.version(gid)
            t["base_text"] = guidelines.get(gid)
            if t["rule"] in t["base_text"]:
                return None
            t["text"] = f'{t["base_text"]}\n\n{t["rule"]}'
        try:
            t["problems"] = self._evaluate(t)
        except (OSError, ValueError, KeyError) as e:
            t["problems"] = [type(e).__name__]
        if t["problems"]:
            return self.store.update(TABLE, record["id"], status="rejected", eval_json=t)
        before = [r for r in self._snapshots(t["channel"]) if r["captured_at"] <= now and _quality(r, t["metric"]) is not None][:12]
        if len(before) < MIN_BASELINE:
            return None
        baseline = statistics.median([_quality(r, t["metric"]) for r in before])
        if not baseline:
            return None
        t.update(baseline=baseline, baseline_ids=[r["id"] for r in before], promoted_at=now)
        autonomy.require_enabled()
        self.store.update(TABLE, record["id"], status="applying", eval_json=t)
        if t["kind"] == "playbook":
            t["applied"] = playbook.promote_trial(cid, record["id"], t["area"], t["rule"], t["evidence"], shape="both")
        else:
            proposal = amendments.propose(t["gid"], t["text"], "Offline-checked learning trial", t["evidence"], cid)
            t["applied"] = guidelines.apply_trial(t["gid"], t["text"], t["base_version"], t["base_text"], t["evidence"])
            guidelines.put_proposal(t["gid"], {**proposal, "status": "approved" if t["applied"] else "dismissed",
                                               "version": (t["applied"] or {}).get("v")})
        return self.store.update(TABLE, record["id"], status="active" if t["applied"] else "superseded", eval_json=t)

    def check_and_rollback(self, channel):
        if not self.enabled():
            return []
        decisions = []
        threshold = float(prefs.value("AUTONOMY_REGRESSION_PCT")) / 100
        snapshots = self._snapshots(channel)
        for record in self.status(channel):
            if record["status"] != "active":
                continue
            t = dict(record["eval_json"])
            if t["kind"] == "playbook":
                current = next((x for x in playbook.load(t["profile"])["lessons"] if x["id"] == t["applied"]["id"]), None)
                unchanged = current == t["applied"]
            else:
                unchanged = guidelines.version(t["gid"]) == t["applied"]["v"]
            if not unchanged:
                decisions.append(self.store.update(TABLE, record["id"], status="superseded"))
                continue
            exposed = []
            for row in snapshots:
                if row["captured_at"] <= t["promoted_at"] or row["id"] in t["baseline_ids"]:
                    continue
                exposure = row["metrics_json"].get("learning_exposure") or {}
                used = (record["id"] in exposure.get("script_lessons", []) if t["kind"] == "playbook"
                        else (exposure.get("kit") or {}).get(t["gid"]) == t["applied"]["v"])
                if used and _quality(row, t["metric"]) is not None:
                    exposed.append(row)
            if len(exposed) < MIN_LIVE:
                continue
            cohort = exposed[-TRIAL_SIZE:]
            after = statistics.median([_quality(r, t["metric"]) for r in cohort])
            if after >= t["baseline"] * (1 - threshold):
                if len(cohort) == TRIAL_SIZE:
                    t["retention_decision"] = {"at": time.time(), "observed": after, "relative_threshold": threshold,
                                               "snapshot_ids": [r["id"] for r in cohort]}
                    self.store.update(TABLE, record["id"], status="retained", eval_json=t)
                continue
            autonomy.require_enabled()
            if t["kind"] == "playbook":
                restored = playbook.rollback_trial(t["profile"], t["applied"])
            else:
                restored = guidelines.rollback_trial(t["gid"], t["applied"]["v"],
                                                     t["base_text"] if t["base_version"] else None,
                                                     "Rolled back after comparable horizon regression")
            t["rollback"] = {"at": time.time(), "observed": after, "relative_threshold": threshold,
                             "snapshot_ids": [r["id"] for r in cohort]}
            decisions.append(self.store.update(TABLE, record["id"], eval_json=t,
                                               status="rolled_back" if restored else "superseded"))
        return decisions

    @staticmethod
    def enabled():
        return autonomy.is_autonomy_enabled() and prefs.value("AUTONOMY_LEARNING")

    def tick(self, cid, channel):
        if not cid or not self.enabled():
            return
        with _lock:
            self.check_and_rollback(channel)
            self.propose(cid, channel)
            for record in self.status(channel):
                if record["eval_json"]["profile"] == cid and record["status"] == "proposed" and self.promote(record):
                    break
