"""Durable autonomy records. A configured Postgres never silently falls back to a second queue."""
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from app import db
from app.core import config

SCHEMA = db.MIGRATIONS / "008_autonomy.sql"
FIELDS = {
    "autonomy_jobs": "project_slug stage status payload_json attempts max_attempts last_error created_at updated_at",
    "horizon_snapshots": "channel_id video_id project_slug horizon_hours metrics_json captured_at",
    "experiments": "channel_id name hypothesis treatment_type control_json variant_json status result_json created_at completed_at",
    "ingestion_items": "source external_id url title content freshness_score metadata_json ingested_at",
    "upgrade_proposals": "source category title description branch_name status eval_json created_at updated_at",
}
DATES = {"created_at", "updated_at", "captured_at", "ingested_at"}


class AutonomyStore:
    def __init__(self, path: Optional[Path] = None):
        self.postgres = path is None and bool(db.url())
        self.path = path or config.ROOT / "workspace" / "autonomy.db"

    @contextmanager
    def _connect(self, write: bool = False):
        if self.postgres:
            with db.conn() as c:
                yield c
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'upgrade_proposals'").fetchone():
                c.executescript(SCHEMA.read_text(encoding="utf-8"))
            with c:
                if write:
                    c.execute("BEGIN IMMEDIATE")
                yield c
        finally:
            c.close()

    def _execute(self, c, sql: str, args=()):
        return c.execute(sql.replace("?", "%s") if self.postgres else sql, tuple(args))

    def _values(self, values: dict) -> list:
        if self.postgres:
            from psycopg.types.json import Jsonb
            encode = Jsonb
        else:
            encode = json.dumps
        return [encode(v) if k.endswith("_json") and v is not None else v for k, v in values.items()]

    def _row(self, row) -> Optional[dict]:
        if row is None:
            return None
        return {k: json.loads(v) if not self.postgres and k.endswith("_json") and v is not None else v
                for k, v in dict(row).items()}

    @staticmethod
    def _validate(table: str, values: dict) -> None:
        if table not in FIELDS or set(values) - set(FIELDS[table].split()):
            raise ValueError("Unknown autonomy table or column")

    def create(self, table: str, *, record_id: Optional[str] = None, **values) -> Optional[dict]:
        self._validate(table, values)
        for col in DATES.intersection(FIELDS[table].split()):
            values.setdefault(col, time.time())
        values["id"] = record_id or uuid.uuid4().hex
        cols, bind = ", ".join(values), ", ".join("?" for _ in values)
        sql = f"INSERT INTO {table} ({cols}) VALUES ({bind}) ON CONFLICT (id) DO NOTHING RETURNING *"  # noqa: S608
        with self._connect(write=True) as c:
            return self._row(self._execute(c, sql, self._values(values)).fetchone())

    def get(self, table: str, record_id: str) -> Optional[dict]:
        self._validate(table, {})
        with self._connect() as c:
            return self._row(self._execute(c, f"SELECT * FROM {table} WHERE id = ?", (record_id,)).fetchone())  # noqa: S608

    def list(self, table: str, **filters) -> list:
        self._validate(table, filters)
        where = " WHERE " + " AND ".join(f"{k} = ?" for k in filters) if filters else ""
        with self._connect() as c:
            return [self._row(r) for r in self._execute(
                c, f"SELECT * FROM {table}{where} ORDER BY id", self._values(filters)).fetchall()]  # noqa: S608

    def update(self, table: str, record_id: str, **values) -> Optional[dict]:
        self._validate(table, values)
        if not values:
            return self.get(table, record_id)
        if "updated_at" in FIELDS[table]:
            values.setdefault("updated_at", time.time())
        assignments = ", ".join(f"{k} = ?" for k in values)
        sql = f"UPDATE {table} SET {assignments} WHERE id = ? RETURNING *"  # noqa: S608
        with self._connect(write=True) as c:
            return self._row(self._execute(c, sql, (*self._values(values), record_id)).fetchone())

    def delete(self, table: str, record_id: str) -> bool:
        self._validate(table, {})
        with self._connect(write=True) as c:
            return bool(self._execute(c, f"DELETE FROM {table} WHERE id = ?", (record_id,)).rowcount)  # noqa: S608

    def enqueue(self, stage: str, payload: dict, *, job_id: Optional[str] = None, max_attempts: int = 3) -> Optional[dict]:
        return self.create("autonomy_jobs", record_id=job_id, stage=stage, status="queued",
                           payload_json=payload, max_attempts=max_attempts)

    def claim(self, stage: str) -> Optional[dict]:
        lock = " FOR UPDATE SKIP LOCKED" if self.postgres else ""
        with self._connect(write=True) as c:
            sql = """SELECT id FROM autonomy_jobs WHERE stage = ? AND status = 'queued'
                     AND attempts < max_attempts ORDER BY created_at, id LIMIT 1"""
            row = self._execute(c, sql + lock, (stage,)).fetchone()
            if not row:
                return None
            return self._row(self._execute(c, """UPDATE autonomy_jobs SET status = 'running',
                attempts = attempts + 1, updated_at = ? WHERE id = ? RETURNING *""", (time.time(), row["id"])).fetchone())

    def finish(self, job: dict, *, project_slug: Optional[str] = None, error: Optional[str] = None,
               retry: bool = False) -> bool:
        status = "done" if error is None else "queued" if retry and job["attempts"] < job["max_attempts"] else "failed"
        with self._connect(write=True) as c:
            return bool(self._execute(c, """UPDATE autonomy_jobs SET project_slug = COALESCE(?, project_slug),
                status = ?, last_error = ?, updated_at = ? WHERE id = ? AND status = 'running' AND attempts = ?""",
                (project_slug, status, error, time.time(), job["id"], job["attempts"])).rowcount)
