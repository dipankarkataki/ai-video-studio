"""F1 recovery: a picture that was paid for is never asked for again, whatever state the batch ended in and wherever
the studio was interrupted.

Pictures are counted at the last step before the network, with the real gemini.image, and the picture memory is wiped
before every resume, so nothing here depends on it. Economy is switched off, as shipped. The batch service is faked."""
import io
import shutil

import httpx2 as httpx
import pytest
from PIL import Image

from app.ai import batch_images, gemini, picture_memory
from app.core import cancel, config, costs
from app.core.errors import BudgetStop
from app.pipeline import economy, images
from app.studio import storage
from test_budget import near
from test_economy import (ONE, Killed, all_done, draw_now, drawn, google, job, kept, open_charges, record, resume,  # noqa: F401
                          restart, shots, to_test_image, until_idle, waiting, web)
# ruff: noqa: F811 - the imported names are pytest fixtures

REAL_IMAGE = gemini.image            # taken before any fixture replaces it
ENDED = ["JOB_STATE_FAILED", "JOB_STATE_EXPIRED", "JOB_STATE_CANCELLED", "JOB_STATE_PARTIALLY_SUCCEEDED"]


@pytest.fixture
def asked(studio, google, monkeypatch):
    """Every new picture request, as the shot's file name. Switch `on()` once the batch is out."""
    sent = []

    def draw(prompt, out, refs, aspect, edit, size):
        sent.append(out.stem)
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 36), (5, 5, 5)).save(out)

    class Asked(list):
        def on(self):
            monkeypatch.setattr(config, "ECONOMY_BATCHES", False)
            monkeypatch.setattr(gemini, "image", REAL_IMAGE)
            monkeypatch.setattr(gemini, "_draw_image", draw)
    result = Asked()
    sent = result
    return result


def again(slug):
    """Resume with nothing remembered."""
    shutil.rmtree(picture_memory.DIR, ignore_errors=True)
    resume(slug)


def stems(slug, ids):
    return {storage.shot_stem(shots(slug)[i]) for i in ids}


def checking_stops_after(monkeypatch, n):
    """The budget stops the step after n pictures have been checked. Returns how to lift it."""
    real, done = images.inspect_and_fix, []

    def check(*a):
        if len(done) >= n:
            raise BudgetStop("month", "the budget")
        done.append(1)
        return real(*a)
    monkeypatch.setattr(images, "inspect_and_fix", check)
    return lambda: monkeypatch.setattr(images, "inspect_and_fix", real)


def charge(slug):
    return [(u["outcome"], u["usd"]) for u in costs.uncertain() if u["project"] == slug]


def held(slug):
    (outcome, usd), = [c for c in charge(slug) if c[0] == "batch-open"]
    return usd


def as_old_record(slug):
    storage.update(slug, lambda d: d.__setitem__("image_batch", {"name": "batches/1", "ids": d["image_batch"]["ids"],
                                                                  "at": d["image_batch"]["at"]}))


# ------------------------------------------------------------------ results of a batch that did not succeed

@pytest.mark.parametrize("state", ENDED)
def test_results_of_an_unsuccessful_batch_are_used_and_only_the_missing_drawn(studio, google, drawn, asked, state):
    slug, ids = waiting(studio, google, drawn)
    bound = held(slug)
    google.state, google.partial, google.omit = state, True, set(ids[2:])
    asked.on()
    again(slug)
    assert job(slug)["state"] == "paused" and "2 picture(s) missing" in job(slug)["message"] and asked == []
    assert all(shots(slug)[i]["image_status"] == "done" for i in ids[:2]) and record(slug) is None
    assert charge(slug) == [("uncertain", near(bound))]          # nothing released on a guess
    again(slug)
    assert set(asked) == stems(slug, ids[2:]) and len(asked) == 2 and len(google.sent) == 1
    all_done(slug)
    assert [c for c in charge(slug) if c[1] == near(bound)] == [("uncertain", near(bound))]


@pytest.mark.parametrize("state", ENDED)
def test_an_unsuccessful_batch_with_every_picture_needs_nothing_more(studio, google, drawn, asked, state):
    slug, ids = waiting(studio, google, drawn)
    google.state, google.partial = state, True
    asked.on()
    again(slug)
    assert job(slug)["state"] == "done" and asked == [] and len(google.sent) == 1 and open_charges(slug) == []
    all_done(slug)


def test_an_unreadable_picture_counts_as_missing_and_the_rest_are_kept(studio, google, drawn, asked, monkeypatch):
    slug, ids = waiting(studio, google, drawn)
    google.state, google.partial = "JOB_STATE_FAILED", True
    real = batch_images.results
    monkeypatch.setattr(batch_images, "results", lambda n: {**real(n), ids[0]: b"not a picture", ids[1]: "error: x"})
    asked.on()
    again(slug)
    again(slug)
    assert set(asked) == stems(slug, ids[:2]) and len(asked) == 2
    all_done(slug)


