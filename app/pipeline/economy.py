"""The one owner of a video's outstanding economy picture batch.

A video has at most one, in project.json under image_batch. It is written BEFORE anything is sent to Google and is
only removed once its charge is settled in the ledger (or left counted as uncertain, where you can reconcile it).
Every step that draws shot pictures calls settle() first, so a picture in an outstanding batch is never drawn or sent
again. Nothing here cancels a batch unless you asked for it.

A picture that came back is recorded on its shot (batch_picture) until it has been checked, so it is never drawn
again, whatever happens to the picture memory.

States: sending (written, the send may not have happened) · unconfirmed (it may have been accepted, no name came back)
· open (Google has it). Finished batches move to batch_history with what became of each picture.
"""
import io
import shutil
import time
import uuid
from typing import List, NamedTuple, Optional, Set

from PIL import Image

from app.ai import batch_images, picture_memory
from app.core import cancel, costs, logs
from app.core.config import GEMINI_IMAGE_MODEL
from app.core.errors import NeedsYou
from app.media import frame
from app.pipeline.jobs import _log, _p, _progress
from app.studio import assets, storage


class Settled(NamedTuple):
    done: Set[str]          # shots that got their picture from the batch
    redraw: List[str]       # shots the batch will not deliver: draw them now, never in another batch


def outstanding(slug: str) -> Optional[dict]:
    return storage.load(slug).get("image_batch") or None


def covers(slug: str, shot_id: str) -> bool:
    rec = outstanding(slug)
    return bool(rec) and shot_id in rec.get("ids", [])


def fingerprint(d: dict, slug: str, shot: dict) -> str:
    """What exactly was asked for: the same words, reference pictures, shape and size."""
    from app.pipeline import images
    out = storage.image_file(slug, shot)
    return picture_memory.key(GEMINI_IMAGE_MODEL, images._shot_prompt(d, shot, shot["image_prompt_en"]), frame.aspect(d),
                              images._image_refs(d, slug, shot, out), images.detail_for(d, shot))


def _set(slug: str, **kw) -> None:
    def fn(x):
        if x.get("image_batch"):
            x["image_batch"].update(kw)
    storage.update(slug, fn)


def _close(slug: str, rec: dict, outcome: str) -> None:
    """The batch is over: keep what became of it, and drop the record."""
    def fn(x):
        x.setdefault("batch_history", []).append({**{k: rec.get(k) for k in ("intent", "name", "at", "ids", "items")},
                                                  "outcome": outcome, "closed_at": time.time()})
        x["batch_history"] = x["batch_history"][-20:]
        x.pop("image_batch", None)
    storage.update(slug, fn)


def send(slug: str, shot_ids: List[str], items: List[dict], prints: dict) -> None:
    """Write down what is about to be sent, then send it."""
    if outstanding(slug):
        raise NeedsYou("This video already has an economy batch outstanding. Nothing was sent.")
    intent = uuid.uuid4().hex
    label = f"bhim-{intent}"
    rec = {"intent": intent, "label": label, "state": "sending", "name": None, "at": time.time(), "ids": list(shot_ids),
           "items": {sid: {"fp": prints.get(sid), "state": "waiting"} for sid in shot_ids}}
    storage.update(slug, lambda x: x.__setitem__("image_batch", rec))
    try:
        name = batch_images.submit(items, label)
    except BaseException:
        if costs.intent_unsent(label):      # refused, stopped or never built: there is no batch
            storage.update(slug, lambda x: x.pop("image_batch", None) and None)
        else:                               # it may exist at Google
            _set(slug, state="unconfirmed")
        raise
    _set(slug, state="open", name=name)
    _log(slug, f"Economy batch started for {len(items)} pictures (half price): {name}")


def _find_name(slug: str, rec: dict) -> Optional[str]:
    """The name of a batch whose answer was lost: from the ledger, else from Google's own list (a free read)."""
    label = rec.get("label")
    if not label:
        return None
    name = costs.intent_batch(label)
    if not name:
        try:
            name = batch_images.find(label)
        except Exception as e:  # noqa: BLE001 - not finding it proves nothing; the caller stops
            logs.record("economy", e)
            return None
        if name:
            costs.attach_batch(label, name)
    if name:
        _set(slug, state="open", name=name)
        _log(slug, f"Economy batch found again after a lost answer: {name}")
    return name


