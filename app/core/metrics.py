"""Local usage metrics for the Studio Doctor's UX audit - measured on this computer, never sent anywhere.

- Every API request: its route (the template, e.g. /api/projects/{slug}), method, status and time taken, kept in a
  bounded window per route (WINDOW most recent) - memory stays flat however long the studio runs.
- Errors the page itself hits (JavaScript errors, failed actions), reported by the browser to /api/telemetry/error,
  in a bounded list (MAX_ERRORS), de-duplicated by message and place.
The Doctor turns them into findings: slow pages, actions that often fail, and errors on screen. A snapshot is saved
with each audit (workspace/metrics.json) so the evidence survives a restart.
"""
import json
import re
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, List

from app.core import config

WINDOW = 200              # requests remembered per route
MAX_ERRORS = 200          # distinct page errors remembered
FILE = config.ROOT / "workspace" / "metrics.json"
_lock = threading.Lock()
_routes: Dict[str, Deque[tuple]] = defaultdict(lambda: deque(maxlen=WINDOW))   # "GET /api/x" → (at, ms, status)
_errors: Dict[str, dict] = {}


async def middleware(request, call_next):
    t0 = time.perf_counter()
    status = 500
    try:
        resp = await call_next(request)
        status = resp.status_code
        return resp
    finally:
        route = request.scope.get("route")
        path = getattr(route, "path", None)
        if path and path.startswith("/api/") and not path.startswith("/api/telemetry"):
            ms = (time.perf_counter() - t0) * 1000
            with _lock:
                _routes[f"{request.method} {path}"].append((time.time(), round(ms, 1), status))


def record_error(message: str, where: str, page: str, kind: str = "js") -> None:
    msg = re.sub(r"\s+", " ", str(message))[:300]
    key = f"{kind}|{msg}|{where[:120]}"
    with _lock:
        e = _errors.get(key)
        if e:
            e["count"] += 1
            e["last"] = time.time()
            e["pages"] = sorted(set(e["pages"]) | {page[:60]})[:5]
            return
        if len(_errors) >= MAX_ERRORS:               # forget the oldest
            _errors.pop(min(_errors, key=lambda k: _errors[k]["last"]))
        _errors[key] = {"kind": kind, "message": msg, "where": where[:200], "pages": [page[:60]], "count": 1,
                        "first": time.time(), "last": time.time()}


def _pct(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p * (len(s) - 1))))]


def summary(since: float = 0.0) -> dict:
    """Per route: calls, p50/p95 time, failures (4xx/5xx); plus the page errors."""
    with _lock:
        routes = {k: list(v) for k, v in _routes.items()}
        errors = [dict(e) for e in _errors.values() if e["last"] >= since]
    out = {}
    for k, rows in routes.items():
        rows = [r for r in rows if r[0] >= since]
        if not rows:
            continue
        ms = [r[1] for r in rows]
        out[k] = {"calls": len(rows), "p50_ms": _pct(ms, 0.5), "p95_ms": _pct(ms, 0.95),
                  "client_errors": sum(1 for r in rows if 400 <= r[2] < 500),
                  "server_errors": sum(1 for r in rows if r[2] >= 500)}
    return {"routes": out, "errors": sorted(errors, key=lambda e: -e["count"])}


def save() -> None:
    try:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"at": time.time(), **summary(time.time() - 7 * 86400)}, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(FILE)
    except OSError:
        pass


def saved() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def reset() -> None:
    with _lock:
        _routes.clear()
        _errors.clear()
