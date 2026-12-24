"""Controlled cohorts, independent seven-day forecasts and reversible guidance trials."""
import time

import pytest

from app.db.autonomy import AutonomyStore
from app.intelligence import evaluate, experiments, horizons, predictor, self_learn
from app.studio import autonomy, channels, guidelines, playbook, prefs, uploader


@pytest.fixture
def store(tmp_path):
    return AutonomyStore(tmp_path / "autonomy.db")


def _snapshot(store, video, hours, at, *, ctr=0.06, apv=50, views=500, features=None, exposure=None, diagnostics=None):
    return store.create("horizon_snapshots", channel_id="yt", video_id=video, horizon_hours=hours, captured_at=at,
                        metrics_json={"ctr": ctr, "reach": {"impressions": 1000}, "avg_pct": apv, "views": views,
                                      "format": "long", "features": features, "learning_exposure": exposure,
                                      "retention": {"scene_diagnostics": diagnostics or []}})


def _experiment(store, treatment="title_pattern", **kwargs):
    return experiments.create_experiment("yt", "Compare options", "Variant improves the primary metric", treatment,
                                         kwargs.pop("control", {"pattern": "direct", "format": "long"}),
                                         kwargs.pop("variant", {"pattern": "question", "format": "long"}), store=store, **kwargs)


def _winning_title(store, reverse=False):
    eid = _experiment(store)["id"]
    experiments.start_experiment(eid, store=store)
    for i in range(15):
        for arm, offset in (("control", 0.06 if reverse else 0), ("variant", 0 if reverse else 0.06)):
            experiments.record_observation(eid, arm, f"{arm}-{i}", {"ctr": 0.04 + i * .001 + offset,
                                                                   "avg_pct": 40 + i, "views_7d": 560 + i}, store=store)
    return eid


def test_controlled_experiments_gate_samples_and_conclude(store):
    draft = _experiment(store, "hook_style")
    eid = draft["id"]
    assert experiments.evaluate_experiment(eid, store=store)["winner"] == "inconclusive"
    with pytest.raises(ValueError, match="Only running"):
        experiments.record_observation(eid, "control", "video", {"ctr": 0.1}, store=store)
    experiments.start_experiment(eid, store=store)
    experiments.record_observation(eid, "control", "video", {"ctr": 0.1}, store=store)
    experiments.record_observation(eid, "variant", "other", {"ctr": 0.2}, store=store)
    assert experiments.evaluate_experiment(eid, store=store)["confidence"] == 0
    with pytest.raises(ValueError, match="both arms"):
        experiments.record_observation(eid, "variant", "video", {"ctr": 0.2}, store=store)
    with pytest.raises(ValueError, match="Invalid ctr"):
        experiments.record_observation(eid, "variant", "other", {"ctr": float("nan")}, store=store)
    for reverse, winner in ((False, "variant"), (True, "control")):
        winner_id = _winning_title(store, reverse)
        evaluation = experiments.conclude_experiment(winner_id, store=store)["result_json"]["evaluation"]
        assert evaluation["winner"] == winner and evaluation["confidence"] > 0.95
        assert evaluation["lift_pct"] > 0 if winner == "variant" else evaluation["lift_pct"] < 0
        assert evaluation["metrics"]["avg_pct"]["winner"] == "inconclusive"
        assert evaluation["metrics"]["views_7d"]["control_n"] == 15