def settle(slug: str) -> Settled:
    """Finish with the outstanding batch before anything else: collect it, wait for it, or (only when you asked)
    cancel it. Raises NeedsYou when that can't be done safely, leaving the record in place."""
    rec = outstanding(slug)
    if not rec:
        return Settled(set(), [])
    ids = rec.get("ids", [])
    name = rec.get("name") or _find_name(slug, rec)
    rec = outstanding(slug)
    if not name:
        if not rec.get("switch_now"):
            _set(slug, state="unconfirmed")
            raise NeedsYou(f"An economy batch of {len(ids)} pictures may have been sent, but its number was never "
                           "received and it can't be found now. Nothing more is sent. Press Resume to look again, or "
                           "'Draw now' to give up on it (it may still be billed).")
        costs.give_up_intent(rec.get("label") or "")
        _close(slug, rec, "given up by you: never confirmed")
        _log(slug, "Economy batch given up by you. Its charge stays counted as uncertain.")
        return Settled(set(), ids)

    status = _wait(slug, name, len(ids))
    if not (status and status["done"]):                    # you asked not to wait
        status = _cancel(slug, name)
        if status is None:                                 # given up on your second yes
            return Settled(set(), ids)
    return _collect(slug, outstanding(slug), name, status)


def _wait(slug: str, name: str, n: int) -> Optional[dict]:
    """The status once Google has finished, or once you asked to stop waiting (then it may be unfinished or None).
    Stop does not cancel the batch: it stays outstanding and Resume collects it."""
    started = (outstanding(slug) or {}).get("at") or time.time()
    asked = lambda: bool((outstanding(slug) or {}).get("switch_now"))   # noqa: E731
    try:
        while True:
            if asked():
                try:
                    return batch_images.status(name)
                except Exception as e:  # noqa: BLE001
                    logs.record("economy", e)
                    return None
            status = batch_images.status(name)
            if status["done"]:
                return status
            waited = int((time.time() - started) / 60)
            _progress(slug, status["succeeded"], n, f"Economy batch at Google ({n} pictures, half price): waiting "
                      f"{waited} min - usually minutes to a few hours; you can leave the studio running")
            for _ in range(6):               # check the batch every 30 s, your 'draw now' every 5 s
                cancel.sleep(5)
                if asked():
                    break
    except cancel.Stopped:
        _log(slug, "Stopped waiting for the economy batch. It is still at Google; Resume collects it.")
        raise


CANCEL_CHECKS = 60          # five minutes: a cancelled batch can still finish pictures until Google says it is over


def _give_up(slug: str, name: str, why: str) -> None:
    costs.close_batch(name)
    _close(slug, outstanding(slug), "given up by you")
    _log(slug, f"Economy batch given up by you ({why}). Its charge stays counted as uncertain.")


def _stuck(slug: str, message: str) -> None:
    """Stop and ask. Your next 'Draw now' gives up on the batch."""
    _set(slug, stuck=True, switch_now=False)
    raise NeedsYou(message + " Nothing was redrawn. Press Resume to look again, or 'Draw now' again to give up on the "
                   "batch (it may still be billed, and pictures it made would be drawn again).")


def _cancel(slug: str, name: str) -> Optional[dict]:
    """You asked not to wait: cancel, then wait for Google to say the batch is over, so that whatever it did make is
    collected. None = given up."""
    again = (outstanding(slug) or {}).get("stuck")
    try:
        batch_images.cancel(name)
    except Exception as e:  # noqa: BLE001
        logs.record("economy", e)
        if again:
            _give_up(slug, name, "no confirmed cancellation")
            return None
        _stuck(slug, "Google did not confirm the cancellation.")
    _set(slug, cancelled_by_you=True)
    for _ in range(CANCEL_CHECKS):
        try:
            status = batch_images.status(name)
            if status["done"]:
                return status
        except Exception as e:  # noqa: BLE001
            logs.record("economy", e)
        cancel.sleep(5)
    if again:
        _give_up(slug, name, "the cancellation never finished")
        return None
    _stuck(slug, "Google has not finished cancelling the batch.")


