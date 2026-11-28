"""Stopping a project's running work.

Every job runs with a token (project, epoch). Stopping a project bumps its epoch, so the running job and
everything queued behind it see that they are stale. They stop at the next checkpoint: before every AI call (so
nothing more is paid for), between shots and at each progress update. A call already in flight finishes and its
result is kept - e.g. an AI video clip Google is already rendering is collected, not thrown away.
"""
import contextvars
import threading
import time
from typing import Dict, Optional, Tuple


class Stopped(BaseException):
    """The creator stopped this project's work. A BaseException on purpose: the pipeline's many
    best-effort `except Exception` blocks must not swallow it and carry on."""


_lock = threading.Lock()
_epoch: Dict[str, int] = {}
token: contextvars.ContextVar[Optional[Tuple[str, int]]] = contextvars.ContextVar("stop_token", default=None)


def epoch(slug: str) -> int:
    with _lock:
        return _epoch.get(slug, 0)


def stop(slug: str) -> None:
    with _lock:
        _epoch[slug] = _epoch.get(slug, 0) + 1


def stale(tok: Optional[Tuple[str, int]] = None) -> bool:
    tok = tok or token.get()
    return bool(tok) and epoch(tok[0]) != tok[1]


def check() -> None:
    """Raise Stopped if the current job was stopped (no-op outside a job)."""
    if stale():
        raise Stopped("Stopped by you")


def sleep(seconds: float) -> None:
    """time.sleep that wakes up early (and raises) when the job is stopped."""
    end = time.time() + seconds
    while True:
        check()
        left = end - time.time()
        if left <= 0:
            return
        time.sleep(min(1.0, left))