@pytest.mark.parametrize("state", ["JOB_STATE_FAILED", "JOB_STATE_SUCCEEDED"])
def test_results_that_cannot_be_read_draw_nothing(studio, google, drawn, asked, monkeypatch, state):
    slug, ids = waiting(studio, google, drawn)
    google.state, google.partial = state, True
    real = batch_images.results

    def broken(n):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(batch_images, "results", broken)
    asked.on()
    for _ in range(2):
        again(slug)
        assert job(slug)["state"] in ("paused", "error") and asked == [] and record(slug)["ids"] == ids
    monkeypatch.setattr(batch_images, "results", real)
    again(slug)
    assert asked == [] and len(google.sent) == 1
    all_done(slug)


# ------------------------------------------------------------------ cancelling

def test_what_a_cancelled_batch_had_made_is_not_drawn_again(studio, google, drawn, asked, web):
    google.state = "JOB_STATE_RUNNING"
    slug, ids = waiting(studio, google, drawn)
    google.partial, google.omit = True, set(ids[2:])
    asked.on()
    shutil.rmtree(picture_memory.DIR, ignore_errors=True)
    draw_now(web, slug)
    assert google.cancelled == ["batches/1"] and job(slug)["state"] == "done", job(slug)
    assert set(asked) == stems(slug, ids[2:]) and len(asked) == 2 and len(google.sent) == 1
    all_done(slug)


def test_nothing_is_redrawn_until_google_says_the_cancellation_is_over(studio, google, drawn, asked, web, monkeypatch):
    google.state = "JOB_STATE_RUNNING"
    slug, ids = waiting(studio, google, drawn)
    google.cancel_ends = False
    monkeypatch.setattr(cancel, "sleep", lambda s: None)
    asked.on()
    draw_now(web, slug)
    assert job(slug)["state"] == "paused" and "not finished cancelling" in job(slug)["message"]
    assert asked == [] and record(slug)["ids"] == ids
    google.state, google.partial = "JOB_STATE_CANCELLED", True      # it ends after all, with its pictures
    again(slug)
    assert job(slug)["state"] == "done" and asked == [] and record(slug) is None
    all_done(slug)


# ------------------------------------------------------------------ interrupted while collecting or checking

@pytest.mark.parametrize("legacy", [False, True], ids=["new record", "old record"])
@pytest.mark.parametrize("checked", [0, 2], ids=["before any check", "half checked"])
def test_stopped_while_checking_then_resumed(studio, google, drawn, asked, monkeypatch, legacy, checked):
    slug, ids = waiting(studio, google, drawn)
    if legacy:
        as_old_record(slug)
    asked.on()
    lift = checking_stops_after(monkeypatch, checked)
    again(slug)
    assert job(slug)["state"] == "paused" and record(slug) is None
    unchecked = [i for i in ids if shots(slug)[i]["image_status"] != "done"]
    assert len(unchecked) == len(ids) - checked
    marks = [shots(slug)[i].get("batch_picture") for i in unchecked]
    for _ in range(2):
        again(slug)                                                               # still over budget
        assert asked == []
    lift()
    again(slug)
    assert job(slug)["state"] == "done" and asked == [] and len(google.sent) == 1
    assert all(m and m["fp"] for m in marks)                  # it was written on the shot itself
    assert not any(s.get("batch_picture") for s in shots(slug).values())
    assert costs.video_counted(slug) == near(len(ids) * ONE)
    all_done(slug)


def kill_at(monkeypatch, owner, name, call, before=True):
    """The process dies on the `call`-th use of owner.name, before or just after it does its work."""
    real, seen = getattr(owner, name), []

    def fn(*a, **k):
        seen.append(1)
        if len(seen) == call:
            if not before:
                real(*a, **k)
            raise Killed()
        return real(*a, **k)
    monkeypatch.setattr(owner, name, fn)
    return lambda: monkeypatch.setattr(owner, name, real)


KILLS = {"while downloading": (batch_images, "results", 1, True),
         "after downloading, before writing": (batch_images, "save_png", 1, True),
         "picture written, not yet recorded": (batch_images, "save_png", 2, False),
         "recorded, next one not written": (economy, "_mark", 2, True),
         "all recorded, batch not yet closed": (economy, "_close", 1, True),
         "batch closed, nothing checked": (images, "_finish_shot", 1, True),
         "halfway through checking": (images, "_finish_shot", 3, True)}


@pytest.mark.parametrize("where", KILLS)
def test_killed_at_any_point_of_the_collection(studio, google, drawn, asked, monkeypatch, where):
    slug, ids = waiting(studio, google, drawn)
    asked.on()
    lift = kill_at(monkeypatch, *KILLS[where])
    again(slug)
    lift()
    restart()
    again(slug)
    assert job(slug)["state"] == "done", job(slug)
    assert asked == [] and len(google.sent) == 1 and record(slug) is None and open_charges(slug) == []
    all_done(slug)


