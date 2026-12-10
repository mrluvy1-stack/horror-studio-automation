"""Durable SQLite production queue with atomic claiming, retries and slot idempotency."""
import json, os, sqlite3, uuid
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = os.getenv("QUEUE_DB_PATH", "/data/horror_studio.db")


def _connect():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    return db


def initialize():
    with _connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
          id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
          max_attempts INTEGER NOT NULL DEFAULT 3, created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL, scheduled_at TEXT, output_path TEXT, error TEXT,
          schedule_key TEXT
        )""")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}
        if "schedule_key" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN schedule_key TEXT")
        db.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status_created ON jobs(status, created_at)")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_schedule_key ON jobs(schedule_key) WHERE schedule_key IS NOT NULL")


def _new_job(kind, payload, scheduled_at=None, schedule_key=None):
    now = datetime.now(timezone.utc).isoformat()
    return {
        "id": str(uuid.uuid4()), "kind": kind, "payload": payload,
        "status": "queued", "attempts": 0, "created_at": now,
        "scheduled_at": scheduled_at, "schedule_key": schedule_key,
    }


def enqueue(kind: str, payload: dict, scheduled_at: str | None = None) -> dict:
    if kind not in {"short", "longform"}:
        raise ValueError("kind must be short or longform")
    job = _new_job(kind, payload, scheduled_at)
    with _connect() as db:
        db.execute("""INSERT INTO jobs
            (id,kind,payload,status,created_at,updated_at,scheduled_at)
            VALUES(?,?,?,?,?,?,?)""",
            (job["id"], kind, json.dumps(payload), "queued",
             job["created_at"], job["created_at"], scheduled_at))
    return job


def enqueue_scheduled(kind: str, payload: dict, schedule_key: str) -> dict:
    """Idempotently add a production slot exactly once."""
    if kind not in {"short", "longform"}:
        raise ValueError("kind must be short or longform")
    if not schedule_key or not schedule_key.strip():
        raise ValueError("schedule_key is required")
    job = _new_job(kind, payload, schedule_key=schedule_key.strip())
    with _connect() as db:
        db.execute("""INSERT OR IGNORE INTO jobs
            (id,kind,payload,status,created_at,updated_at,schedule_key)
            VALUES(?,?,?,?,?,?,?)""",
            (job["id"], kind, json.dumps(payload), "queued",
             job["created_at"], job["created_at"], job["schedule_key"]))
        row = db.execute("SELECT * FROM jobs WHERE schedule_key=?",
                         (job["schedule_key"],)).fetchone()
        return _decode(row)


def claim_next() -> dict | None:
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT * FROM jobs WHERE status='queued'
            AND (scheduled_at IS NULL OR scheduled_at<=?)
            ORDER BY created_at LIMIT 1""", (now,)).fetchone()
        if row is None:
            return None
        db.execute("""UPDATE jobs SET status='processing',attempts=attempts+1,
            updated_at=? WHERE id=? AND status='queued'""", (now, row["id"]))
        return get_job(row["id"], db)


def get_job(job_id: str, db=None):
    if db is not None:
        row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    else:
        with _connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return _decode(row) if row else None


def _decode(row):
    item = dict(row)
    item["payload"] = json.loads(item["payload"])
    return item


def list_jobs(limit: int = 30):
    with _connect() as db:
        return [_decode(row) for row in db.execute(
            "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?",
            (min(max(limit, 1), 100),)).fetchall()]


def complete(job_id: str, output_path: str):
    with _connect() as db:
        db.execute("""UPDATE jobs SET status='ready',output_path=?,error=NULL,updated_at=?
            WHERE id=? AND status='processing'""",
            (output_path, datetime.now(timezone.utc).isoformat(), job_id))


def fail(job_id: str, error: str):
    with _connect() as db:
        row = db.execute("SELECT attempts,max_attempts FROM jobs WHERE id=?",
                         (job_id,)).fetchone()
        if not row:
            return
        status = "queued" if row["attempts"] < row["max_attempts"] else "failed"
        db.execute("UPDATE jobs SET status=?,error=?,updated_at=? WHERE id=?",
                   (status, str(error)[:2000], datetime.now(timezone.utc).isoformat(), job_id))
        return status


def defer(job_id: str, error: str, retry_at: str):
    """Pause a job without consuming retries, for example until the UTC AI quota reset."""
    with _connect() as db:
        db.execute("""UPDATE jobs SET status='queued',attempts=MAX(0,attempts-1),
            scheduled_at=?,error=?,updated_at=? WHERE id=? AND status='processing'""",
            (retry_at, str(error)[:2000], datetime.now(timezone.utc).isoformat(), job_id))


def recover_interrupted() -> int:
    with _connect() as db:
        cursor = db.execute(
            "UPDATE jobs SET status='queued',attempts=MAX(0,attempts-1),updated_at=? WHERE status='processing'",
            (datetime.now(timezone.utc).isoformat(),),
        )
        return cursor.rowcount
