"""Spend tracking: every Gemini call is recorded with its tokens and an estimated price.

- One append-only ledger per month: workspace/costs/YYYY-MM.jsonl (kept when a project is deleted).
- Each entry is tagged with the project it was made for (a context variable set by the job runner), so the studio
  can show spend per video, per step and per month.
- Prices are estimates from .env (PRICE_* per 1M tokens, VEO_PRICE_PER_SECOND). Your Google bill is the truth.
- Every paid call is written down BEFORE it is sent, at the most it can cost (a "hold"), and settled afterwards. A
  lost answer keeps the hold. This happens whether or not limits are enforced.
- Limits block only when Settings → "Stop at the budget" is on: the month, the amount you approved for a video, one
  job, one agent task. Checking and holding are one step under a lock, so two jobs can't spend the same money. Off =
  budgets only warn. Only you set a video's amount (app/studio/spend_approval.py).
- Meters (meter()) measure what one piece of work spends while it runs - e.g. one agent - so an agent's own budget
  can be enforced as it works. Meters nest and follow the work into helper threads (context variables).
"""
import contextvars
import json
import uuid
from contextlib import contextmanager
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Optional

from app.core import config, logs, trace
from app.core.errors import BudgetStop

try:
    import fcntl
except ImportError:          # not on this system: the in-process lock still applies
    fcntl = None

project: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("project", default=None)
step: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("step", default=None)
# true inside work the studio started by itself (automatic resume); it follows jobs and agents into their threads
automatic: contextvars.ContextVar[bool] = contextvars.ContextVar("automatic", default=False)
autonomy_spend: contextvars.ContextVar[bool] = contextvars.ContextVar("autonomy_spend", default=False)
# true inside steps a video's Autopilot or a background loop started; like `automatic`, paid calls need your approval
own_accord: contextvars.ContextVar[bool] = contextvars.ContextVar("own_accord", default=False)

DIR = config.ROOT / "workspace" / "costs"


class Meter:
    """Spend and calls of one piece of work (thread-safe: tools may run in parallel)."""

    def __init__(self, label: str = "", cap: Optional[float] = None, scope: str = "agent", id: str = ""):
        self.label, self.usd, self.calls = label, 0.0, 0
        self.cap, self.scope, self.id = cap, scope, id
        self._lock = threading.Lock()

    def add(self, usd: float, call: bool = True) -> None:
        with self._lock:
            self.usd += usd
            self.calls += 1 if call else 0


_meters: contextvars.ContextVar[tuple] = contextvars.ContextVar("meters", default=())
_job: contextvars.ContextVar[Optional[Meter]] = contextvars.ContextVar("job_meter", default=None)


@contextmanager
def meter(label: str = "", cap: Optional[float] = None):
    """Measure everything recorded inside this block (and in threads started from it with a copied context).
    cap: the most this block may spend, when limits are enforced."""
    m = Meter(label, cap)
    token = _meters.set(_meters.get() + (m,))
    try:
        yield m
    finally:
        _meters.reset(token)


@contextmanager
def job(label: str = "", job_id: str = "", seed: bool = False):
    """One piece of work for the per-job limit: a video step, a BHIM request, a background task or a web request.
    A new job replaces the one it was started from. seed=True (with the same job_id) carries over what the job had
    already spent, so work the studio resumes by itself gets no fresh allowance."""
    m = Meter(label, scope="job", id=job_id or uuid.uuid4().hex[:12])
    if seed and job_id:
        m.usd = sum(e.get("usd", 0.0) for e in lines() if e.get("job") == job_id)
    tokens = _job.set(m), _meters.set(())
    try:
        yield m
    finally:
        _meters.reset(tokens[1])
        _job.reset(tokens[0])


def _current() -> tuple:
    j = _job.get()
    return _meters.get() + ((j,) if j else ())


_lock = threading.RLock()
_depth = 0