def test_a_half_written_picture_never_takes_the_real_name(tmp_path, monkeypatch):
    png = io.BytesIO()
    Image.new("RGB", (16, 9)).save(png, "PNG")

    def dies(self, path, *a, **k):
        open(path, "wb").write(b"\x89PNG half")
        raise Killed()
    target = tmp_path / "a.png"
    monkeypatch.setattr(Image.Image, "save", dies)
    with pytest.raises(Killed):
        batch_images.save_png(png.getvalue(), target)
    assert not target.exists()


def test_a_collected_picture_is_never_sent_in_a_new_batch(studio, google, drawn, monkeypatch):
    slug, ids = waiting(studio, google, drawn)
    lift = checking_stops_after(monkeypatch, 0)
    resume(slug)
    lift()
    storage.update(slug, lambda d: d["settings"].__setitem__("image_mode", "economy"))     # Economy on again
    drawn.clear()
    again(slug)
    assert len(google.sent) == 1 and drawn == [] and job(slug)["state"] == "done"


def test_a_collected_picture_whose_shot_changed_is_kept_before_a_new_one_is_drawn(studio, google, drawn, asked,
                                                                                  monkeypatch):
    slug, ids = waiting(studio, google, drawn)
    asked.on()
    lift = checking_stops_after(monkeypatch, 0)
    again(slug)
    lift()
    storage.update(slug, lambda d: storage.find_shot(d, ids[0]).__setitem__("image_prompt_en", "quite different"))
    again(slug)
    assert asked == [storage.shot_stem(shots(slug)[ids[0]])] and len(kept(slug)) == 1
    all_done(slug)


@pytest.mark.parametrize("damage", ["gone", "cut short"])
def test_a_collected_picture_that_was_lost_needs_your_decision(studio, google, drawn, asked, web, monkeypatch, damage):
    slug, ids = waiting(studio, google, drawn)
    asked.on()
    lift = checking_stops_after(monkeypatch, 0)
    again(slug)
    lift()
    path = storage.project_dir(slug) / shots(slug)[ids[0]]["batch_picture"]["file"]
    path.unlink() if damage == "gone" else path.write_bytes(path.read_bytes()[:30])
    again(slug)
    assert job(slug)["state"] == "paused" and storage.load(slug)["unchecked_pictures"] == [ids[0]] and asked == []


# ------------------------------------------------------------------ left unchecked by the studio before this fix

def old_studio_leftovers(studio, google, drawn):
    """The old code saved the pictures, dropped its record, and was stopped before checking them."""
    slug, ids = waiting(studio, google, drawn)
    for i in ids:
        Image.new("RGB", (64, 36), (1, 2, 3)).save(storage.image_file(slug, shots(slug)[i]))
    storage.update(slug, lambda d: d.pop("image_batch") and None)
    storage.log(slug, "noted")
    return slug, ids


def decide(web, slug, keep, confirm=True):
    r = web.post(f"/api/projects/{slug}/images/unchecked", json={"keep": keep, "confirm": confirm})
    until_idle(slug)
    return r


def test_pictures_left_unchecked_by_the_old_studio_are_not_redrawn_on_a_guess(studio, google, drawn, asked, web):
    slug, ids = old_studio_leftovers(studio, google, drawn)
    asked.on()
    for _ in range(2):
        again(slug)
        assert job(slug)["state"] == "paused" and asked == [] and storage.load(slug)["unchecked_pictures"] == ids
    assert decide(web, slug, True, confirm=False).status_code == 409
    assert decide(web, slug, True).status_code == 200
    assert job(slug)["state"] == "done" and asked == [] and "unchecked_pictures" not in storage.load(slug)
    all_done(slug)


def test_choosing_new_pictures_keeps_the_old_files(studio, google, drawn, asked, web):
    slug, ids = old_studio_leftovers(studio, google, drawn)
    asked.on()
    again(slug)
    old = {storage.image_file(slug, shots(slug)[i]).read_bytes() for i in ids}
    shutil.rmtree(picture_memory.DIR, ignore_errors=True)
    assert decide(web, slug, False).status_code == 200
    assert set(asked) == stems(slug, ids) and len(asked) == len(ids) and len(kept(slug)) == len(ids)
    assert {(storage.project_dir(slug) / "images" / "kept" / k).read_bytes() for k in kept(slug)} == old


# ------------------------------------------------------------------ money and repetition

def test_repeated_resumes_send_nothing_and_add_no_charge(studio, google, drawn, asked):
    slug, ids = waiting(studio, google, drawn)
    google.state, google.partial = "JOB_STATE_EXPIRED", True
    bound = held(slug)
    asked.on()
    again(slug)
    lines = list(costs.lines())
    for _ in range(3):
        again(slug)
    assert asked == [] and len(google.sent) == 1 and list(costs.lines()) == lines
    assert charge(slug) == [("uncertain", near(bound))]
    entry, = [u for u in costs.uncertain() if u["project"] == slug]
    assert not entry["why_not"]                                  # you can reconcile it
