"""Asset records and safe takes (PE2.1, PE2.2): a lasting identity, history and file for every generated picture, clip
and voice take.

Each project keeps them in asset-records.jsonl, a file of its own that is only ever appended to. project.json is never
touched for them, so a project made before this opens exactly as before and simply has no records.

An asset's id is its own: shot ids are reused when scenes are replanned, so a shot is only something a record points
at. A record is written BEFORE the provider is asked (like the spending ledger), and completed when the file exists.
What happens later (moved, approved, rejected) is appended. Money is not copied here: it is read from the ledger by the
record's references, so an uncertain charge stays uncertain until you reconcile it.

Files (PE2.2). Each generation is written to a file of its own under takes/, named after its content, which is never
written, moved or deleted again - only deleting the whole project removes it. The studio's usual file names
(images/scene-001-part-001.png …) stay as the working copies it uses; whatever stands there is preserved in takes/
BEFORE it is replaced or removed, including files made before this existed. Every code path that writes over or
removes a generated file goes through keep / put / move / discard below (tests/test_takes.py fails on a new one).

Locks (PE2.3). A locked working file cannot be written over, removed or generated again by anything - you, resume,
Autopilot or an agent - until you unlock it: keep() and making() raise Locked, and nothing is sent to the provider.
Lock, approval, rollback and voice-recording events are appended to the same file, under the id "slot:<path>".

Concurrency and recovery (PE2.4). A working file is written by one thread at a time: writing() claims it, making()
claims it before anything is sent, and anyone else is refused (Busy) - they do not wait, because waiting would pay for
the same file twice. Replacements are atomic. A generation arrives in takes/…/incoming-<id>/ and leaves it only when it
is kept, recorded and copied into place, so a folder still there at startup is a kill, and recover_files() finishes it.
"""
import contextvars
import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
import wave
from contextlib import contextmanager
from pathlib import Path
from typing import List, Optional

from app.core import costs, logs
from app.core.errors import NeedsYou
from app.studio import storage

try:
    import fcntl
except ImportError:          # not on this system: the in-process lock still applies
    fcntl = None

FILE = "asset-records.jsonl"
TAKES = "takes"
PROVIDER = "google"
KINDS = {"picture": "image", "voice": "voice", "clip": "video"}        # asset type → the ledger's kind of model

_lock = threading.RLock()
_about: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar("asset_about", default=None)


class Locked(NeedsYou):
    """A locked asset would have been changed. Nothing was done."""


class Busy(NeedsYou):
    """Something else is writing this file right now. Nothing was done."""


_claims: dict = {}                      # (project, working file) → [thread, depth]
_claim_lock = threading.Lock()


def _claimed_elsewhere(slug: str, files: list) -> list:
    me = threading.get_ident()
    return [f for f in files if _claims.get((slug, f), [me])[0] != me]


def _busy(files: list, what: str = "") -> "Busy":
    return Busy(f"{what + ': ' if what else ''}{', '.join(files)} {'is' if len(files) == 1 else 'are'} being written by "
                "another step. Nothing was changed or sent. Try again when it has finished.")


@contextmanager
def writing(slug: str, paths):
    """Claim these working files while they are made or changed: all of them, or none and Busy."""
    files = sorted({slot_of(p) for p in paths if p})
    with _claim_lock:
        taken = _claimed_elsewhere(slug, files)
        if taken:
            raise _busy(taken)
        for f in files:
            _claims.setdefault((slug, f), [threading.get_ident(), 0])[1] += 1
    try:
        yield
    finally:
        with _claim_lock:
            for f in files:
                claim = _claims[(slug, f)]
                claim[1] -= 1
                if not claim[1]:
                    del _claims[(slug, f)]


@contextmanager
def about(**what):
    """What is being made right now: shot, scene, character, purpose; file= where the result will finally live."""
    token = _about.set({**(_about.get() or {}), **{k: v for k, v in what.items() if v is not None}})
    try:
        yield
    finally:
        _about.reset(token)


def locate(path: Path) -> Optional[tuple]:
    """(project, path inside it) for a file inside a project folder; None for anything else (samples, chat files)."""
    try:
        rel = Path(path).resolve().relative_to(Path(storage.PROJECTS_DIR).resolve())
    except (ValueError, OSError):
        return None
    if len(rel.parts) < 2 or not (storage.PROJECTS_DIR / rel.parts[0] / "project.json").exists():
        return None
    return rel.parts[0], Path(*rel.parts[1:]).as_posix()


