"""PE1.2: cost estimates are sensible, and making one changes nothing and spends nothing."""
import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import config, costs
from app.studio import preflight, prefs, storage

LOW, TYPICAL, HIGH = 0, 1, 2


def make(stage="images", shots=4, done=0, script=True, settings=None, **extra):
    """A project with one scene of `shots` shots, `done` of them already drawn."""
    slug = storage.create_project(storage.unique_slug("t"), {"topic": "t"})["slug"]

    def fn(d):
        d.update(stage=stage, settings={"duration_min": 1, "genre": "educational", "image_mode": "now",
                                        **(settings or {})}, **extra)
        if script:
            d["script"] = {"title_hi": "x", "characters": [{"id": "a", "name": "A", "ref_image": "r.png", "voice": "Kore"}],
                           "scenes": [{"id": 1, "narration_hi": "शब्द " * 40, "scene_duration": 16.0, "audio": "a.wav",
                                       "shots": [{"id": f"1{i}", "duration": 8,
                                                  "image_status": "done" if i < done else "pending",
                                                  "clip_status": "pending"} for i in range(shots)]}]}
    storage.update(slug, fn)
    return slug


def item(e, label):
    return next((i for s in e["stages"] for i in s["items"] if i["label"].startswith(label)), None)


def snapshot(*roots):
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for r in roots for p in Path(r).rglob("*") if p.is_file()}


@pytest.fixture
def setting(monkeypatch):
    real, chosen = prefs.value, {}
    monkeypatch.setattr(prefs, "value", lambda k: chosen.get(k, real(k)))
    return chosen.update


# ------------------------------------------------------------------ read-only

def test_an_estimate_changes_nothing_and_calls_nothing(studio, monkeypatch, tmp_path):
    from app import main
    slug = make(done=1)
    costs.record(config.GEMINI_IMAGE_MODEL, 1000, 1500, extra={"project": slug, "step": "images"})
    costs.reserve(config.GEMINI_TEXT_MODEL, 0.5)
    with TestClient(main.app, base_url="http://127.0.0.1:8000") as c:      # start-up may write; watch from after it
        for name in ("record", "reserve", "settle_hold", "open_request", "settle"):
            monkeypatch.setattr(costs, name, lambda *a, _n=name, **k: pytest.fail(f"an estimate called costs.{_n}"))
        monkeypatch.setattr(storage, "update", lambda *a: pytest.fail("an estimate wrote a project"))
        monkeypatch.setattr(prefs, "save", lambda *a: pytest.fail("an estimate saved a setting"))
        before = snapshot(tmp_path / slug, costs.DIR)
        settings_before = prefs.FILE.read_bytes() if prefs.FILE.exists() else None
        r = c.get(f"/api/projects/{slug}/estimate")
        assert r.status_code == 200 and r.json()["remaining"][TYPICAL] > 0
        assert c.get("/api/projects/no-such-video/estimate").status_code == 404
    preflight.estimate(slug)
    assert snapshot(tmp_path / slug, costs.DIR) == before          # project and ledger: byte for byte
    assert (prefs.FILE.read_bytes() if prefs.FILE.exists() else None) == settings_before


# ------------------------------------------------------------------ the numbers

def test_the_three_figures_are_ordered_and_add_up(studio):
    e = preflight.estimate(make(stage="voice", script=True, done=0))
    for row in [*e["stages"], *[i for s in e["stages"] for i in s["items"]], *e["scenes"]]:
        low, typical, high = row["cost"]
        assert 0 <= low <= typical <= high, row
    for i in range(3):
        assert e["remaining"][i] == pytest.approx(sum(s["cost"][i] for s in e["stages"]), abs=1e-3)
        assert sum(s["cost"][i] for s in e["scenes"]) <= e["remaining"][i] + 1e-6
        assert e["projected_total"][i] == pytest.approx(e["spent"]["total"] + e["remaining"][i], abs=1e-3)