@contextmanager
def _locked():
    """One writer at a time, in this process and in any other that uses the same ledger."""
    global _depth
    with _lock:
        if _depth or fcntl is None:
            yield
            return
        DIR.mkdir(parents=True, exist_ok=True)
        with (DIR / ".lock").open("a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)          # released when the file closes
            _depth += 1
            try:
                yield
            finally:
                _depth -= 1


CACHED_INPUT_RATE = 0.25        # cached input tokens cost a quarter (Gemini implicit/explicit caching)


def kind_of(model: str) -> str:
    m = (model or "").lower()
    if "tts" in m:
        return "voice"
    if "image" in m or "banana" in m:      # picture models are also named gemini-nano-banana-*
        return "image"
    if "veo" in m or "omni" in m:
        return "video"
    return "text"


def price(kind: str, tokens_in: int, tokens_out: int) -> float:
    p_in, p_out = config.PRICES.get(kind, config.PRICES["text"])
    return tokens_in / 1e6 * p_in + tokens_out / 1e6 * p_out


def _file(ts: float) -> Path:
    return DIR / (time.strftime("%Y-%m", time.localtime(ts)) + ".jsonl")


def _rate(model: str) -> str:
    """Which price applies to this model."""
    kind = kind_of(model)
    fast = kind == "text" and model == config.GEMINI_FAST_MODEL != config.GEMINI_TEXT_MODEL
    return "text_fast" if fast else kind


def record(model: str, tokens_in: int = 0, tokens_out: int = 0, usd: Optional[float] = None,
           seconds: float = 0.0, note: str = "", extra: Optional[dict] = None, meters: Optional[tuple] = None) -> dict:
    kind = kind_of(model)
    if usd is None:
        usd = price(_rate(model), tokens_in, tokens_out)
    e = {"at": round(time.time(), 2), "project": project.get() or "other", "step": step.get() or "",
         "model": model, "kind": kind, "in": int(tokens_in), "out": int(tokens_out),
         "seconds": round(seconds, 2), "usd": round(usd, 6)}
    if note:
        e["note"] = note
    if _job.get():
        e["job"] = _job.get().id
    e.update(extra or {})          # a request's follow-up lines carry its own project, job and time
    if "video" not in e:
        video = video_of(e["project"])
        if video:
            e["video"] = video
    with _locked():
        DIR.mkdir(parents=True, exist_ok=True)
        with _file(e["at"]).open("a+b") as f:
            if f.tell():           # a line a crash left half-written must not swallow this one
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    f.write(b"\n")
            f.write((json.dumps(e, ensure_ascii=False) + "\n").encode("utf-8"))
        for m in (_current() if meters is None else meters):
            m.add(e["usd"], call=not e.get("adjustment"))
    return e


def _usage(model: str, resp) -> Optional[tuple]:
    """(tokens in, tokens out, price, note) of an answer, or None when the answer doesn't say."""
    u = getattr(resp, "usage_metadata", None)
    if u is None:
        return None
    tin = (u.prompt_token_count or 0) + (getattr(u, "tool_use_prompt_token_count", 0) or 0)
    tout = (u.candidates_token_count or 0) + (getattr(u, "thoughts_token_count", 0) or 0)
    if not (tin or tout):
        return None
    cached = int(getattr(u, "cached_content_token_count", 0) or 0)
    p_in, p_out = config.PRICES.get(_rate(model), config.PRICES["text"])
    # Gemini bills repeated prompt text (implicit caching) at a quarter of the input price
    usd = (tin - cached) / 1e6 * p_in + cached / 1e6 * p_in * CACHED_INPUT_RATE + tout / 1e6 * p_out
    return tin, tout, usd, f"{cached} cached input tokens" if cached else ""


def record_response(model: str, resp) -> None:
    """Record a generate_content response's usage (works for text, image and TTS models)."""
    u = _usage(model, resp)
    if u:
        record(model, u[0], u[1], usd=u[2], note=u[3])


def _parse(text: str, first: int) -> list:
    """[(line number, entry or None if unreadable)] of `text`, numbered from `first`; blank lines are counted, not kept."""
    rows = []
    for n, line in enumerate(text.split("\n"), first):
        if line.strip():
            try:
                rows.append((n, json.loads(line)))
            except ValueError:
                rows.append((n, None))
    return rows


# ledger file -> (its complete lines as bytes, their rows, the next line number). Every paid call reads the month's
# ledger to check the limits; the file only grows, so only what was added since is parsed. Anything else (a file
# rewritten, shortened or replaced) is parsed again in full. A last line without its newline yet is never kept.
_parsed: dict = {}
_parsed_lock = threading.Lock()


def _lines(f: Path):
    try:
        data = f.read_bytes()
    except FileNotFoundError:
        return
    with _parsed_lock:
        done, rows, nxt = _parsed.get(str(f), (b"", [], 1))
        if not data.startswith(done):
            done, rows, nxt = b"", [], 1
        cut = data.rfind(b"\n") + 1                  # the complete lines end here
        if cut > len(done):
            fresh = data[len(done):cut].decode("utf-8", errors="replace")
            rows = rows + _parse(fresh[:-1], nxt)     # (without the last newline: it ends a line, it starts none)
            nxt += fresh.count("\n")
            done = data[:cut]
            _parsed[str(f)] = (done, rows, nxt)
        tail = _parse(data[len(done):].decode("utf-8", errors="replace"), nxt) if len(data) > len(done) else []
    for n, e in rows + tail:
        yield n, (dict(e) if isinstance(e, dict) else e)      # a copy: a caller changing it never changes the ledger


def lines(month: Optional[str] = None):
    """The ledger exactly as written, one dict per line (unreadable lines are skipped)."""
    for f in ([DIR / f"{month}.jsonl"] if month else sorted(DIR.glob("*.jsonl"))):
        for _, e in _lines(f):
            if e is not None:
                yield e


def entries(month: Optional[str] = None, project_slug: Optional[str] = None):
    """The ledger with each hold and its settlement merged into one entry: what a call cost, or may have cost. A
    call that surely cost nothing is left out. (Video requests keep their own lines - video_requests() merges them.)"""
    out, holds = [], {}
    for e in lines(month):
        h = e.get("hold_id")
        if not h:
            out.append(e)
        elif h not in holds:
            holds[h] = dict(e)
            out.append(holds[h])
        else:
            m = holds[h]
            for k in ("usd", "in", "out"):
                m[k] = round(m.get(k, 0) + e.get(k, 0), 6)
            m.update({k: e[k] for k in ("outcome", "note", "batch", "reconciled", "answer") if e.get(k)})
    for e in out:
        if e.get("outcome") == "released" and e.get("hold_id"):
            continue
        if project_slug is None or e.get("project") == project_slug:
            yield e


# ---------------------------------------------------------------- the video a call belongs to

def video_of(name: Optional[str]) -> str:
    """The video that pays for work billed to `name`: a project, or a BHIM chat linked to one. A part of a long video
    belongs to the long video. "" = no video (ideas, channel analysis, a chat about nothing in particular)."""
    if not name or name == "other":
        return ""
    from app.studio import storage
    try:
        if name.startswith("bhim:"):
            from app.bhim import store
            name = store.load(name[5:]).get("project") or ""
            if not name:
                return ""
        d = storage.load(name)
    except ValueError:
        return name if (storage.PROJECTS_DIR / name).is_dir() else ""     # unreadable: its approval can't be read
    except (OSError, KeyError):
        return ""
    main = (d.get("part_of") or {}).get("id")
    if main:
        try:
            storage.load(main)
            return main
        except (OSError, ValueError):
            pass
    return name


def family(video: str) -> set:
    """A video and, for a long video, its parts."""
    from app.studio import storage
    try:
        d = storage.load(video)
    except (OSError, ValueError):
        return {video}
    return {video} | {p["slug"] for p in (d.get("series") or {}).get("parts", []) if p.get("slug")}


def video_ceiling(video: str) -> Optional[float]:
    """The most you approved for this video in total, or None."""
    from app.studio import storage
    try:
        got = ((storage.load(video).get("approvals") or {}).get("spend") or {}).get("max_usd")
    except (OSError, ValueError):
        return None
    return float(got) if isinstance(got, (int, float)) else None


def video_counted(video: str) -> float:
    """Everything the ledger counts for a video: spent, held for calls in flight, and uncertain."""
    of = family(video)
    return sum(e.get("usd", 0.0) for e in lines()
               if e.get("video") == video or (not e.get("video") and e.get("project") in of))


# ---------------------------------------------------------------- limits
EPSILON = 1e-9
_live: set = set()         # holds whose call is running in this process right now


def enforced() -> bool:
    from app.studio import prefs
    return bool(prefs.value("BUDGET_STOP"))


def _limits() -> tuple:
    """(enforced, most per month, most per job) - read before the ledger lock is taken."""
    from app.studio import prefs
    if not prefs.value("BUDGET_STOP"):
        return False, 0.0, 0.0
    return True, prefs.budget(), float(prefs.value("MAX_JOB_USD") or 0)


def _month_state() -> tuple:
    """(counted this month, where the first unreadable line is or "")."""
    f = _file(time.time())
    total, bad = 0.0, ""
    for n, e in _lines(f):
        if e is None:
            bad = bad or f"{f.name} line {n}"
        else:
            total += e.get("usd", 0.0)
    return total, bad


def autonomy_room(daily_cap: float, monthly_cap: float, need: float = 0.0) -> None:
    """Count paid calls and outstanding holds against unattended ceilings, even with BUDGET_STOP off."""
    with _locked():
        monthly, bad = _month_state()
        if bad:
            raise BudgetStop("ledger", "Unattended work stopped because the spending record is unreadable.")
        today = time.strftime("%Y-%m-%d")
        daily = sum(e["usd"] for e in entries(time.strftime("%Y-%m"))
                    if time.strftime("%Y-%m-%d", time.localtime(e["at"])) == today)
        for name, used, cap in (("daily", daily, daily_cap), ("monthly", monthly, monthly_cap)):
            if cap <= 0 or used >= cap or used + need > cap + EPSILON:
                raise BudgetStop("autonomy", f"Unattended work could exceed the {name} spending ceiling of ${cap:.2f}.")


def _held(job_id: str = "") -> float:
    """What is counted for calls with no known outcome yet (still running, or the answer was lost)."""
    return sum(e.get("usd", 0.0) for e in entries(None if job_id else time.strftime("%Y-%m"))
               if e.get("outcome") in ("reserved", "uncertain", "batch-open", "unknown", "submitted")
               and (not job_id or e.get("job") == job_id))


_RAISE = "Raise the limit, or turn off 'Stop at the budget', in Settings → Cost & budget."
_APPROVE = "Set the amount under Spending approval on the video's Overview tab, then press Resume."


def _not_approved() -> BudgetStop:
    return BudgetStop("video", "Stopped before a paid call: you have not approved a spending amount for this video. "
                               f"Nothing was sent. {_APPROVE}")


def _stop(scope: str, name: str, cap: float, used: float, need: float, held: float = 0.0) -> BudgetStop:
    unsure = f" (${held:.2f} of it for calls with no known outcome)" if held > 0.005 else ""
    return BudgetStop(scope, f"Stopped before a paid call: it could pass the {name} of ${cap:.2f}. Counted so far "
                             f"${used:.2f}{unsure}; this call could cost up to ${need:.2f}. Nothing was sent. "
                             + (_APPROVE if scope == "video" else _RAISE))


def _check_video(video: str, need: float) -> None:
    cap = video_ceiling(video)
    if cap is None:
        raise _not_approved()
    used = video_counted(video)
    if used >= cap - EPSILON or used + need > cap + EPSILON:
        held = sum(e.get("usd", 0.0) for e in entries() if e.get("video") == video
                   and e.get("outcome") in ("reserved", "uncertain", "batch-open", "unknown", "submitted"))
        raise _stop("video", "amount you approved for this video", cap, used, need, held)


def _check(limits: tuple, need: float, agent_need: float, video: str = "") -> None:
    on, month_cap, job_cap = limits
    if not on:
        return
    total, bad = _month_state()
    if bad:
        raise BudgetStop("ledger", f"Stopped before a paid call: the spending record has an unreadable line ({bad}), "
                                   "so the total can't be trusted. Repair that line, or turn off 'Stop at the budget'.")
    if month_cap and total + need > month_cap + EPSILON:
        raise _stop("month", "monthly budget", month_cap, total, need, _held())
    if video:
        _check_video(video, need)
    j = _job.get()
    if j and job_cap and j.usd + need > job_cap + EPSILON:
        raise _stop("job", "limit for one job", job_cap, j.usd, need, _held(j.id))
    for m in _meters.get():
        if m.cap is not None and (m.usd >= m.cap or m.usd + agent_need > m.cap + EPSILON):
            raise _stop("agent", "agent's budget", m.cap, m.usd, agent_need)


def require_room(need: float = 0.0) -> None:
    """Refuse, before anything is thrown away, when the replacement couldn't be paid for: the month's budget is used
    up, or this video's approved amount has less left than `need` (enforced limits only)."""
    on, month_cap, _ = _limits()
    if not on:
        return
    if month_cap:
        total = _month_state()[0]
        if total >= month_cap:
            raise _stop("month", "monthly budget", month_cap, total, need, _held())
    video = video_of(project.get())
    if video:
        _check_video(video, need)


def video_blocker(slug: Optional[str]) -> Optional[str]:
    """Why no paid step can run for this video right now, or None."""
    if not slug or not enforced():
        return None
    video = video_of(slug)
    cap = video_ceiling(video) if video else None
    if video and cap is None:
        return "You have not approved a spending amount for this video."
    if video and video_counted(video) >= cap - EPSILON:
        return f"The ${cap:.2f} you approved for this video is used up."
    return None


# ---------------------------------------------------------------- the most one call can cost
IMAGE_IN_TOKENS = 2000           # one picture sent to the model
FILE_IN_TOKENS = 400_000         # an uploaded file whose length isn't known here (a reference video)
TEXT_OUT_TOKENS = 65536          # the models' answer limit, used when a call doesn't set its own
IMAGE_OUT_TOKENS = {"": 8192, "1K": 8192, "2K": 16384, "4K": 32768}


def _input(x) -> tuple:
    """(upper estimate of the input tokens, characters of text in it). A character is counted as a whole token."""
    if x is None:
        return 0, 0
    if isinstance(x, str):
        return len(x), len(x)
    if isinstance(x, (bytes, bytearray)):
        return len(x) // 500 + 1, 0
    if isinstance(x, (list, tuple)):
        pairs = [_input(i) for i in x]
        return sum(a for a, _ in pairs), sum(b for _, b in pairs)
    if type(x).__module__.startswith("PIL."):
        return IMAGE_IN_TOKENS, 0
    if getattr(x, "parts", None) is not None:
        return _input(list(x.parts))
    if getattr(x, "text", None):
        return _input(x.text)
    blob = getattr(x, "inline_data", None)
    if blob is not None and getattr(blob, "data", None):
        if str(getattr(blob, "mime_type", "")).startswith("image/"):
            return IMAGE_IN_TOKENS, 0
        return _input(blob.data)
    if getattr(x, "file_data", None) is not None or getattr(x, "uri", None):
        return FILE_IN_TOKENS, 0
    return len(str(x)), 0


def bound(model: str, contents=None, config_=None) -> tuple:
    """(the most this generate_content call can cost, the part of that which is known before it runs)."""
    tokens, chars = _input(contents)
    if config_ is not None:
        dump = getattr(config_, "model_dump_json", None)
        tokens += len(dump(exclude_none=True)) if dump else len(str(config_))   # instructions, tools, schema
    kind = kind_of(model)
    if kind == "image":
        size = str(getattr(getattr(config_, "image_config", None), "image_size", "") or "")
        out = IMAGE_OUT_TOKENS.get(size, IMAGE_OUT_TOKENS["4K"])
    elif kind == "voice":
        out = min(TEXT_OUT_TOKENS, max(2048, 15 * chars))     # audio tokens grow with the words spoken
    else:
        out = int(getattr(config_, "max_output_tokens", None) or TEXT_OUT_TOKENS)
    rate = _rate(model)
    most = price(rate, tokens, out)
    # an agent's own budget is small: for text it is checked on what is known, or a cheap agent could never work
    return most, price(rate, tokens, 0) if kind == "text" else most


# ---------------------------------------------------------------- hold, then settle

_watcher: contextvars.ContextVar = contextvars.ContextVar("ledger_watcher", default=None)


@contextmanager
def watch(on_reference):
    """Call on_reference(kind, ref) for every hold or video request written while this block runs, before the call it
    stands for is sent - so an asset record knows its charge even if the studio dies a moment later."""
    token = _watcher.set(on_reference)
    try:
        yield
    finally:
        _watcher.reset(token)


def _note(model: str, ref: str) -> None:
    on = _watcher.get()
    if on:
        try:
            on(kind_of(model), ref)
        except Exception as e:  # noqa: BLE001 - bookkeeping never stops a call
            logs.record("costs", e)


def billing(refs: set) -> dict:
    """{reference: {usd counted now, outcome}} for holds and video requests."""
    out: dict = {}
    if not refs:
        return out
    for e in lines():
        hid = e.get("hold_id")
        if hid in refs:
            got = out.setdefault(hid, {"usd": 0.0, "outcome": ""})
            got["usd"] = round(got["usd"] + e.get("usd", 0.0), 6)
            got["outcome"] = e.get("outcome") or got["outcome"]
    for rid, r in video_requests().items():
        if rid in refs:
            out[rid] = {"usd": r.get("counted_usd", 0.0), "outcome": r.get("outcome", "")}
    return out


def reserve(model: str, usd: float, *, agent_usd: Optional[float] = None, note: str = "",
            extra: Optional[dict] = None) -> dict:
    """Write down a call that is about to be sent, at the most it can cost. Raises BudgetStop (writing nothing) when
    an enforced limit would be passed. If the line can't be written, the error stops the call too."""
    limits = _limits()
    video = video_of(project.get()) if limits[0] else ""
    with _locked():
        from app.studio.autonomy import guard_spend
        guard_spend(usd)
        _check(limits, usd, usd if agent_usd is None else agent_usd, video)
        hid = uuid.uuid4().hex[:16]
        meters = _current()
        e = record(model, usd=usd, note=note, meters=meters,
                   extra={"hold_id": hid, "outcome": "reserved", "est_usd": round(usd, 6), **(extra or {})})
        _live.add(hid)
    _note(model, hid)
    return {"hold_id": hid, "model": model, "usd": e["usd"], "counted": e["usd"], "at": e["at"],
            "project": e["project"], "step": e["step"], "job": e.get("job", ""), "video": e.get("video", ""),
            "meters": meters}


def settle_hold(hold: dict, outcome: str, usd: Optional[float] = None, tokens_in: int = 0, tokens_out: int = 0,
                note: str = "", extra: Optional[dict] = None) -> None:
    """charged (usd = the real price) · released (surely nothing: only if never sent or refused) · uncertain (the
    hold stays counted). The follow-up line goes into the month of the call."""
    with _locked():
        final = 0.0 if outcome == "released" else hold["counted"] if usd is None else usd
        record(hold["model"], tokens_in, tokens_out, usd=final - hold["counted"], note=note, meters=hold["meters"],
               extra={"hold_id": hold["hold_id"], "outcome": outcome, "adjustment": True, "at": hold["at"],
                      "project": hold["project"], "step": hold["step"], "job": hold["job"],
                      "video": hold.get("video", ""), **(extra or {})})
        hold["counted"] = final
        if outcome != "batch-open":
            _live.discard(hold["hold_id"])


def _settle_quietly(hold: dict, *a, **k) -> None:
    """After a call: a settlement that can't be written must not make the caller send (and pay for) it again."""
    try:
        settle_hold(hold, *a, **k)
    except Exception as e:  # noqa: BLE001 - the hold stays counted
        logs.record("costs", e)


def _hold_from(of: list) -> dict:
    """A hold as settle_hold wants it, rebuilt from its ledger lines."""
    j = _job.get()
    return {"hold_id": of[0]["hold_id"], "model": of[0]["model"], "usd": of[0]["usd"], "items": of[0].get("items") or 0,
            "counted": round(sum(e["usd"] for e in of), 6), "at": of[0]["at"], "project": of[0]["project"],
            "step": of[0].get("step", ""), "job": of[0].get("job", ""), "video": of[0].get("video", ""),
            "outcome": of[-1]["outcome"], "open": of[-1]["outcome"] == "batch-open",
            "meters": _current() if j and j.id == of[0].get("job") else ()}


def batch_hold(name: str) -> Optional[dict]:
    """The hold of an economy picture batch (found again after a restart), or None."""
    mine = [e for e in lines() if e.get("hold_id")]
    hid = next((e["hold_id"] for e in mine if e.get("batch") == name), None)
    return _hold_from([e for e in mine if e["hold_id"] == hid]) if hid else None


def close_batch(name: str, usd: Optional[float] = None, tokens_in: int = 0, tokens_out: int = 0) -> bool:
    """Settle a batch once. usd None = outcome unknown (cancelled, failed, expired): the whole hold stays."""
    with _locked():
        h = batch_hold(name)
        if not h or not h["open"]:
            return False
        settle_hold(h, "uncertain" if usd is None else "charged", usd, tokens_in, tokens_out)
        return True


def _intent_holds(intent: str) -> list:
    """The holds written for one intended batch (more than one only if a refused send was repeated)."""
    mine = [e for e in lines() if e.get("hold_id")]
    ids = [e["hold_id"] for e in mine if intent and e.get("intent") == intent]
    return [_hold_from([e for e in mine if e["hold_id"] == hid]) for hid in dict.fromkeys(ids)]


def intent_unsent(intent: str) -> bool:
    """True only when nothing can have reached Google: nothing was held, or every hold was released."""
    return all(h["outcome"] == "released" for h in _intent_holds(intent))


def intent_batch(intent: str) -> Optional[str]:
    """The batch name the ledger already has for this intent, if the answer got that far."""
    holds = {h["hold_id"] for h in _intent_holds(intent)}
    return next((e["batch"] for e in lines() if e.get("hold_id") in holds and e.get("batch")), None)


def attach_batch(intent: str, name: str) -> None:
    """A batch found again after a lost answer: its latest hold waits for it like any other."""
    with _locked():
        waiting = [h for h in _intent_holds(intent) if h["outcome"] in ("reserved", "uncertain")]
        if waiting:
            settle_hold(waiting[-1], "batch-open", extra={"batch": name})


def give_up_intent(intent: str) -> None:
    """Never confirmed and no longer awaited: whatever was held stays counted, and can be reconciled."""
    with _locked():
        for h in _intent_holds(intent):
            if h["outcome"] in ("reserved", "batch-open"):
                settle_hold(h, "uncertain")


def open_since() -> Optional[float]:
    """When the oldest call still waiting for its outcome was made (the database copy stops short of it)."""
    return min((e["at"] for e in entries() if e.get("outcome") == "batch-open"
                or (e.get("outcome") == "reserved" and e.get("hold_id") in _live)), default=None)


# ---------------------------------------------------------------- paid requests that must never be sent twice
# A video request is written to the ledger BEFORE it is sent, at its estimated price, so a crash or a lost answer
# still counts as spent. Later lines with the same request_id say what happened; a line that shows nothing was
# charged carries a negative amount, so every total stays right without a line ever being rewritten.

_sending: set = set()      # request ids whose call is running in this process right now


def open_request(model: str, est_usd: float, *, request_type: str, attempt: int, shot: Optional[str],
                 fingerprint: str, seconds: float = 0.0) -> Optional[dict]:
    """Write down a request that is about to be sent. None = an earlier request for the same shot (or the same
    start picture) is still unresolved, so this one must not be sent; blocking() says which."""
    limits = _limits()
    video = video_of(project.get()) if limits[0] else ""
    with _locked():
        if blocking(project.get() or "other", shot, fingerprint):
            return None
        from app.studio.autonomy import guard_spend
        guard_spend(est_usd)
        _check(limits, est_usd, est_usd, video)
        req = {"request_id": uuid.uuid4().hex[:16], "request_type": request_type, "attempt": attempt, "shot": shot,
               "fingerprint": fingerprint, "provider": "google", "est_usd": round(est_usd, 6), "operation_id": None}
        meters = _current()
        e = record(model, usd=est_usd, seconds=seconds, note="AI video clip", meters=meters,
                   extra={**req, "outcome": "submitted", "may_have_charged": True})
        _sending.add(req["request_id"])
        _note(model, req["request_id"])
        return {**req, "model": model, "project": e["project"], "at": e["at"], "video": e.get("video", ""),
                "meters": meters}


def settle(req: dict, outcome: str, may_have_charged: bool, *, operation_id: str = "", delivered: bool = True,
           detail: str = "", usd: Optional[float] = None) -> None:
    """What happened to a request: submitted (accepted, still being made), success, confirmed_failure, unknown, or
    reconciled (the creator checked). Takes the estimate back off the totals when nothing was charged."""
    with _locked():
        cur = video_requests().get(req["request_id"]) or {}
        counted = cur.get("counted_usd", 0.0)
        usd = ((req["est_usd"] if usd is None else usd) if may_have_charged else 0.0) - counted
        extra = {k: req.get(k) for k in ("request_id", "request_type", "attempt", "shot", "fingerprint", "provider",
                                          "est_usd")}
        extra.update(operation_id=operation_id or cur.get("operation_id"), outcome=outcome,
                     may_have_charged=may_have_charged, delivered=delivered, adjustment=True)
        if detail:
            extra["detail"] = detail[:300]
        extra["project"] = req["project"]
        extra["video"] = req.get("video", "")
        if req.get("at"):
            extra["at"] = req["at"]        # counted in the month the request was made
        record(req["model"], usd=usd, note="AI video clip", extra=extra, meters=req.get("meters"))
        if outcome != "submitted":
            _sending.discard(req["request_id"])


def video_requests(project_slug: Optional[str] = None) -> dict:
    """request_id → its latest state, with counted_usd = what the totals currently include for it."""
    out: dict = {}
    for e in entries(project_slug=project_slug):
        rid = e.get("request_id")
        if rid:
            r = out.setdefault(rid, {"counted_usd": 0.0, "at": e["at"]})
            r.update({k: v for k, v in e.items() if k not in ("at", "usd", "adjustment")})
            r["counted_usd"] = round(r["counted_usd"] + e["usd"], 6)
    return out


def is_unresolved(r: dict) -> bool:
    """Nobody knows yet whether it was charged, or it was charged and the clip never arrived."""
    return r.get("outcome") in ("submitted", "unknown") or (r.get("outcome") == "success" and not r.get("delivered", True))


def unresolved(project_slug: Optional[str] = None) -> list:
    return [r for r in video_requests(project_slug).values() if is_unresolved(r)]


def blocking(project_slug: str, shot: Optional[str], fingerprint: str) -> Optional[dict]:
    return next((r for r in unresolved(project_slug)
                 if r.get("fingerprint") == fingerprint or (shot and r.get("shot") == shot)), None)


def _video_uncertain(r: dict) -> bool:
    return is_unresolved(r) or (r.get("outcome") == "confirmed_failure" and bool(r.get("may_have_charged")))


def reconcile(request_id: str, charged: bool, usd: Optional[float] = None) -> dict:
    """The creator checked the provider's billing: record what was really charged for a video request. Also covers a
    request counted although Google refused or failed it (429, "status: failed"). The earlier lines stay."""
    with _locked():
        r = video_requests().get(request_id)
        if not r:
            raise KeyError(request_id)
        if request_id in _sending:
            raise ValueError("This request is still being sent - wait for it to finish.")
        if not _video_uncertain(r):
            raise ValueError("This request is already settled.")
        amount = (r.get("est_usd", 0.0) if usd is None else usd) if charged else 0.0
        settle(r, "reconciled", charged, usd=amount, detail="checked by the creator: "
               + (f"charged ${amount:.4f}" if charged else "not charged"))
        return video_requests()[request_id]


def uncertain() -> list:
    """Charges counted without a known outcome, each with whether it can be reconciled now."""
    out = []
    for e in entries():
        if e.get("hold_id") and e.get("outcome") in ("reserved", "uncertain", "batch-open"):
            why = ""
            if e["outcome"] == "batch-open" and video_of(e.get("project")):
                why = "the picture batch is still waiting - let it finish, or switch to Draw now"
            elif e["hold_id"] in _live and e["outcome"] == "reserved":
                why = "the call is still running"
            out.append({"id": e["hold_id"], "type": "call", "why_not": why, **{k: e.get(k) for k in
                       ("at", "project", "video", "step", "model", "kind", "usd", "outcome")}})
    for rid, r in video_requests().items():
        if _video_uncertain(r):
            out.append({"id": rid, "type": "video request", "why_not": "the call is still running" if rid in _sending
                        else "", "usd": r.get("counted_usd", 0.0), **{k: r.get(k) for k in
                        ("at", "project", "video", "step", "model", "kind", "outcome")}})
    return sorted(out, key=lambda x: -(x.get("at") or 0))


def reconcile_charge(entry_id: str, charged_usd: float, note: str = "") -> dict:
    """What Google's billing showed for one uncertain charge (0 = not charged), on your word only. A correcting line is
    added with the date and the old and new amounts; nothing already written is changed."""
    if automatic.get():
        raise PermissionError("Only you can reconcile a charge")
    if not (0 <= charged_usd <= 100000):          # also refuses nan and inf
        raise ValueError("Enter the amount Google charged (0 if it did not)")
    with _locked():
        if entry_id in video_requests():
            was = video_requests()[entry_id].get("counted_usd", 0.0)
            reconcile(entry_id, charged_usd > 0, charged_usd)
        else:
            of = [e for e in lines() if e.get("hold_id") == entry_id]
            if not of:
                raise KeyError(entry_id)
            h = _hold_from(of)
            if h["outcome"] not in ("reserved", "uncertain", "batch-open"):
                raise ValueError("This charge is already settled.")
            if entry_id in _live and h["outcome"] == "reserved":
                raise ValueError("This call is still running - wait for it to finish.")
            if h["outcome"] == "batch-open" and video_of(h["project"]):
                raise ValueError("This picture batch is still waiting - let it finish, or switch to Draw now.")
            was = h["counted"]
            settle_hold(h, "reconciled", charged_usd, extra={"reconciled": {
                "was": was, "now": charged_usd, "note": note[:300], "by": "creator", "on": round(time.time(), 2)}})
    return {"id": entry_id, "was": was, "now": charged_usd}


def summary(month: Optional[str] = None, project_slug: Optional[str] = None, budget: Optional[float] = None) -> dict:
    month = month if month or project_slug else time.strftime("%Y-%m")
    by = {k: defaultdict(float) for k in ("project", "kind", "model", "day", "step")}
    calls, total = 0, 0.0
    for e in entries(month, project_slug):
        calls += 0 if e.get("adjustment") else 1      # a follow-up line on a request is not another call
        total += e["usd"]
        by["project"][e["project"]] += e["usd"]
        by["kind"][e["kind"]] += e["usd"]
        by["model"][e["model"]] += e["usd"]
        by["step"][e.get("step") or "other"] += e["usd"]
        by["day"][time.strftime("%Y-%m-%d", time.localtime(e["at"]))] += e["usd"]
    out = {"month": month, "calls": calls, "usd": round(total, 4),
           **{f"by_{k}": {kk: round(vv, 4) for kk, vv in sorted(v.items(), key=lambda x: -x[1])} for k, v in by.items()}}
    if not project_slug:
        b = config.MONTHLY_BUDGET_USD if budget is None else budget
        out["budget_usd"] = b or None
        out["over_budget"] = bool(b and total > b)
    return out


def month_total() -> float:
    return sum(e["usd"] for e in entries(time.strftime("%Y-%m")))


def wrap_client(client, refused=lambda e: False, starting=lambda: None) -> None:
    """Every call made through this google-genai client is held before it is sent and settled afterwards.
    refused(error) = True only when the call surely cost nothing (never sent, or refused); starting() runs first."""
    models = client.models
    orig, orig_stream = models.generate_content, models.generate_content_stream

    def hold_for(a, k) -> tuple:
        from app.core import cancel
        cancel.check()   # every paid text/image/voice call is a checkpoint for Stop
        model = k.get("model") or (a[0] if a else "")
        most, known = bound(model, k.get("contents"), k.get("config"))
        hold = reserve(model, most, agent_usd=known, extra={"run": trace.describe(k.get("contents"), k.get("config"))})
        starting()
        return model, hold

    def settle_answer(model: str, hold: dict, resp) -> None:
        u = _usage(model, resp)
        if u:
            answer = trace.output(resp)
            _settle_quietly(hold, "charged", u[2], u[0], u[1], note=u[3], extra={"answer": answer} if answer else None)
        else:            # an answer that doesn't say what it used: keep the whole hold
            _settle_quietly(hold, "uncertain", extra={"detail": "no usage data"})

    def failed(hold: dict, e: BaseException) -> None:
        _settle_quietly(hold, "released" if refused(e) else "uncertain",
                        extra={"detail": f"{type(e).__name__}: {e}"[:300]})

    def generate_content(*a, **k):
        model, hold = hold_for(a, k)
        try:
            resp = orig(*a, **k)
        except BaseException as e:
            failed(hold, e)
            raise
        settle_answer(model, hold, resp)
        return resp

    def generate_content_stream(*a, **k):
        model, hold = hold_for(a, k)
        last, done = None, False
        try:
            for chunk in orig_stream(*a, **k):
                last = chunk
                yield chunk
            done = True
        except Exception as e:
            failed(hold, e)
            done = None
            raise
        finally:
            if done:
                settle_answer(model, hold, last)
            elif done is False:          # abandoned part-way
                _settle_quietly(hold, "uncertain")

    models.generate_content = generate_content
    models.generate_content_stream = generate_content_stream
