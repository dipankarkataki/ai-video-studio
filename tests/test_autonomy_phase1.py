"""Durable draft commissioning, provider guardrails and restart-safe YouTube jobs."""
import json
from types import SimpleNamespace

import pytest

from app import pipeline
from app.api import autopilot, grow
from app.api.projects import create_project
from app.api.schemas import NewProject
from app.core import config, costs
from app.core.errors import BudgetStop, NeedsYou
from app.db.autonomy import AutonomyStore
from app.pipeline import images, jobs, saved
from app.studio import autonomy, channels, ideas, paid_steps, prefs, storage, uploader, youtube


def test_local_store_persists_records_and_limited_job_retries(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(config, "ROOT", tmp_path)
    store = AutonomyStore()
    row = store.create("upgrade_proposals", source="doctor", category="settings", title="Proposal",
                       description="Local only", status="open", eval_json={"checks": ["review"]})
    assert AutonomyStore().get("upgrade_proposals", row["id"]) == row
    assert store.update("upgrade_proposals", row["id"], status="reviewed")["status"] == "reviewed"
    assert store.list("upgrade_proposals", status="reviewed")[0]["eval_json"] == {"checks": ["review"]}
    assert store.delete("upgrade_proposals", row["id"])
    assert store.get("upgrade_proposals", row["id"]) is None
    with pytest.raises(ValueError, match="Unknown autonomy table or column"):
        store.list("upgrade_proposals", unknown=True)

    assert store.claim("commission") is None
    store.enqueue("commission", {"idea": "owl"}, job_id="first", max_attempts=2)
    assert store.enqueue("commission", {}, job_id="first") is None
    job = AutonomyStore().claim("commission")
    assert (job["id"], job["attempts"], job["payload_json"]) == ("first", 1, {"idea": "owl"})
    assert store.claim("commission") is None
    assert store.finish(job, error="temporary", retry=True)
    second = store.claim("commission")
    assert second["attempts"] == 2
    assert not store.finish(job)
    assert store.finish(second, error="again", retry=True)
    assert store.get("autonomy_jobs", "first")["status"] == "failed"
    assert store.claim("commission") is None


def test_operator_kill_switch_and_provider_reservations(studio, monkeypatch):
    monkeypatch.delenv("AUTONOMY_ENABLED", raising=False)
    assert not autonomy.is_autonomy_enabled()
    monkeypatch.setenv("AUTONOMY_ENABLED", "true")
    assert autonomy.is_autonomy_enabled()
    autonomy.set_autonomy_enabled(False)
    assert not autonomy.is_autonomy_enabled()
    storage.create_project("draft", {"autonomy_job": "job", "settings": {}})
    token = costs.project.set("draft")
    unattended = costs.autonomy_spend.set(True)
    try:
        with pytest.raises(NeedsYou, match="disabled"):
            costs.reserve("text", 0.2)
        autonomy.set_autonomy_enabled(True)
        monkeypatch.setattr(config, "STILLS_MODE", True)
        prefs.save({"AUTONOMY_DAILY_USD": 1, "AUTONOMY_MONTHLY_USD": 2, "BUDGET_STOP": False})
        costs.autonomy_spend.set(False)
        paid_steps.approve("draft", "other", 5, confirm=True)      # your yes for the step; the ceilings still hold
        costs.autonomy_spend.set(True)
        costs.reserve("text", 0.8)
        with pytest.raises(BudgetStop, match="daily spending ceiling"):
            costs.reserve("text", 0.3)
        prefs.save({"AUTONOMY_DAILY_USD": 2, "AUTONOMY_MONTHLY_USD": 1})
        with pytest.raises(BudgetStop, match="monthly spending ceiling"):
            costs.reserve("text", 0.3)
        assert len(list(costs.entries())) == 1
    finally:
        costs.autonomy_spend.reset(unattended)
        costs.project.reset(token)


def test_manual_job_on_commissioned_video_runs_with_autonomy_disabled(studio):
    autonomy.set_autonomy_enabled(False)
    storage.create_project("draft", {"autonomy_job": "job", "settings": {}, "stage": "script"})
    started = []

    def work():
        costs.reserve("text", 0.01)
        started.append(True)

    assert jobs.submit("draft", "manual test", work)
    studio.wait("draft")
    assert started == [True]
    assert storage.load("draft")["job"]["state"] == "done"


def test_commission_respects_capacity_spend_and_rank(studio, tmp_path, monkeypatch):
    store = AutonomyStore(tmp_path / "autonomy.db")
    monkeypatch.setattr(config, "STILLS_MODE", True)
    monkeypatch.setattr(channels, "get", lambda cid: {"id": cid, "name": "Studio"})
    monkeypatch.setattr(ideas, "load", lambda cid: {"ideas": [{"id": iid} for iid in ("first", "second")]})
    monkeypatch.setattr(ideas, "get", lambda iid: {"id": iid, "profile": "profile", "state": "done",
                        "idea": {"kind": "history", "genre": "history"}, "video": {"minutes": 1}})
    monkeypatch.setattr(autonomy.preflight, "new_video",
                        lambda *a: {"remaining": [0.2, 0.3, 0.4], "largest_hold": 0.2})

    def approve(iid, minutes, *, autonomy_job):
        assert iid == autonomy_job == "first" and minutes == 1
        storage.create_project("commissioned", {"autonomy_job": autonomy_job, "stage": "research",
                                               "settings": {"autopilot": True}})
        return "commissioned"

    monkeypatch.setattr(ideas, "approve", approve)
    autonomy.set_autonomy_enabled(False)
    assert autonomy.commission_next_video("profile", store) is None
    assert not store.list("autonomy_jobs")
    autonomy.set_autonomy_enabled(True)
    prefs.save({"AUTONOMY_DAILY_USD": 0.1})
    with pytest.raises(BudgetStop, match="daily spending ceiling"):
        autonomy.commission_next_video("profile", store)
    assert not store.list("autonomy_jobs")
    prefs.save({"AUTONOMY_DAILY_USD": 1})
    assert autonomy.commission_next_video("profile", store) == "commissioned"
    job = store.get("autonomy_jobs", "first")
    assert job["status"] == "done" and job["project_slug"] == "commissioned"
    assert autonomy.commission_next_video("profile", store) is None


def test_commission_skips_unaffordable_ideas_and_profiles(studio, tmp_path, monkeypatch):
    store = AutonomyStore(tmp_path / "autonomy.db")
    monkeypatch.setattr(config, "STILLS_MODE", True)
    monkeypatch.setattr(channels, "get", lambda cid: {"id": cid})
    monkeypatch.setattr(channels, "list_all", lambda: [{"id": "first"}, {"id": "second"}])
    monkeypatch.setattr(autonomy, "AutonomyStore", lambda: store)
    story = {"kind": "history", "genre": "history"}
    costly = {"id": "costly", "idea": story, "video": {"minutes": 2}}
    cheap = {"id": "cheap", "idea": story, "video": {"minutes": 1}}
    monkeypatch.setattr(autonomy, "_candidates", lambda cid, store: [costly] if cid == "first" else [costly, cheap])
    monkeypatch.setattr(autonomy.preflight, "new_video",
                        lambda minutes, *a: {"remaining": [minutes] * 3, "largest_hold": 0})
    picked = []
    monkeypatch.setattr(ideas, "approve", lambda iid, *a, **kw: picked.append(iid) or "commissioned")
    autonomy.set_autonomy_enabled(True)
    prefs.save({"AUTONOMY_DAILY_USD": 1.5})
    autonomy.AutonomyScheduler().tick()
    assert picked == ["cheap"]
    assert store.get("autonomy_jobs", "costly") is None


def _project():
    return {"topic": "An owl", "stage": "done", "autonomy_job": "draft",
            "settings": {"story_mode": "factual", "autopilot": True},
            "research": {"sufficient": True, "facts": ["owl"]},
            "script_version": 1, "script": {"scenes": [{"shots": [
                {"id": "s1", "image_status": "done", "qa": {"checked": True, "ok": True, "problems": []}}]}]},
            "review": {"version": 1, "issues": [], "release_issues": []},
            "final": {"video": "publish/final.mp4", "checks": [{"name": n, "ok": True} for n in autopilot.MUST_PASS]}}


def test_manual_script_edit_invalidates_release_review(studio):
    from app.api import approvals

    project = _project()
    project["stage"] = "script"
    storage.create_project("edited", project)
    assert autopilot._script_gate(storage.load("edited")) is None
    approvals.edit_script("edited", approvals.ScriptEdit(scenes=[{"narration_hi": "New narration"}]))
    assert autopilot._script_gate(storage.load("edited")) == "The current script draft needs a completed review."


def test_saving_an_unchanged_script_keeps_its_review(studio):
    from app.api import approvals

    project = _project()
    project["stage"] = "script"
    project["script"] = {"title_hi": "Owl", "scenes": [{"id": 1, "narration_hi": "An owl hunts", "visual_en": "owl",
                                                         "characters": [], "fact_ids": [], "space": "none", "words": [1]}]}
    storage.create_project("same", project)
    approvals.edit_script("same", approvals.ScriptEdit(title_hi="Owl", scenes=[
        {"narration_hi": "An owl hunts", "visual_en": "owl", "characters": [], "fact_ids": []}]))
    assert autopilot._script_gate(storage.load("same")) is None


def test_saving_a_script_that_renumbers_scenes_drops_its_review(studio):
    from app.api import approvals

    project = _project()
    project["stage"] = "script"
    project["script"] = {"scenes": [{"id": 2, "narration_hi": "An owl hunts", "visual_en": "owl", "characters": [],
                                     "fact_ids": [], "space": "none"}]}
    storage.create_project("gaps", project)
    approvals.edit_script("gaps", approvals.ScriptEdit(scenes=[
        {"narration_hi": "An owl hunts", "visual_en": "owl", "characters": [], "fact_ids": []}]))
    assert "review" not in storage.load("gaps")


def test_restored_step_without_origin_flag_stays_unattended_on_commissioned_video(studio, monkeypatch):
    from app.pipeline import jobs, saved

    storage.create_project("old", _project())
    entry = {"id": "e1", "name": "images", "priority": 1, "state": "held"}
    seen = []
    monkeypatch.setattr(saved, "take_waiting", lambda slug, only=None: [entry])
    monkeypatch.setattr(saved, "rebuild", lambda e: object())
    monkeypatch.setattr(jobs, "_still_needed", lambda slug, call: True)
    monkeypatch.setattr(jobs, "submit", lambda slug, name, call: seen.append(costs.autonomy_spend.get()))
    jobs.requeue("old")
    entry["priority"] = 0
    jobs.requeue("old")
    assert seen == [True, False]


def test_release_gate_passes_only_fresh_complete_verification():
    draft = _project()
    assert autopilot.evaluate_release_gate(draft) is None
    draft["settings"]["story_mode"] = "fiction"
    draft["research"] = {"skipped": True}
    assert autopilot.evaluate_release_gate(draft) is None
    draft["settings"]["story_mode"] = "factual"
    assert "research" in autopilot.evaluate_release_gate(draft)
    draft = _project()
    draft["review"]["release_issues"] = [{"category": "facts", "severity": "important"}]
    assert "unresolved" in autopilot.evaluate_release_gate(draft)
    draft = _project()
    draft["script_version"] = 2
    assert "completed review" in autopilot.evaluate_release_gate(draft)
    draft = _project()
    draft["final"]["checks"].pop()
    assert "verification" in autopilot.evaluate_release_gate(draft)
    assert autopilot.evaluate_release_gate({})


@pytest.mark.parametrize("qa", [{}, {"ok": True, "checked": False}, {"ok": False, "checked": True,
                                                                 "problems": [{"kind": "duplicate"}]}])
def test_unchecked_or_failed_pictures_block_release_and_progress(studio, qa):
    draft = _project()
    storage.all_shots(draft)[0]["qa"] = qa
    assert "Picture Inspector" in autopilot.evaluate_release_gate(draft)
    autonomy.set_autonomy_enabled(True)
    draft["stage"] = "images"
    assert "Picture Inspector" in autopilot.blocker(draft)


def test_upload_route_saves_and_reconstructs_approved_call(studio, monkeypatch):
    storage.create_project("draft", _project())
    queued = []
    monkeypatch.setattr(uploader, "destination", lambda d: {"id": "account", "title": "Studio", "can_upload": True})
    monkeypatch.setattr(pipeline, "submit", lambda slug, name, call: queued.append(saved.add(slug, name, call, 0)))
    assert grow.upload("draft", grow.UploadBody(privacy="unlisted")) == {"ok": True, "destination": "Studio"}
    entry = saved.entries("draft")[0]
    call = saved.rebuild(json.loads(json.dumps(entry)))
    assert call.op == saved.UPLOAD and call.args[:2] == ["draft", "unlisted"]
    assert call.kwargs == {"expected_channel": "account", "expected_video": "publish/final.mp4"}
    assert saved.rebuild({**entry, "op": "app.studio.uploader:upload"}) is None
    restored = []
    monkeypatch.setattr(jobs, "submit", lambda slug, name, call: restored.append((slug, name, call)))
    assert jobs.requeue("draft") == ["upload"]
    assert restored[0][2].same(entry)
    with pytest.raises(RuntimeError, match="no longer ready"):
        storage.update("draft", lambda d: d.update(stage="review"))
        call()


def test_continue_upload_uses_saved_publish_settings(studio, monkeypatch):
    draft = _project()
    draft["uploads"] = {"video": {"session": "saved", "status": {
        "privacyStatus": "private", "publishAt": "2099-01-01T13:05:00.000Z", "selfDeclaredMadeForKids": True}}}
    storage.create_project("draft", draft)
    queued = []
    monkeypatch.setattr(uploader, "destination", lambda d: {"id": "account", "title": "Studio", "can_upload": True})
    monkeypatch.setattr(pipeline, "submit", lambda slug, name, call: queued.append(call))
    grow.upload("draft", grow.UploadBody(resume=True))
    assert queued[0].args == ["draft", "private", "2099-01-01T13:05:00.000Z", True, None]
    assert queued[0].kwargs["expected_channel"] == "account"


def test_scheduler_queues_only_private_draft_to_linked_channel(studio, monkeypatch):
    draft = _project()
    draft["settings"]["channel_id"] = "profile"
    draft["job"] = {"state": "done"}
    storage.create_project("draft", draft)
    autonomy.set_autonomy_enabled(True)
    monkeypatch.setattr(config, "STILLS_MODE", True)
    monkeypatch.setattr(channels, "list_all", lambda: [])
    monkeypatch.setattr(channels, "get", lambda cid: {"id": cid, "name": "Studio"})
    monkeypatch.setattr(uploader, "destination", lambda d: {"id": "acct", "can_upload": True})
    queued = []
    monkeypatch.setattr(pipeline, "submit", lambda *a: queued.append(a))
    scheduler = autonomy.AutonomyScheduler()
    scheduler.tick()
    assert not queued
    monkeypatch.setattr(channels, "get", lambda cid: {"id": cid, "name": "Studio", "youtube_channel_id": "acct"})
    scheduler.tick()
    call = queued[0][2]
    assert call.args == ["draft", "private"] and call.kwargs["autonomous"] is True
    autonomy.set_autonomy_enabled(False)
    with pytest.raises(NeedsYou, match="disabled"):
        call()


def test_unattended_project_reaches_verified_final_with_live_queue(studio, monkeypatch):
    autonomy.set_autonomy_enabled(True)
    monkeypatch.setattr(config, "STILLS_MODE", True)
    monkeypatch.setattr(config, "ECONOMY_BATCHES", False)
    monkeypatch.setattr(images, "_same_as_other_shots", lambda *a: [])
    prefs.save({"AUTO_SCRIPT_REVIEW": False, "INSPECT_PICTURES": False})
    slug = create_project(NewProject(topic="An owl", genre="horror", duration_min=0.5, story_mode="fiction",
                                     autopilot=True), autonomy_job="idea")["slug"]
    draft = studio.wait(slug)
    assert draft["stage"] == "done", draft.get("autopilot_note")
    assert autopilot.evaluate_release_gate(draft) is None


def test_captions_send_multipart_srt_and_report_denial(tmp_path, monkeypatch):
    srt = tmp_path / "draft.srt"
    assert uploader.upload_captions("a", srt, "hi", "acct") == "skipped (no subtitles)"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nउल्लू\n", encoding="utf-8")
    monkeypatch.setattr(youtube, "_access", lambda cid: "test-access")
    responses = iter([201, 403])

    def post(url, *, params, data, timeout, headers):
        assert url == uploader.CAPTIONS_URL and params == {"uploadType": "multipart", "part": "snippet"}
        assert headers["Content-Type"].startswith("multipart/related")
        assert b'"videoId": "a"' in data and b'"language": "hi"' in data and srt.read_bytes() in data
        return SimpleNamespace(status_code=next(responses), json=lambda: {"error": {"message": "not allowed"}})

    monkeypatch.setattr(uploader.requests, "post", post)
    assert uploader.upload_captions("a", srt, "hi", "acct") == "set"
    assert uploader.upload_captions("a", srt, "hi", "acct") == "failed (403): not allowed"
