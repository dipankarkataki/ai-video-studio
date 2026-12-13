"""Asset records (PE2.1): a lasting identity and history for every generated picture, clip and voice take.

Each project keeps them in asset-records.jsonl, a file of its own that is only ever appended to. project.json is never
touched for them, so a project made before this opens exactly as before and simply has no records.

An asset's id is its own: shot ids are reused when scenes are replanned, so a shot is only something a record points
at. A record is written BEFORE the provider is asked (like the spending ledger), and completed when the file exists.
What happens later (moved, approved, rejected) is appended. Money is not copied here: it is read from the ledger by the
record's references, so an uncertain charge stays uncertain until you reconcile it.

Nothing here keeps or protects files. A redraw or re-record still replaces a file as before (PE2.2): the older record
then reads "replaced".
"""
import contextvars
import hashlib
import json
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import List, Optional

from app.core import costs, logs
from app.studio import storage

try:
    import fcntl
except ImportError:          # not on this system: the in-process lock still applies
    fcntl = None

FILE = "asset-records.jsonl"
PROVIDER = "google"
KINDS = {"picture": "image", "voice": "voice", "clip": "video"}        # asset type → the ledger's kind of model

_lock = threading.RLock()
_about: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar("asset_about", default=None)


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
    """Around one call to the provider that writes `out`. The record is written first: if it can't be, nothing is sent.
    Files outside a project are not recorded."""
    ctx = _about.get() or {}
    final = ctx.get("file") or out
    where = locate(final)
    if not where:
        yield None
        return
    slug, rel = where
    settings = dict(settings or {})
    if inputs:
        settings["inputs"] = _refs(slug, inputs)
    aid = _create(slug, kind, rel, {"id": f"live:{uuid.uuid4().hex}", "kind": "live"}, prompt, model, settings)
    def charge(of: str, ref: str) -> None:
        if of == KINDS[kind]:
            _event(slug, aid, "charge", ledger=ref)

    with costs.watch(charge):
        try:
            yield aid
        except BaseException as e:
            _quietly(slug, aid, "failed", error=f"{type(e).__name__}: {e}"[:300])
            raise
    try:
        _event(slug, aid, "made", path=rel, **_stamp(out))
    except Exception as e:  # noqa: BLE001 - the picture is paid for and on disk; the record still names it
        logs.record("assets", e)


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


# ------------------------------------------------------------------ reading

def load(slug: str) -> List[dict]:
    """Records with what is true now: the file's state and what the ledger says was paid. Writes nothing."""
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
        out.append({**a, "state": state, "decision": a.get("decision"), "billing": _billing(a, money)})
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
