"""The studio database (Postgres in Docker - see docker-compose.yml): analytics history for learning.

DATABASE_URL in .env (local only). The studio works without it: every write is skipped and every read falls back to
the JSON files, so a stopped container never breaks production. Migrations in app/db/migrations run at start-up.
"""
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, List, Optional

from app.core import logs

log = logs.get("db")
MIGRATIONS = Path(__file__).parent / "migrations"
_ok: Optional[bool] = None
_lock = threading.Lock()


def url() -> str:
    return os.environ.get("DATABASE_URL", "")


def enabled() -> bool:
    """True when the database is configured and reachable (checked once, re-checked after a failure)."""
    global _ok
    if not url():
        return False
    if _ok is None:
        try:
            import psycopg
            with psycopg.connect(url(), connect_timeout=3):
                _ok = True
        except Exception as e:  # noqa: BLE001
            log.info("database not reachable (%s) - using the JSON files", type(e).__name__)
            _ok = False
    return bool(_ok)


def reset() -> None:
    global _ok
    _ok = None


@contextmanager
def conn():
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(url(), connect_timeout=5, row_factory=dict_row) as c:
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