# ------------------------------------------------------------------ locks and slot history

def slot_of(rel: str) -> str:
    """The working file a path belongs to: a scene's sound-effect track is part of that scene's voice."""
    rel = str(rel).split("?")[0]
    return rel[:-len("-sfx.wav")] + ".wav" if rel.startswith("audio/scene-") and rel.endswith("-sfx.wav") else rel


def slot_events(slug: str, path: Optional[str] = None) -> List[dict]:
    """What happened to working files (all, or one), oldest first."""
    try:
        data = _file(slug).read_bytes()
    except FileNotFoundError:
        return []
    return [e for e in _events(data) if str(e["id"]).startswith("slot:") and (path is None or e.get("path") == path)]


def slot_event(slug: str, path: str, what: str, **kw) -> None:
    with _locked(slug) as f:
        _append(f, {"event": what, "id": f"slot:{path}", "path": path, "at": time.time(), **kw})


def locks(slug: str) -> set:
    """The working files that are locked now."""
    out: set = set()
    for e in slot_events(slug):
        if e["event"] == "locked":
            out.add(e["path"])
        elif e["event"] == "unlocked":
            out.discard(e["path"])
    return out


def require_unlocked(slug: str, paths, what: str = "") -> None:
    """Raise Locked if any of these files is locked, Busy if another step is writing one. Call before changing
    anything, so nothing is left half done."""
    files = {slot_of(p) for p in paths if p}
    with _claim_lock:
        taken = _claimed_elsewhere(slug, sorted(files))
    if taken:
        raise _busy(taken, what)
    held = locks(slug)
    hit = sorted(files & held)
    if hit:
        raise Locked(f"{what + ': ' if what else ''}{', '.join(hit)} {'is' if len(hit) == 1 else 'are'} locked. "
                     "Nothing was changed or sent. Unlock in the Takes tab first.")


def _refuse_locked(path: Path) -> None:
    where = locate(path)
    if where:
        require_unlocked(where[0], [where[1]])


# ------------------------------------------------------------------ takes: files that are never replaced or removed

def _take_path(slug: str, rel: str, sha: str) -> Path:
    r = Path(rel)
    folder = storage.project_dir(slug) / TAKES / r.parent
    for cut in (16, 64):
        take = folder / f"{r.stem}-{sha[:cut]}{r.suffix}"
        if not take.exists() or _sha(take) == sha:
            return take
    raise FileExistsError(f"A different file is already kept as {take.name}; nothing was changed")


def _add(src: Path, take: Path) -> None:
    """Make `take` hold src's content, whole, without ever replacing a file."""
    if take.exists():
        return
    part = take.with_name(f".{uuid.uuid4().hex}.tmp")
    shutil.copy2(src, part)
    try:
        os.link(part, take)          # fails, rather than replaces, if someone else just made it
    except FileExistsError:
        pass
    except OSError:                  # a disk without hard links
        if not take.exists():
            os.replace(part, take)
    finally:
        part.unlink(missing_ok=True)


def keep(path: Path) -> Optional[str]:
    """Preserve what is at `path` now. Returns its place under takes/. Call BEFORE writing over or removing it: if it
    is locked or cannot be preserved this raises, and the caller must not go on. Nothing to do outside a project."""
    with _lock:
        _refuse_locked(path)
        return preserve(path)


def preserve(path: Path) -> Optional[str]:
    """Copy what is at `path` into takes/ without any intention of changing it."""
    where = locate(path)
    if not where:
        return None
    slug, rel = where
    path = Path(path)
    if Path(rel).parts[0] in (TAKES, "work") or not path.is_file() or not path.stat().st_size:
        return None
    with _lock:
        sha = _sha(path)
        a = _at(slug, rel, sha)
        if a and a.get("take") and _holds(storage.project_dir(slug) / a["take"], a["take_sha"]):
            return a["take"]
        take = _take_path(slug, rel, sha)
        take.parent.mkdir(parents=True, exist_ok=True)
        _add(path, take)
        kept = take.relative_to(storage.project_dir(slug)).as_posix()
        if a:
            _quietly(slug, a["id"], "kept", take=kept, take_sha=sha)
    return kept


def _holds(path: Path, sha: str) -> bool:
    return path.is_file() and _sha(path) == sha