def usable(data) -> bool:
    """Is this really a picture?"""
    if not isinstance(data, (bytes, bytearray)):
        return False
    try:
        Image.open(io.BytesIO(data)).verify()
    except Exception:  # noqa: BLE001 - whatever Pillow cannot read is not a picture
        return False
    return True


def valid_file(path) -> bool:
    try:
        with Image.open(path) as img:
            img.load()
    except Exception:  # noqa: BLE001
        return False
    return True


def _mark(slug: str, shot_id: str, out, fp: Optional[str]) -> None:
    """Record, durably, that this shot's picture has been collected and only needs checking."""
    def fn(x):
        storage.find_shot(x, shot_id)["batch_picture"] = {"file": str(out.relative_to(_p(slug))), "fp": fp}
    storage.update(slug, fn)


def _record(slug: str, rec: dict, name: str, shot: dict, out, prompt: str, aspect: str = "16:9") -> None:
    """The asset record of a picture a batch delivered. Collecting it again adds nothing."""
    hold = costs.batch_hold(name)
    with assets.about(shot=shot["id"], scene=shot.get("scene"), purpose="shot picture"):
        assets.recorded("picture", out, {"id": f"batch:{rec.get('intent') or name}:{shot['id']}", "kind": "batch", "batch": name,
                                         "ledger": [hold["hold_id"]] if hold else [], "shared_by": len(rec.get("ids", [])) or 1},
                        prompt, GEMINI_IMAGE_MODEL, {"aspect": aspect})


def _collect(slug: str, rec: dict, name: str, status: dict) -> Settled:
    """Save every picture there is, record it on its shot, only then let go of the batch, then check the pictures."""
    from app.pipeline import images
    asked = bool(rec.get("switch_now") or rec.get("cancelled_by_you"))
    try:
        got = batch_images.results(name)                   # also settles the charge
    except Exception as e:  # noqa: BLE001 - what it made is unknown: never redraw on a guess
        logs.record("economy", e)
        if rec.get("switch_now"):
            if rec.get("stuck"):
                _give_up(slug, name, "its results could not be read")
                return Settled(set(), rec["ids"])
            _stuck(slug, "The batch's results could not be read.")
        if status["ok"]:
            raise
        raise NeedsYou("The economy batch ended, and its results could not be read. Nothing was drawn. Press Resume to "
                       "try again.") from e
    d = storage.load(slug)
    shots = {s["id"]: s for s in storage.all_shots(d)}
    items = rec.get("items") or {}
    saved, missing, kept = [], [], []
    for sid in rec.get("ids", []):
        data, shot, sent = got.get(sid), shots.get(sid), (items.get(sid) or {}).get("fp")
        if not usable(data):
            state = "not returned"
            if shot and shot.get("image_status") != "done":
                missing.append(sid)
        else:
            now = fingerprint(d, slug, shot) if shot else None
            held = bool(shot) and f"images/{storage.shot_stem(shot)}.png" in assets.locks(slug)
            if shot and not held and shot.get("image_status") != "done" and (not sent or now == sent):
                out = storage.image_file(slug, shot)
                assets.keep(out)
                batch_images.save_png(data, out, frame.aspect(d))
                _record(slug, rec, name, shot, out, images._shot_prompt(d, shot, shot["image_prompt_en"]), frame.aspect(d))
                _mark(slug, sid, out, sent or now)
                state = "saved"
                saved.append(sid)
            else:                  # the shot changed, went away or already has a picture: keep the result beside it
                stem = storage.shot_stem(shot) if shot else f"shot-{sid}"
                out = _p(slug) / "images" / "kept" / f"{stem}-batch-{(rec.get('intent') or 'old')[:8]}.png"
                assets.keep(out)
                batch_images.save_png(data, out, frame.aspect(d))
                _record(slug, rec, name, shot or {"id": sid}, out, "", frame.aspect(d))     # the words sent for it are no longer known
                state = "kept"
                kept.append(out.name)
            if sent:
                picture_memory.remember(sent, out)
        items[sid] = {**(items.get(sid) or {}), "state": state}
    rec["items"] = items
    _close(slug, rec, "collected" if status["ok"] else
           "cancelled by you" if asked else f"ended: {status['state']}")
    if kept:
        _log(slug, f"{len(kept)} batch picture(s) no longer match their shot - kept in images/kept: {', '.join(kept)}")
    for i, sid in enumerate(saved):
        _progress(slug, i, len(saved), f"Checking picture {i + 1}/{len(saved)}…")
        images._finish_shot(slug, sid)
    _log(slug, f"Economy batch collected: {len(saved)} picture(s)"
               + (f", {len(missing)} not returned" if missing else ""))
    if missing and not status["ok"] and not asked:
        # what Resume draws must be what the message says: only the missing ones, at the normal price
        storage.update(slug, lambda x: x["settings"].__setitem__("image_mode", "now"))
        message = (f"The economy batch ended {status['state']} with {len(missing)} picture(s) missing. Google may or "
                   "may not bill it; its charge stays counted as uncertain.")
        _log(slug, message)
        raise NeedsYou(message + " Press Resume to draw the missing pictures at the normal price.")
    return Settled(set(saved), missing)


