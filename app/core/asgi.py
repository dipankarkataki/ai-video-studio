"""Small pieces for the studio's request middleware, written as plain ASGI (no BaseHTTPMiddleware: that wraps every
request, pictures and polling included, in an extra task and memory stream per layer)."""
from typing import Awaitable, Callable

Send = Callable[[dict], Awaitable[None]]


def watch_start(send: Send, on_start: Callable[[dict], None]) -> Send:
    """`send`, calling on_start(message) when the response starts (before it goes out: headers may still be changed)."""
    async def wrapped(message: dict) -> None:
        if message["type"] == "http.response.start":
            on_start(message)
        await send(message)
    return wrapped
