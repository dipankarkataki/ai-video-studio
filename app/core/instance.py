"""One studio per projects folder.

The background job queues and file locks live inside one process. A second copy of the app (or uvicorn
--workers 2) working on the same projects folder would overwrite each other's project.json - so the second copy
refuses to start instead.
"""
import fcntl
import os
from pathlib import Path
from typing import Optional

_handle = None


def acquire(folder: Path) -> None:
    global _handle
    folder.mkdir(parents=True, exist_ok=True)
    f = open(folder / ".studio.lock", "w")  # noqa: SIM115 - held open for the life of the process
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        raise RuntimeError("Another copy of the studio is already running on this projects folder. "
                           "Close it first (or open http://127.0.0.1:8000 in your browser).") from None
    f.write(str(os.getpid()))
    f.flush()
    _handle = f


def release() -> Optional[bool]:
    global _handle
    if _handle:
        fcntl.flock(_handle, fcntl.LOCK_UN)
        _handle.close()
        _handle = None
        return True
    return None
