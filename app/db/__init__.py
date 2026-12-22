"""The studio database (Postgres in Docker - see docker-compose.yml): analytics history for learning.

DATABASE_URL in .env (local only). The studio works without it: every write is skipped and every read falls back to
the JSON files, so a stopped container never breaks production. Migrations in app/db/migrations run at start-up.
"""
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, List, Optional

from app.core import logs

log = logs.get("db")
MIGRATIONS = Path(__file__).parent / "migrations"
_ok: Optional[bool] = None
_checked_at = 0.0           # when _ok was last decided
RETRY_AFTER = 60.0          # seconds: a database found down is looked for again after this (it may start after the studio)
_lock = threading.Lock()    # migrations run one at a time
_state = threading.Lock()   # guards _ok, _checked_at and the pool
_pool = None                # a few open connections, reused (one TCP connection + login per query cost ~ms each)
_pool_url = ""


def url() -> str:
    return os.environ.get("DATABASE_URL", "")


def enabled() -> bool:
    """True when the database is configured and reachable. Checked once; after a failure, checked again at most every
    RETRY_AFTER seconds, so a database that starts after the studio is picked up without a restart."""
    global _ok, _checked_at
    if not url():
        return False
    with _state:
        if _ok is True or (_ok is False and time.monotonic() - _checked_at < RETRY_AFTER):
            return bool(_ok)
    try:
        import psycopg
        with psycopg.connect(url(), connect_timeout=3):
            ok = True
    except Exception as e:  # noqa: BLE001
        log.info("database not reachable (%s) - using the JSON files", type(e).__name__)
        ok = False
    with _state:
        if not ok and _ok is not False:
            _close_pool()           # its connections point at a database that is gone
        _ok, _checked_at = ok, time.monotonic()
    return ok


def reset() -> None:
    """Forget what is known about the database (the next use checks again) and close the open connections."""
    global _ok, _checked_at
    with _state:
        _ok, _checked_at = None, 0.0
        _close_pool()


def _close_pool() -> None:          # with _state held
    global _pool, _pool_url
    if _pool is not None:
        try:
            _pool.close(timeout=1)
        except Exception:  # noqa: BLE001 - closing what is already broken
            pass
    _pool, _pool_url = None, ""


def _get_pool():
    global _pool, _pool_url
    with _state:
        if _pool is None or _pool_url != url():
            _close_pool()
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
            _pool = ConnectionPool(url(), min_size=1, max_size=4, open=True, name="studio",
                                   kwargs={"connect_timeout": 5, "row_factory": dict_row},
                                   check=ConnectionPool.check_connection,      # a connection dropped meanwhile is replaced
                                   timeout=5)
            _pool_url = url()
        return _pool


@contextmanager
def conn():
    """A connection from the pool, as one transaction: committed when the block ends, rolled back on an error."""
    with _get_pool().connection() as c:
        yield c


def migrate() -> List[str]:
    """Apply new migrations in order (idempotent)."""
    if not enabled():
        return []
    done = []
    with _lock, conn() as c:
        c.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, at timestamptz DEFAULT now())")
        have = {r["name"] for r in c.execute("SELECT name FROM schema_migrations").fetchall()}
        for f in sorted(MIGRATIONS.glob("*.sql")):
            if f.name in have:
                continue
            c.execute(f.read_text(encoding="utf-8"))
            c.execute("INSERT INTO schema_migrations(name) VALUES (%s)", (f.name,))
            done.append(f.name)
    if done:
        log.info("database migrated: %s", ", ".join(done))
    return done


def execute(sql: str, params: Optional[tuple] = None) -> None:
    if not enabled():
        return
    with conn() as c:
        c.execute(sql, params)


def executemany(sql: str, rows: Iterable[tuple]) -> int:
    rows = list(rows)
    if not enabled() or not rows:
        return 0
    with conn() as c, c.cursor() as cur:
        cur.executemany(sql, rows)
    return len(rows)


def query(sql: str, params: Optional[tuple] = None) -> List[dict]:
    if not enabled():
        return []
    with conn() as c:
        return c.execute(sql, params).fetchall()