def test_packaging_rotation_is_opt_in_bounded_and_not_causal(studio, store, monkeypatch):
    eid = _experiment(store, "packaging_rotation", control={"video_id": "target"},
                      variant={"variants": [{"title": "New title"}, {"thumbnail_path": "cover.png"}]})["id"]
    assert experiments.maybe_rotate_packaging("yt", "target", eid, store=store) is None
    autonomy.set_autonomy_enabled(True)
    prefs.save({"YOUTUBE_PACKAGING_EDITS": True, "AUTONOMY_PACKAGING_ROTATION": True})
    row = experiments.start_experiment(eid, store=store)
    started = row["result_json"]["started_at"]
    assert experiments.maybe_rotate_packaging("yt", "target", eid, store=store, now=started) is None
    for h in (6, 24):
        for i in range(3):
            _snapshot(store, str(i), h, started - i - 1)
        _snapshot(store, "target", h, started + h, ctr=0.02)
    updates = []
    monkeypatch.setattr(uploader, "update_video_metadata", lambda c, v, **kw: updates.append((c, v, kw)))
    exposure = experiments.maybe_rotate_packaging("yt", "target", eid, store=store, now=started + 7)
    assert exposure["status"] == "applied" and updates == [("yt", "target", {"title": "New title"})]
    assert experiments.maybe_rotate_packaging("yt", "target", eid, store=store, now=started + 8) is None

    def broken(channel, video, path):
        assert (channel, video, path) == ("yt", "target", "cover.png")
        raise OSError("uncertain remote write")

    monkeypatch.setattr(uploader, "set_video_thumbnail", broken)
    with pytest.raises(OSError, match="uncertain"):
        experiments.maybe_rotate_packaging("yt", "target", eid, store=store, now=started + 25)
    assert experiments.maybe_rotate_packaging("yt", "target", eid, store=store, now=started + 26) is None
    result = experiments.conclude_experiment(eid, store=store)["result_json"]
    assert [e["status"] for e in result["exposures"]] == ["applied", "needs_review"]
    assert result["evaluation"]["winner"] == "inconclusive"


def test_assigned_videos_get_one_seven_day_observation(store):
    eid = _experiment(store)["id"]
    experiments.start_experiment(eid, store=store)
    arm = experiments.assign_video(eid, "planned", store=store)
    assert experiments.assign_video(eid, "planned", store=store) == arm
    now = time.time()
    _snapshot(store, "planned", 24, now + 86401, views=50)
    _snapshot(store, "planned", 168, now + 604801, views=750)
    _snapshot(store, "unenrolled", 168, now + 604801)
    experiments.record_horizons("yt", store=store)
    experiments.record_horizons("yt", store=store)
    records = store.get("experiments", eid)["result_json"]["observations"]
    assert list(records) == ["planned"]
    assert records["planned"]["metrics"] == {"ctr": 0.06, "avg_pct": 50, "views_7d": 750}


def test_predictor_priors_and_calibrated_out_of_sample_intervals(store):
    model = predictor.ImpactPredictor(store)
    low, high = {"format": "long", "title": "Owls"}, {"format": "long", "title": "Why owls?"}
    assert model.rank_ideas("yt", []) == []
    assert model.predict("yt", low)["ctr"]["expected"] == 0.05
    _snapshot(store, "old", 168, 1_000_000, ctr=0.08, features=low)
    fallback = model.predict("yt", high)["ctr"]
    assert fallback["expected"] == 0.08 and fallback["method"] == "channel_prior"
    for i in range(20):
        question = i % 2
        _snapshot(store, str(i), 168, 2_000_000 + i * 86400, ctr=.035 + .055 * question + i * .0001,
                  apv=25 + 35 * question, views=150 + 450 * question, features=high if question else low)
        _snapshot(store, str(i), 672, 4_000_000 + i, ctr=.9, views=1_000_000)
    ranked = model.rank_ideas("yt", [low, high])
    assert [r["title"] for r in ranked] == [high["title"], low["title"]]
    prediction = ranked[0]["forecast"]
    for metric in ("ctr", "avg_pct", "views_7d"):
        item = prediction[metric]
        assert item["method"] == "ridge_loo" and item["samples"] == 21
        assert item["interval_90"][0] < item["expected"] < item["interval_90"][1]
    assert prediction["views_7d"]["expected"] < 1000 and ranked[0]["ucb_score"] > ranked[0]["impact_score"]