def test_finished_work_is_not_estimated_again(studio):
    all_left = preflight.estimate(make(done=0))
    half = preflight.estimate(make(done=2))
    none = preflight.estimate(make(done=4, stage="review"))
    assert all_left["counts"]["pictures"] == 4 and half["counts"]["pictures"] == 2 and none["counts"]["pictures"] == 0
    assert item(none, "Pictures with") is None and item(none, "Voice lines") is None
    assert item(none, "YouTube title")                  # the publish kit is still to come
    assert none["from_scratch"][TYPICAL] > half["remaining"][TYPICAL] > none["remaining"][TYPICAL]
    done = preflight.estimate(make(done=4, stage="done"))
    assert done["remaining"] == [0, 0, 0]


def test_one_spare_take_of_every_picture_and_clip(studio, monkeypatch):
    monkeypatch.setattr(config, "STILLS_MODE", True)
    stills = preflight.estimate(make())
    assert item(stills, "AI video") is None and "clip" not in stills["units"]
    monkeypatch.setattr(config, "STILLS_MODE", False)
    e = preflight.estimate(make())
    one = 4 * 8 * config.VEO_PRICE_PER_SECOND
    assert item(e, "AI video")["cost"] == [pytest.approx(one), pytest.approx(one), pytest.approx(2 * one)]
    picture = item(e, "Pictures with")
    assert picture["units"] == 4
    assert picture["cost"][HIGH] >= 4 * (4 + preflight.SPARE_TAKES) * e["units"]["picture"]["cost"][HIGH] - 1e-3


def test_economy_pictures_are_half_price_on_the_first_draw(studio):
    now = preflight.estimate(make(settings={"image_mode": "now"}))
    eco = preflight.estimate(make(settings={"image_mode": "economy"}))
    saved = item(now, "Pictures with")["cost"][LOW] - item(eco, "Pictures with")["cost"][LOW]
    assert saved == pytest.approx(4 * now["units"]["picture"]["cost"][LOW] / 2, abs=1e-3)
    hold = next(s for s in eco["stages"] if s["id"] == "pictures")["largest_hold"]
    assert hold > 0


def test_before_a_script_it_is_rough_and_covers_every_step(studio):
    e = preflight.estimate(make(stage="research", script=False))
    assert e["rough"] and {s["id"] for s in e["stages"]} == {"research", "script", "voice", "pictures", "publish"}
    assert e["counts"]["pictures"] > 0 and e["remaining"][TYPICAL] > 0


def test_a_long_video_includes_parts_not_made_yet(studio):
    part = make(stage="done", done=4)
    main = storage.create_project("long", {"topic": "long"})["slug"]
    storage.update(main, lambda d: d.update(kind="series", stage="parts", settings={"duration_min": 30, "genre": "educational"},
                                            series={"n": 3, "research": True, "parts": [
        {"k": 1, "slug": part, "status": "done"}, {"k": 2, "slug": None}, {"k": 3, "slug": None}]}))
    costs.record("m", usd=1.25, extra={"project": part})
    e = preflight.estimate(main)
    assert [p["remaining"][TYPICAL] > 0 for p in e["parts"]] == [False, True, True] and e["rough"]
    assert e["spent"]["charged"] == 1.25
    assert {s["label"].split(" · ")[0] for s in e["limits"]["steps"]} <= {"Part 2", "Part 3"}
    assert e["remaining"][TYPICAL] == pytest.approx(sum(p["remaining"][TYPICAL] for p in e["parts"]), abs=1e-3)


# ------------------------------------------------------------------ prices come from the ledger

def test_assumed_until_the_ledger_has_enough_calls_and_the_current_model_first(studio):
    assert "Picture" not in preflight.estimate(make())["basis"]
    for _ in range(preflight.MIN_SAMPLES):
        costs.record("gemini-old-image", 1000, 1000, extra={"step": "images"})
    old = preflight.Prices().call("picture", TYPICAL)
    assert old == pytest.approx(costs.price("image", 1000, 1000))
    for _ in range(preflight.MIN_SAMPLES):
        costs.record(config.GEMINI_IMAGE_MODEL, 1000, 3000, extra={"step": "images"})
    assert preflight.Prices().call("picture", TYPICAL) == pytest.approx(costs.price("image", 1000, 3000))


