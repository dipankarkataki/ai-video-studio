"""A keyed serial executor: work for the same key runs strictly in order, work for different keys runs in parallel,
all on ONE bounded thread pool.

Used for video steps (key = the video) and BHIM chat turns (key = the chat). It replaces one dedicated thread per
key, which stayed alive for the life of the studio: here a key's queue disappears the moment it is empty, so memory
and threads stay flat however many videos or chats there have been.

Each item runs in a copy of the context it was submitted from (like asyncio tasks): values set by one video's step
(the project being billed, its Stop token) can never leak into the next item a pool thread picks up.
"""
import contextvars
import logging
import threading
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable, Deque, Dict, Tuple

log = logging.getLogger("studio.executors")


class KeyedSerialExecutor:
    def __init__(self, max_workers: int, name: str):
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix=name)
        self._queues: Dict[str, Deque[Tuple[Future, contextvars.Context, Callable, tuple]]] = {}
        self._lock = threading.Lock()
        self.max_workers = max_workers

    def submit(self, key: str, fn: Callable, *args) -> Future:
        fut: Future = Future()
        item = (fut, contextvars.copy_context(), fn, args)
        with self._lock:
            q = self._queues.get(key)
            if q is not None:          # this key is already being worked on: run after what's queued
                q.append(item)
                return fut
            self._queues[key] = deque([item])
        self._pool.submit(self._drain, key)
        return fut

    def _drain(self, key: str) -> None:
        while True:
            with self._lock:
                q = self._queues[key]
                if not q:
                    del self._queues[key]          # nothing left for this key: no thread or queue is kept
                    return
                fut, ctx, fn, args = q.popleft()
            if not fut.set_running_or_notify_cancel():
                continue
            try:
                fut.set_result(ctx.run(fn, *args))
            except BaseException as e:  # noqa: BLE001 - delivered to whoever holds the future
                fut.set_exception(e)
                log.debug("keyed task %s failed: %s", key, e)

    def busy(self, key: str) -> bool:
        with self._lock:
            return key in self._queues

    def stats(self) -> dict:
        with self._lock:
            return {"keys": len(self._queues), "queued": sum(len(q) for q in self._queues.values()),
                    "max_workers": self.max_workers}
