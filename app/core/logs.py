"""Logging: one rotating log file (logs/app.log) plus the console.

Unexpected errors get a short error id. The user sees the id and a plain message; the full traceback is only in
the log file, never in the browser.
"""
import logging
import secrets
import traceback
from logging.handlers import RotatingFileHandler

from fastapi.responses import JSONResponse

from app.core.asgi import watch_start
from app.core.config import ROOT

LOG_DIR = ROOT / "logs"
_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup(level: int = logging.INFO) -> None:
    root = logging.getLogger("studio")
    if root.handlers:
        return
    LOG_DIR.mkdir(exist_ok=True)
    fh = RotatingFileHandler(LOG_DIR / "app.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    fh.setFormatter(logging.Formatter(_FORMAT))
    ch = logging.StreamHandler()
    ch.setFormatter(logging.Formatter(_FORMAT))
    root.addHandler(fh)
    root.addHandler(ch)
    root.setLevel(level)


def get(name: str) -> logging.Logger:
    return logging.getLogger(f"studio.{name}")


def error_id() -> str:
    return secrets.token_hex(3)


def record(where: str, exc: BaseException) -> str:
    """Log an exception with its traceback; return the id to show the user."""
    eid = error_id()
    get(where).error("[%s] %s\n%s", eid, exc, "".join(traceback.format_exception(exc)))
    return eid


class RequestErrors:
    """An unexpected error becomes a short message with an id (the details go to logs/app.log). An error after the
    answer has started can only end the connection, as before."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        def mark(_message):
            nonlocal started
            started = True
        try:
            await self.app(scope, receive, watch_start(send, mark))
        except Exception as e:  # noqa: BLE001 - last-resort handler; HTTPExceptions never reach here
            if started:
                raise
            eid = record("api", e)
            await JSONResponse({"detail": f"Something went wrong (error {eid}). The details are in logs/app.log."},
                               status_code=500)(scope, receive, send)