# ---------------------------------------------------------------- collected pictures that were never checked

def keep_copy(slug: str, path, stem: str) -> None:
    """Before a collected picture is drawn over, it is kept."""
    folder = _p(slug) / "images" / "kept"
    folder.mkdir(parents=True, exist_ok=True)
    out, n = folder / f"{stem}-collected.png", 1
    while out.exists():
        n += 1
        out = folder / f"{stem}-collected-{n}.png"
    shutil.copy2(path, out)
    assets.copied(path, out)


def leftovers(slug: str, shot_ids: List[str]) -> List[str]:
    """Pictures on disk that a batch from before these records may have left unchecked: an older studio dropped its
    record before checking them. Whether the file is that batch's picture can't be told, so you decide."""
    d = storage.load(slug)
    first_new = min((h.get("at") or 0 for h in d.get("batch_history", [])), default=float("inf"))
    old = [e["at"] for e in d.get("log", []) if "Economy batch started" in e.get("event", "") and e["at"] < first_new]
    if not old:
        return []
    since = min(old) - 1
    out = []
    for s in storage.all_shots(d):
        if s["id"] in shot_ids and s.get("image_status") != "done" and not s.get("batch_picture"):
            f = storage.image_file(slug, s)
            if f.exists() and since <= f.stat().st_mtime < first_new:
                out.append(s["id"])
    return out


def decide(slug: str, keep: bool) -> None:
    """Your answer about unchecked pictures: keep them (they are only checked) or draw new ones (the old files are
    kept in images/kept)."""
    ids = storage.load(slug).get("unchecked_pictures") or []
    d = storage.load(slug)
    for shot in storage.all_shots(d):
        if shot["id"] not in ids:
            continue
        path = storage.image_file(slug, shot)
        keep = keep or f"images/{storage.shot_stem(shot)}.png" in assets.locks(slug)     # a locked picture stays
        if keep and valid_file(path):
            _mark(slug, shot["id"], path, fingerprint(d, slug, shot))
            continue
        if path.exists():
            keep_copy(slug, path, storage.shot_stem(shot))
            assets.discard(path)
        storage.update(slug, lambda x, sid=shot["id"]: storage.find_shot(x, sid).pop("batch_picture", None) and None)
    storage.update(slug, lambda x: x.pop("unchecked_pictures", None) and None)


def request_draw_now(slug: str) -> bool:
    """You chose not to wait, knowing the batch may still be billed. False = there is no batch."""
    if not outstanding(slug):
        return False

    def fn(x):
        if x.get("image_batch"):
            x["image_batch"]["switch_now"] = True
            x["settings"]["image_mode"] = "now"
    storage.update(slug, fn)
    return True
