"""Request guards for a local-only app.

- Only requests addressed to this computer are served (blocks DNS-rebinding: a web page that points its own domain
  at 127.0.0.1 still sends its own Host header).
- State-changing requests from another website's page are refused (blocks cross-site request forgery).
- Every id that becomes part of a file path is checked against a strict pattern (blocks path traversal).
"""
import re
from urllib.parse import urlparse

from fastapi import HTTPException
from fastapi.responses import JSONResponse

LOCAL_HOSTS = {"127.0.0.1", "localhost"}
SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")  # what storage.slugify produces


async def local_only(request, call_next):
    if request.scope.get("remote_ok"):       # arrived on the remote listener and was verified by app.core.remote.remote_guard
        return await call_next(request)
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
    if host not in LOCAL_HOSTS:
        return JSONResponse({"detail": "This app only accepts requests from this computer"}, status_code=403)
    origin = request.headers.get("origin")
    if origin and request.method not in ("GET", "HEAD", "OPTIONS"):
        if (urlparse(origin).hostname or "") not in LOCAL_HOSTS:
            return JSONResponse({"detail": "Cross-site request blocked"}, status_code=403)
    return await call_next(request)


def valid_slug(slug: str) -> bool:
    return bool(slug) and SLUG_RE.fullmatch(slug) is not None


def check_slug(slug: str) -> str:
    if not valid_slug(slug):
        raise HTTPException(404, "Project not found")
    return slug