@pytest.mark.parametrize("kind", ["guideline", "playbook"])
def test_learning_checks_promotes_and_rolls_back_only_exposed_regression(studio, store, tmp_path, monkeypatch, kind):
    cid = "profile"
    monkeypatch.setattr(guidelines, "DIR", tmp_path / "guidelines")
    monkeypatch.setattr(channels, "list_all", lambda: [{"id": cid}])
    learner = self_learn.SelfLearningController(store)
    for i in range(5):
        row = _snapshot(store, f"prior-{i}", 168, i + 1, diagnostics=[{"likely_cause": "pacing_lull"}] if kind == "playbook" else [])
        if kind == "playbook":
            store.enqueue(f"{horizons.POSTMORTEM}:{row['id']}", {}, job_id=row["id"])
            store.finish(store.claim(f"{horizons.POSTMORTEM}:{row['id']}"))
    if kind == "guideline":
        experiments.conclude_experiment(_winning_title(store), store=store)
    record, = learner.propose(cid, "yt")
    assert not learner.propose(cid, "yt")
    assert learner.promote(record, now=20) is None
    autonomy.set_autonomy_enabled(True)
    prefs.save({"AUTONOMY_LEARNING": True, "AUTONOMY_REGRESSION_PCT": 20})
    promoted = learner.promote(record, now=20)
    trial = promoted["eval_json"]
    assert promoted["status"] == "active" and not trial["problems"] and len(trial["baseline_ids"]) == 5
    if kind == "guideline":
        assert trial["rule"] in guidelines.get(trial["gid"])
        exposure = {"kit": {trial["gid"]: trial["applied"]["v"]}}
    else:
        assert trial["rule"] in playbook.for_prompt(cid)
        exposure = {"script_lessons": playbook.trial_exposures(cid, playbook.for_prompt(cid))}
    for i in range(3):
        _snapshot(store, f"unexposed-{i}", 168, 30 + i, ctr=.01, apv=15)
    assert learner.check_and_rollback("yt") == []
    for i in range(3):
        _snapshot(store, f"live-{i}", 168, 40 + i, ctr=.01, apv=15, exposure=exposure)
    rolled, = learner.check_and_rollback("yt")
    assert rolled["status"] == "rolled_back" and len(rolled["eval_json"]["rollback"]["snapshot_ids"]) == 3
    assert learner.check_and_rollback("yt") == []
    if kind == "guideline":
        assert trial["rule"] not in guidelines.get(trial["gid"])
    else:
        assert trial["rule"] not in playbook.for_prompt(cid)


@pytest.mark.parametrize("remove", [False, True])
def test_removed_or_disabled_lesson_ends_trial_without_exposures(studio, store, remove):
    autonomy.set_autonomy_enabled(True)
    prefs.save({"AUTONOMY_LEARNING": True})
    applied = playbook.promote_trial("profile", "trial", "pacing", "Use shorter pauses.", "Evidence", shape="both")
    store.create(self_learn.TABLE, record_id="trial", source=self_learn.SOURCE, category="yt", title="Trial",
                 description="A trial superseded by its creator", status="active",
                 eval_json={"channel": "yt", "profile": "profile", "kind": "playbook", "applied": applied})
    learner = self_learn.SelfLearningController(store)
    if remove:
        playbook.remove("profile", "trial")
    else:
        playbook.update("profile", "trial", active=False)
    ended, = learner.check_and_rollback("yt")
    assert ended["status"] == "superseded"
    assert learner.check_and_rollback("yt") == []


def test_failed_offline_eval_does_not_amend_guidelines(studio, store, monkeypatch, tmp_path):
    monkeypatch.setattr(channels, "list_all", lambda: [{"id": "profile"}])
    monkeypatch.setattr(guidelines, "DIR", tmp_path / "guidelines")
    monkeypatch.setattr(evaluate, "problems", lambda *args: ["fixture failed"])
    autonomy.set_autonomy_enabled(True)
    prefs.save({"AUTONOMY_LEARNING": True})
    experiments.conclude_experiment(_winning_title(store), store=store)
    learner = self_learn.SelfLearningController(store)
    record, = learner.propose("profile", "yt")
    got = learner.promote(record)
    assert got["status"] == "rejected" and got["eval_json"]["problems"] == ["fixture failed"]
    assert guidelines.version("youtube.kit") == 0


def test_healthy_trial_completes_after_eight_exposures(studio, store, monkeypatch, tmp_path):
    monkeypatch.setattr(channels, "list_all", lambda: [{"id": "profile"}])
    monkeypatch.setattr(guidelines, "DIR", tmp_path / "guidelines")
    autonomy.set_autonomy_enabled(True)
    prefs.save({"AUTONOMY_LEARNING": True})
    for i in range(5):
        _snapshot(store, f"prior-{i}", 168, i + 1)
    experiments.conclude_experiment(_winning_title(store), store=store)
    learner = self_learn.SelfLearningController(store)
    proposal, = learner.propose("profile", "yt")
    trial = learner.promote(proposal, now=20)["eval_json"]
    for i in range(8):
        _snapshot(store, f"live-{i}", 168, 21 + i, exposure={"kit": {trial["gid"]: trial["applied"]["v"]}})
    assert learner.check_and_rollback("yt") == []
    assert learner.status("yt")[0]["status"] == "retained"
    assert trial["rule"] in guidelines.get(trial["gid"])
