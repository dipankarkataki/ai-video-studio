"""DQ.4: the production report before final approval. A deliberately broken video is reported as not ready."""
import pytest

from app.api import approvals
from app.studio import readiness, storage
from conftest import IMAGE_CALLS, TTS_CALLS
from test_pe31 import web  # noqa: F401 - a pytest fixture
from test_pe51 import voiced  # noqa: F401 - a pytest fixture
from test_takes import contents
# ruff: noqa: F811


@pytest.fixture
def review(studio, voiced):
    """A video at the review step."""
    for step in (approvals.approve_voice, approvals.approve_test_image, approvals.approve_images):
        step(voiced)
        studio.wait(voiced)
    if storage.load(voiced)["stage"] != "review":
        approvals.use_stills(voiced)
        studio.wait(voiced)
    assert storage.load(voiced)["stage"] == "review"
    return voiced


def report(slug):
    return readiness.report(storage.load(slug))


def blockers(slug) -> str:
    return " | ".join(f"{i['area']}: {i['title']} {' '.join(i['details'])}" for i in report(slug)["items"] if i["state"] == "blocker")


def edit(slug, fn):
    storage.update(slug, lambda d: (fn(d), None)[1])


def passing(slug):
    edit(slug, lambda d: d["final"].update(checks=[{"name": "Plays / decodes", "ok": True, "detail": "ok"}], stale=False))


def test_a_sound_video_is_ready_and_reading_costs_nothing(review, web):
    passing(review)
    calls, before = (len(TTS_CALLS), len(IMAGE_CALLS)), contents(review)
    r = web.get(f"/api/projects/{review}/readiness").json()
    assert r["ready"] and r["blockers"] == 0 and any(i["area"] == "Video" and i["state"] == "ok" for i in r["items"])
    assert (len(TTS_CALLS), len(IMAGE_CALLS)) == calls and contents(review) == before
    assert [i["state"] for i in r["items"]] == sorted((i["state"] for i in r["items"]), key=["blocker", "look", "ok"].index)
    assert web.get("/api/projects/nope/readiness").status_code == 404


@pytest.mark.parametrize("break_it, says", [
    (lambda d: d["final"].update(stale=True), "older than your latest changes"),
    (lambda d: d["final"]["checks"].append({"name": "No black frames", "ok": False, "detail": "3.0-4.0s"}), "No black frames: 3.0-4.0s"),
    (lambda d: d["final"].update(checks=[]), "has not been checked"),
    (lambda d: d.update(final=None), "no finished review copy"),
    (lambda d: d["final"].update(video="publish/gone.mp4"), "no finished review copy"),
    (lambda d: d["script"]["scenes"][0]["shots"][0].update(image=None), "have no picture"),
    (lambda d: d["script"]["scenes"][0]["shots"][0].update(image="images/gone.png"), "have no picture"),
    (lambda d: d["script"]["scenes"][0].update(audio=None), "have no voice recording"),
])
def test_a_broken_video_is_not_ready(review, break_it, says):
    passing(review)
    edit(review, break_it)
    r = report(review)
    assert not r["ready"] and r["blockers"] >= 1 and says in blockers(review), blockers(review)


def test_a_damaged_video_file_fails_its_own_checks(studio, review):
    final = storage.load(review)["final"]["video"].split("?")[0]
    (storage.project_dir(review) / final).write_bytes(b"")
    assert "no finished review copy" in blockers(review)


def test_open_points_are_listed_without_blocking(review):
    passing(review)

    def open_points(d):
        d["review"] = {"version": d.get("script_version"), "at": 1, "issues": [{"scene_id": 1, "severity": "important", "problem": "weak hook"}]}
        d["script"]["scenes"][0]["shots"][0]["qa"] = {"ok": False, "checked": True,
                                                      "problems": [{"kind": "out_of_place", "detail": "a car"}]}
        for sh in d["script"]["scenes"][0]["shots"][:2]:
            sh.update(shot_type="wide", angle="low", people_in_frame=[])
        d["speech_check"] = {"at": 1, "stamp": "old", "flagged": [], "lines": 3}
    edit(review, open_points)
    r = report(review)
    text = " | ".join(f"{i['area']}: {i['title']} {' '.join(i['details'])}" for i in r["items"] if i["state"] == "look")
    assert r["ready"] and r["look"] >= 3
    assert "weak hook" in text and "a car" in text and "recordings changed since it ran" in text
    edit(review, lambda d: d["review"].update(version=99))
    assert any("earlier draft" in i["title"] for i in report(review)["items"])


def test_a_length_other_than_asked_for_is_only_worth_a_look(review):
    passing(review)
    edit(review, lambda d: d["final"]["checks"].append({"name": "Runtime vs requested", "ok": False, "detail": "5s vs 30s"}))
    r = report(review)
    assert r["ready"] and any(i["state"] == "look" and "Runtime vs requested" in i["title"] for i in r["items"])


def test_a_video_with_nothing_yet_says_so(studio):
    storage.create_project("empty", {"topic": "x"})
    r = readiness.report(storage.load("empty"))
    assert not r["ready"] and {i["area"] for i in r["items"] if i["state"] == "blocker"} == {"Video", "Script"}
