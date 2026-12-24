"""Local cooldown ledger for repeated operational failures, without provider error text."""
import json
import threading
import time
from collections import deque

from app.core import config

PROVIDERS = ("Gemini", "FFmpeg", "YouTube")
THRESHOLD = 3
WINDOW = 10 * 60
COOLDOWN = 20 * 60
FILE = config.ROOT / "workspace" / "provider-health.json"
_lock = threading.Lock()
_volatile = {}


def _load():
    if FILE in _volatile:
        return _volatile[FILE]
    try:
        state = json.loads(FILE.read_text(encoding="utf-8"))
        return {p: r for p, r in state.items()
                if p in PROVIDERS and isinstance(r, dict) and isinstance(r.get("until"), (int, float))
                and isinstance(r.get("failures"), list) and all(isinstance(at, (int, float)) for at in r["failures"])}
    except (OSError, ValueError, AttributeError):
        return {}


def failure(provider, *, now=None):
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider")
    now = time.time() if now is None else now
    with _lock:
        state = _load()
        previous = state.get(provider) or {}
        if previous.get("until", 0) > now:
            return
        failures = deque((at for at in previous.get("failures", []) if now - WINDOW <= at <= now), maxlen=THRESHOLD)
        failures.append(now)
        state[provider] = {"failures": list(failures), "until": now + COOLDOWN if len(failures) >= THRESHOLD else 0}
        _volatile[FILE] = state
        try:
            FILE.parent.mkdir(parents=True, exist_ok=True)
            temp = FILE.with_suffix(".tmp")
            temp.write_text(json.dumps(state), encoding="utf-8")
            temp.replace(FILE)
        except OSError:
            pass


def status(*, now=None):
    now = time.time() if now is None else now
    with _lock:
        return {p: {"state": "cooldown" if r.get("until", 0) > now else "available",
                    "retry_after": r.get("until") or None,
                    "recent_failures": sum(now - WINDOW <= at <= now for at in r.get("failures", []))}
                for p, r in _load().items() if p in PROVIDERS}


def blocked(*providers):
    return [p for p, row in status().items() if (not providers or p in providers) and row["state"] == "cooldown"]
