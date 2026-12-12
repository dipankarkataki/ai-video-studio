"""Spend tracking: every Gemini call is recorded with its tokens and an estimated price.

- One append-only ledger per month: workspace/costs/YYYY-MM.jsonl (kept when a project is deleted).
- Each entry is tagged with the project it was made for (a context variable set by the job runner), so the studio
  can show spend per video, per step and per month.
- Prices are estimates from .env (PRICE_* per 1M tokens, VEO_PRICE_PER_SECOND). Your Google bill is the truth.
- Budgets are soft: going over one shows a warning, it never blocks work.
- Meters (meter()) measure what one piece of work spends while it runs - e.g. one agent - so an agent's own budget
  can be enforced as it works. Meters nest and follow the work into helper threads (context variables).
"""
import contextvars
import json
from contextlib import contextmanager
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Optional

from app.core import config

project: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("project", default=None)
step: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("step", default=None)

DIR = config.ROOT / "workspace" / "costs"


class Meter:
    """Spend and calls of one piece of work (thread-safe: tools may run in parallel)."""

    def __init__(self, label: str = ""):
        self.label, self.usd, self.calls = label, 0.0, 0
        self._lock = threading.Lock()

    def add(self, usd: float) -> None:
        with self._lock:
            self.usd += usd
            self.calls += 1


_meters: contextvars.ContextVar[tuple] = contextvars.ContextVar("meters", default=())


@contextmanager
def meter(label: str = ""):
    """Measure everything recorded inside this block (and in threads started from it with a copied context)."""
    m = Meter(label)
    token = _meters.set(_meters.get() + (m,))
    try:
        yield m
    finally:
        _meters.reset(token)
_lock = threading.Lock()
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


def record(model: str, tokens_in: int = 0, tokens_out: int = 0, usd: Optional[float] = None,
           seconds: float = 0.0, note: str = "") -> dict:
    kind = kind_of(model)
    if usd is None:
        fast = kind == "text" and model == config.GEMINI_FAST_MODEL != config.GEMINI_TEXT_MODEL
        usd = price("text_fast" if fast else kind, tokens_in, tokens_out)
    e = {"at": round(time.time(), 2), "project": project.get() or "other", "step": step.get() or "",
         "model": model, "kind": kind, "in": int(tokens_in), "out": int(tokens_out),
         "seconds": round(seconds, 2), "usd": round(usd, 6)}
    if note:
        e["note"] = note
    with _lock:
        DIR.mkdir(parents=True, exist_ok=True)
        with _file(e["at"]).open("a", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    for m in _meters.get():
        m.add(e["usd"])
    return e


def record_response(model: str, resp) -> None:
    """Record a generate_content response's usage (works for text, image and TTS models)."""
    u = getattr(resp, "usage_metadata", None)
    if u is None:
        return
    tin = (u.prompt_token_count or 0) + (getattr(u, "tool_use_prompt_token_count", 0) or 0)
    tout = (u.candidates_token_count or 0) + (getattr(u, "thoughts_token_count", 0) or 0)
    cached = int(getattr(u, "cached_content_token_count", 0) or 0)
    if cached:   # Gemini bills repeated prompt text (implicit caching) at a quarter of the input price
        kind = kind_of(model)
        fast = kind == "text" and model == config.GEMINI_FAST_MODEL != config.GEMINI_TEXT_MODEL
        p_in, p_out = config.PRICES.get("text_fast" if fast else kind, config.PRICES["text"])
        usd = (tin - cached) / 1e6 * p_in + cached / 1e6 * p_in * CACHED_INPUT_RATE + tout / 1e6 * p_out
        record(model, tin, tout, usd=usd, note=f"{cached} cached input tokens")
        return
    record(model, tin, tout)


def entries(month: Optional[str] = None, project_slug: Optional[str] = None):
    files = [DIR / f"{month}.jsonl"] if month else sorted(DIR.glob("*.jsonl"))
    for f in files:
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if project_slug is None or e.get("project") == project_slug:
                yield e


def summary(month: Optional[str] = None, project_slug: Optional[str] = None, budget: Optional[float] = None) -> dict:
    month = month if month or project_slug else time.strftime("%Y-%m")
    by = {k: defaultdict(float) for k in ("project", "kind", "model", "day", "step")}
    calls, total = 0, 0.0
    for e in entries(month, project_slug):
        calls += 1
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


def wrap_client(client) -> None:
    """Record the usage of every call made through this google-genai client."""
    models = client.models
    orig, orig_stream = models.generate_content, models.generate_content_stream

    def generate_content(*a, **k):
        from app.core import cancel
        cancel.check()   # every paid text/image/voice call is a checkpoint for Stop
        resp = orig(*a, **k)
        record_response(k.get("model") or (a[0] if a else ""), resp)
        return resp

    def generate_content_stream(*a, **k):
        from app.core import cancel
        cancel.check()
        last = None
        for chunk in orig_stream(*a, **k):
            last = chunk
            yield chunk
        if last is not None:
            record_response(k.get("model") or (a[0] if a else ""), last)

    models.generate_content = generate_content
    models.generate_content_stream = generate_content_stream