def test_uncertain_holds_and_whole_batches_are_not_used_as_measurements(studio):
    for _ in range(8):
        costs.settle_hold(costs.reserve(config.GEMINI_IMAGE_MODEL, 9.0, extra={"step": "images"}), "uncertain")
        h = costs.reserve(config.GEMINI_IMAGE_MODEL, 9.0, extra={"step": "images", "items": 50})
        costs.settle_hold(h, "charged", 2.0, 50_000, 90_000)
    assert "picture" not in preflight.Prices().history


def test_spending_is_separate_from_the_estimate(studio):
    slug = make()
    costs.project.set(slug)
    costs.record(config.GEMINI_TEXT_MODEL, usd=1.0)
    costs.reserve(config.GEMINI_TEXT_MODEL, 2.0)                                   # no outcome yet
    req = costs.open_request("veo", 0.56, request_type="v", attempt=1, shot="9z", fingerprint="f")
    costs.settle(req, "confirmed_failure", True)                                   # a 429: counted, not certain
    costs.project.set(None)
    e = preflight.estimate(slug)
    assert e["spent"] == {"charged": 1.0, "uncertain": pytest.approx(2.56), "total": pytest.approx(3.56)}


# ------------------------------------------------------------------ limits

def test_the_default_limits_are_reported_and_off(studio):
    lim = preflight.estimate(make())["limits"]
    assert lim["enforced"] is False and lim["job_limit"] == 25 and "only warn" in lim["note"]


def test_job_and_month_verdicts(studio, setting):
    slug = make()
    setting({"BUDGET_STOP": True, "MAX_JOB_USD": 1000, "MONTHLY_BUDGET_USD": 1000})
    lim = preflight.estimate(slug)["limits"]
    assert lim["enforced"] and lim["month"]["verdict"] == "fits" and {s["verdict"] for s in lim["steps"]} == {"fits"}
    setting({"MAX_JOB_USD": 0.001, "MONTHLY_BUDGET_USD": 0.001})
    lim = preflight.estimate(slug)["limits"]
    assert all(s["verdict"] == "expected to pass the job limit" for s in lim["steps"])
    assert lim["month"]["verdict"] == "expected to pass it"
    costs.record("m", usd=1)
    assert preflight.estimate(slug)["limits"]["month"]["verdict"] == "already passed"
    setting({"MONTHLY_BUDGET_USD": 0, "MAX_JOB_USD": 0})
    lim = preflight.estimate(slug)["limits"]
    assert lim["month"]["verdict"] == "no monthly budget" and lim["steps"] == []


def test_the_next_call_must_fit_not_only_its_likely_cost(studio, setting):
    """The gate holds the worst case of a call, so a step can stop although its expected cost fits."""
    slug = make()
    stage = next(s for s in preflight.estimate(slug)["stages"] if s["id"] == "publish")
    setting({"MAX_JOB_USD": stage["largest_hold"] * 0.9})
    assert stage["cost"][TYPICAL] < stage["largest_hold"] * 0.9
    step = next(s for s in preflight.estimate(slug)["limits"]["steps"] if s["id"] == "publish")
    assert step["verdict"] == "expected to pass the job limit"


def test_an_ai_clip_step_says_how_far_it_gets(studio, setting, monkeypatch):
    monkeypatch.setattr(config, "STILLS_MODE", False)
    setting({"MAX_JOB_USD": 1.2})
    step = next(s for s in preflight.estimate(make(done=4, stage="clips"))["limits"]["steps"] if s["id"] == "clips")
    assert step["clips_before_pause"] == int(1.2 // (8 * config.VEO_PRICE_PER_SECOND))


def test_it_matches_what_a_real_run_still_has_to_do(studio):
    """After the studio has made a video up to review, only the publish kit is still to be paid for."""
    from app.api import projects
    from app.api.schemas import NewProject
    slug = projects.create(NewProject(topic="estimate run", duration_min=0.5, research=False))["slug"]
    studio.wait(slug)
    before = preflight.estimate(slug)
    studio.to_review(slug)
    after = preflight.estimate(slug)
    assert {s["id"] for s in before["stages"]} >= {"voice", "pictures", "publish"}
    assert [s["id"] for s in after["stages"]] == ["publish"]