def put(src: Path, dst: Path, aside: bool = False) -> None:
    """Copy src over the working file dst, whole, preserving what was there (aside=True: a shared cache entry)."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        if dst.is_file() and dst.stat().st_size == src.stat().st_size and _sha(dst) == _sha(src):
            return
        keep(dst)
        if aside:
            keep_beside(dst)
        part = dst.with_name(f".{uuid.uuid4().hex}.tmp")
        shutil.copyfile(src, part)
        os.replace(part, dst)


def write(dst: Path, save) -> None:
    """Have save(path) produce the new content of dst beside it, then swap it in whole, preserving what was there."""
    dst = Path(dst)
    part = dst.with_name(f".{uuid.uuid4().hex}.tmp{dst.suffix}")
    save(part)
    with _lock:
        keep(dst)
        os.replace(part, dst)


def stash(slug: str, src: Path, rel: str) -> str:
    """Keep a finished file under takes/ for the working file it is about to become. Returns its place."""
    sha = _sha(src)
    take = _take_path(slug, rel, sha)
    take.parent.mkdir(parents=True, exist_ok=True)
    _add(Path(src), take)
    return take.relative_to(storage.project_dir(slug)).as_posix()


def discard(path: Path) -> None:
    """Remove a working file from use. Its content stays in takes/."""
    with _lock:
        keep(path)
        Path(path).unlink(missing_ok=True)


def keep_beside(path: Path) -> None:
    """For the shared caches outside projects: before an entry is replaced, set the old one aside in earlier/."""
    path = Path(path)
    if path.is_file():
        take = path.parent / "earlier" / f"{path.stem}-{_sha(path)[:16]}{path.suffix}"
        take.parent.mkdir(parents=True, exist_ok=True)
        _add(path, take)


# ------------------------------------------------------------------ the file

def _file(slug: str) -> Path:
    return storage.project_dir(slug) / FILE


@contextmanager
def _locked(slug: str):
    with _lock:
        path = _file(slug)
        with path.open("a+b") as f:
            if fcntl:
                fcntl.flock(f, fcntl.LOCK_EX)          # released when the file closes
            yield f


def _append(f, event: dict) -> None:
    """One line, whole. A line cut off by a crash is left as it is and skipped when reading."""
    f.seek(0, 2)
    if f.tell():
        f.seek(-1, 2)
        if f.read(1) != b"\n":
            f.write(b"\n")
    f.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
    f.flush()


def _events(data: bytes):
    for line in data.decode("utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("id"):
            yield e


def _fold(events) -> List[dict]:
    out: dict = {}
    for e in events:
        what = e.get("event")
        if what == "created":
            out[e["id"]] = {**e, "history": []}
            continue
        a = out.get(e["id"])
        if not a:
            continue
        a["history"].append({k: v for k, v in e.items() if k != "id"})
        if what == "made":
            a.update(made=True, path=e["path"], sha256=e["sha256"], bytes=e["bytes"])
            if e.get("take"):
                a.update(take=e["take"], take_sha=e["sha256"])
        elif what == "kept":
            a.update(take=e["take"], take_sha=e["take_sha"])
        elif what == "moved":
            a.update(path=e["path"], sha256=e["sha256"], bytes=e["bytes"])
        elif what == "copied":
            a.setdefault("copies", []).append(e["path"])
        elif what == "failed":
            a["failed"] = e.get("error", "")
        elif what in ("approved", "rejected"):
            a["decision"] = {"status": what, "at": e["at"], "by": e.get("by", "")}
    for a in out.values():
        a.pop("event", None)
    return list(out.values())


def records(slug: str) -> List[dict]:
    """The records exactly as written and folded, oldest first. No file (an older project) = no records."""
    try:
        data = _file(slug).read_bytes()
    except FileNotFoundError:
        return []
    return _fold(_events(data))


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _stamp(path: Path) -> dict:
    return {"sha256": _sha(path), "bytes": Path(path).stat().st_size}


# ------------------------------------------------------------------ writing

def _create(slug: str, kind: str, rel: str, operation: dict, prompt: str, model: str, settings: dict) -> str:
    """One record per operation: asking again for the same operation returns the record there is."""
    ctx = _about.get() or {}
    with _locked(slug) as f:
        f.seek(0)
        for e in _events(f.read()):
            if e.get("event") == "created" and e.get("operation", {}).get("id") == operation["id"]:
                return e["id"]
        aid = "a_" + uuid.uuid4().hex
        _append(f, {"event": "created", "id": aid, "at": time.time(), "type": kind, "project": slug, "path": rel,
                    "shot": ctx.get("shot"), "scene": ctx.get("scene"), "character": ctx.get("character"),
                    "purpose": ctx.get("purpose"), "prompt": prompt, "model": model, "provider": PROVIDER,
                    "settings": settings,
                    "operation": {**operation, "step": costs.step.get(), "by_itself": bool(costs.automatic.get())}})
    return aid


def _event(slug: str, aid: str, what: str, **kw) -> None:
    with _locked(slug) as f:
        _append(f, {"event": what, "id": aid, "at": time.time(), **kw})


def _refs(slug: str, paths) -> list:
    """Which files went in, and which assets they are: the lineage."""
    by_path = {a["path"]: a["id"] for a in records(slug)}
    out = []
    for item in paths or []:
        label, p = item if isinstance(item, tuple) else ("reference", item)
        where = locate(p) if p else None
        rel = where[1] if where and where[0] == slug else (Path(p).name if p else "")
        out.append({"as": label, "file": rel, "asset": by_path.get(rel)})
    return out


class Making:
    """One generation in progress. Set .shared / .batch before it ends if they apply."""

    def __init__(self):
        self.id: Optional[str] = None
        self.slug: Optional[str] = None


@contextmanager
def making(kind: str, out: Path, prompt: str, model: str, settings: Optional[dict] = None, inputs=None):
    """Around one call to the provider. Yields the file the call must write: a new one under takes/, copied to `out`
    when it is whole (what stood at `out` is preserved). The record is written first: if it can't be, nothing is sent.
    Files outside a project are not recorded, and are written to `out` directly."""
    ctx = _about.get() or {}
    out = Path(out)
    final = ctx.get("file") or out
    _refuse_locked(final)                    # before anything is written down or sent
    _refuse_locked(out)
    where = locate(final)
    if not where:
        yield out
        return
    slug, rel = where
    out_at = locate(out)
    working = [rel] + ([out_at[1]] if out_at and Path(out_at[1]).parts[0] != "work" else [])
    with writing(slug, working):              # nothing else writes this file until the take is in place
        _refuse_locked(final)
        settings = dict(settings or {})
        if inputs:
            settings["inputs"] = _refs(slug, inputs)
        aid = _create(slug, kind, rel, {"id": f"live:{uuid.uuid4().hex}", "kind": "live"}, prompt, model, settings)
        arriving = storage.project_dir(slug) / TAKES / Path(rel).parent / f"incoming-{aid[2:]}"
        arriving.mkdir(parents=True, exist_ok=True)
        incoming = arriving / out.name              # whatever arrives stays here if anything goes wrong

        def charge(of: str, ref: str) -> None:
            if of == KINDS[kind]:
                _event(slug, aid, "charge", ledger=ref)

        with costs.watch(charge):
            try:
                yield incoming
            except BaseException as e:
                _quietly(slug, aid, "failed", error=f"{type(e).__name__}: {e}"[:300])
                _drop_if_empty(arriving)
                raise
        sha = _sha(incoming)
        take = _take_path(slug, rel, sha)
        _add(incoming, take)
        try:
            _event(slug, aid, "made", path=rel, sha256=sha, bytes=take.stat().st_size,
                   take=take.relative_to(storage.project_dir(slug)).as_posix())
        except Exception as e:  # noqa: BLE001 - the picture is paid for and on disk; the record still names it
            logs.record("assets", e)
        try:
            put(take, out)
        finally:                    # only a kill leaves the arrived copy behind, for recover_files() to finish
            incoming.unlink(missing_ok=True)        # the same bytes are in `take`
            _drop_if_empty(arriving)


def _drop_if_empty(folder: Path) -> None:
    try:
        folder.rmdir()                  # refuses a folder that holds anything
    except OSError:
        pass


def _quietly(slug: str, aid: str, what: str, **kw) -> None:
    try:
        _event(slug, aid, what, **kw)
    except Exception as e:  # noqa: BLE001 - never hides the error being handled
        logs.record("assets", e)


def recorded(kind: str, path: Path, operation: dict, prompt: str, model: str, settings: Optional[dict] = None) -> None:
    """A file that is already there: a batch result, or a copy of something made earlier. Recording the same operation
    again adds nothing."""
    where = locate(path)
    if not where:
        return
    slug, rel = where
    aid = _create(slug, kind, rel, operation, prompt, model, dict(settings or {}))
    if not next((a.get("made") for a in records(slug) if a["id"] == aid), False):
        _event(slug, aid, "made", path=rel, **_stamp(path))
    if operation.get("kind") != "reuse":
        preserve(path)              # a new generation (a batch result) gets its own file at once


def reused(kind: str, path: Path, source: str, prompt: str = "", model: str = "") -> None:
    """An earlier result copied into place: no new generation, no charge. Recorded once per file content."""
    where = locate(path)
    if not where or not Path(path).exists():
        return
    stamp = _stamp(path)
    if any(a["path"] == where[1] and a.get("sha256") == stamp["sha256"] for a in records(where[0])):
        return
    recorded(kind, path, {"id": f"reuse:{where[1]}:{stamp['sha256']}", "kind": "reuse", "source": source}, prompt, model)


# ------------------------------------------------------------------ what happens later

def _at(slug: str, rel: str, sha: Optional[str] = None) -> Optional[dict]:
    """The newest record of the file at this path (and with this content)."""
    for a in reversed(records(slug)):
        if a["path"] == rel and a.get("made") and (sha is None or a.get("sha256") == sha):
            return a
    return None


def became(old: Path, new: Path) -> None:
    """A recorded file was moved or turned into another (e.g. saved as JPEG): its record follows it."""
    a_from, to = locate(old), locate(new)
    if not a_from or not to or a_from[0] != to[0]:
        return
    try:
        a = _at(a_from[0], a_from[1])
        if a:
            _event(a_from[0], a["id"], "moved", path=to[1], **_stamp(new))
    except Exception as e:  # noqa: BLE001 - bookkeeping never stops the work
        logs.record("assets", e)


def copied(original: Path, copy: Path) -> None:
    """A recorded file was also kept somewhere else (before something is made over it)."""
    a_from, to = locate(original), locate(copy)
    if not a_from or not to or a_from[0] != to[0]:
        return
    try:
        a = _at(a_from[0], a_from[1], _sha(copy))
        if a:
            _event(a_from[0], a["id"], "copied", path=to[1])
    except Exception as e:  # noqa: BLE001
        logs.record("assets", e)


def rejected(path: Path, by: str = "creator") -> None:
    """Call before the file is moved or deleted."""
    where = locate(path)
    if not where:
        return
    try:
        a = _at(where[0], where[1], _sha(path) if Path(path).exists() else None)
        if a:
            _event(where[0], a["id"], "rejected", by=by)
    except Exception as e:  # noqa: BLE001
        logs.record("assets", e)


def approved(slug: str, step: str, by: str = "creator") -> None:
    """You (or Autopilot) approved a step: the files in use at that step are approved."""
    kinds = {"test_image": {"picture"}, "images": {"picture"}, "voice": {"voice"}, "test_video": {"clip"},
             "final": {"picture", "voice", "clip"}}.get(step)
    if not kinds:
        return
    try:
        test = ((storage.load(slug).get("test") or {}).get("image" if step == "test_image" else "video") or {})
        for a in load(slug):
            if a["type"] in kinds and a["state"] == "available" and (not step.startswith("test") or a.get("shot") == test.get("shot_id")):
                if (a.get("decision") or {}).get("status") != "approved":
                    _event(slug, a["id"], "approved", by=by)
    except Exception as e:  # noqa: BLE001 - an approval never fails over its bookkeeping
        logs.record("assets", e)


# ------------------------------------------------------------------ after a kill

PARTIAL = re.compile(r"\.[0-9a-f]{32}\.tmp(\.\w+)?")          # our own half-written copies; their source still exists


def _whole(path: Path) -> bool:
    """Did all of it arrive?"""
    try:
        if path.suffix.lower() in (".png", ".jpg", ".jpeg"):
            from PIL import Image
            with Image.open(path) as img:
                img.load()
        elif path.suffix.lower() == ".wav":
            with wave.open(str(path), "rb") as w:
                n = w.getnframes()
                return n > 0 and len(w.readframes(n)) == n * w.getnchannels() * w.getsampwidth()
        else:
            from app.media import ffmpeg          # decoded to the end: a cut-off clip can still state its full length
            ffmpeg.run(["-xerror", "-i", str(path), "-f", "null", "-"])
        return True
    except Exception:  # noqa: BLE001 - unreadable = incomplete
        return False


def recover_files(slug: str) -> List[dict]:
    """Finish what a kill cut off, at startup only (nothing is running). A whole arrived file is kept and recorded, and
    put in place only if nothing stands there; a partial one is left as it is and marked failed. Returns the records
    finished, each with "sha256". Running it again does nothing."""
    root = storage.project_dir(slug)
    if not (root / FILE).is_file() and not (root / TAKES).is_dir():
        return []                                   # a project from before records: not looked into
    for f in root.rglob(".*.tmp*"):
        if PARTIAL.fullmatch(f.name) and f.is_file():
            f.unlink()
    found = []
    known = {a["id"]: a for a in records(slug)}
    for folder in sorted((root / TAKES).rglob("incoming-*")):
        a = known.get("a_" + folder.name.split("-", 1)[1])
        files = sorted(folder.iterdir()) if folder.is_dir() else []
        if not files:
            _drop_if_empty(folder)
        if not files or not a or a.get("failed") is not None:
            continue
        arrived = files[0]
        if not _whole(arrived):
            _event(slug, a["id"], "failed", error="Interrupted before the whole file had arrived")
            continue
        sha = _sha(arrived)
        take = _take_path(slug, a["path"], sha)
        _add(arrived, take)
        if not a.get("made"):
            _event(slug, a["id"], "made", path=a["path"], sha256=sha, bytes=take.stat().st_size,
                   take=take.relative_to(root).as_posix(), recovered=True)
        slot = root / a["path"]
        if not slot.is_file() and slot_of(a["path"]) not in locks(slug):
            put(take, slot)
        arrived.unlink()                            # the same bytes are in `take`
        _drop_if_empty(folder)
        found.append({**a, "sha256": sha})
    return found


# ------------------------------------------------------------------ reading

def load(slug: str) -> List[dict]:
    """Records with what is true now: whether the file is the one in use (state, path), where its exact content is kept
    (file; None if it is gone) and what the ledger says was paid. Writes nothing."""
    found = records(slug)
    if not found:
        return []
    refs = {r for a in found for r in _ledger_refs(a)}
    money = costs.billing(refs)
    out = []
    for a in found:
        path = storage.project_dir(slug) / a["path"]
        here = path.is_file()
        if a.get("made") and not (here and _same(path, a)):       # made over or gone: is there a kept copy of it?
            for rel in a.get("copies", []):
                kept = storage.project_dir(slug) / rel
                if kept.is_file() and _same(kept, a):
                    a, path, here = {**a, "path": rel, "made_at_path": a["path"]}, kept, True
                    break
        if not a.get("made"):
            # never completed: it failed, is being made, or the studio stopped before writing the last line
            state = "failed" if a.get("failed") is not None else "unconfirmed" if here else "not made"
        elif not here:
            state = "removed"
        else:
            state = "available" if _same(path, a) else "replaced"
        take = a.get("take")
        if take and _holds(storage.project_dir(slug) / take, a["take_sha"]):
            file = take
        else:
            file = a["path"] if state in ("available", "unconfirmed") else None
        out.append({**a, "state": state, "file": file, "decision": a.get("decision"), "billing": _billing(a, money)})
    return out


def _same(path: Path, a: dict) -> bool:
    return path.stat().st_size == a["bytes"] and _sha(path) == a["sha256"]


def _ledger_refs(a: dict) -> list:
    own = [e["ledger"] for e in a["history"] if e.get("event") == "charge"]
    return own or a["operation"].get("ledger", [])


def _billing(a: dict, money: dict) -> dict:
    """confirmed · uncertain (nobody knows yet whether Google charged it) · not charged · none (a reuse) ·
    unknown (no ledger line). usd is BHIM's estimate, not Google's bill."""
    if a["operation"].get("kind") == "reuse":
        return {"status": "none", "usd": 0.0}
    got = [money[r] for r in _ledger_refs(a) if r in money]
    if not got:
        return {"status": "unknown", "usd": None}
    share = a["operation"].get("shared_by") or 1
    usd = round(sum(g["usd"] for g in got) / share, 6)
    open_ = any(g["outcome"] in ("reserved", "uncertain", "batch-open", "unknown", "submitted") for g in got)
    status = "uncertain" if open_ else "not charged" if usd == 0 else "confirmed"
    return {"status": status, "usd": usd, **({"share_of": share} if share > 1 else {})}
