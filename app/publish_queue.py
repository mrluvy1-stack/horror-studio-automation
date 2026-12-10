"""Separate durable queue for videos that have already passed production QA."""
import json
import sqlite3
from datetime import datetime, timezone
from app.queue import DB_PATH, _connect


def initialize_publish_queue():
    with _connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS publications (
            id TEXT PRIMARY KEY,
            production_job_id TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL,
            payload TEXT NOT NULL,
            video_path TEXT NOT NULL,
            publish_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 3,
            youtube_video_id TEXT,
            error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_publications_due ON publications(status,publish_at)")


def enqueue_publication(production_job_id: str, kind: str, payload: dict,
                        video_path: str, publish_at: str) -> dict:
    from uuid import uuid4
    if kind not in {"short", "longform"}:
        raise ValueError("kind must be short or longform")
    if not production_job_id or not video_path or not publish_at:
        raise ValueError("production job, video path and publish time are required")
    # Require timezone-aware ISO-8601 timestamps to avoid ambiguous schedules.
    parsed = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("publish_at must include a timezone")
    now = datetime.now(timezone.utc).isoformat()
    item = {
        "id": str(uuid4()), "production_job_id": production_job_id,
        "kind": kind, "payload": payload, "video_path": video_path,
        "publish_at": parsed.astimezone(timezone.utc).isoformat(),
        "status": "queued", "attempts": 0, "created_at": now,
    }
    with _connect() as db:
        db.execute("""INSERT OR IGNORE INTO publications
            (id,production_job_id,kind,payload,video_path,publish_at,status,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)""",
            (item["id"], production_job_id, kind, json.dumps(payload), video_path,
             item["publish_at"], "queued", now, now))
        row = db.execute("SELECT * FROM publications WHERE production_job_id=?",
                         (production_job_id,)).fetchone()
        return _decode(row)


def _decode(row):
    item = dict(row)
    item["payload"] = json.loads(item["payload"])
    return item


def claim_next_publication():
    """Claim the next ready-to-upload video, even when its YouTube publish time is later."""
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT * FROM publications
            WHERE status IN ('queued','uploaded')
            ORDER BY publish_at LIMIT 1""").fetchone()
        if row is None:
            return None
        db.execute("""UPDATE publications SET status='publishing',
            attempts=attempts+1,updated_at=? WHERE id=? AND status IN ('queued','uploaded')""",
            (now, row["id"]))
        updated = db.execute("SELECT * FROM publications WHERE id=?", (row["id"],)).fetchone()
        item = _decode(updated)
        item["already_uploaded"] = bool(item.get("youtube_video_id"))
        return item


def claim_due_publication():
    """Legacy due-only claim helper retained for queue inspection tests."""
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT * FROM publications
            WHERE status='queued' AND publish_at<=?
            ORDER BY publish_at LIMIT 1""", (now,)).fetchone()
        if row is None:
            return None
        db.execute("""UPDATE publications SET status='publishing',
            attempts=attempts+1,updated_at=? WHERE id=? AND status='queued'""",
            (now, row["id"]))
        updated = db.execute("SELECT * FROM publications WHERE id=?", (row["id"],)).fetchone()
        return _decode(updated)


def mark_publication_uploaded(publication_id: str, youtube_video_id: str):
    if not youtube_video_id:
        raise ValueError("YouTube video ID is required")
    with _connect() as db:
        db.execute("""UPDATE publications SET status='uploaded',
            youtube_video_id=?,updated_at=?
            WHERE id=? AND status='publishing'""",
            (youtube_video_id, datetime.now(timezone.utc).isoformat(), publication_id))


def complete_publication(publication_id: str, youtube_video_id: str, warning: str | None = None):
    if not youtube_video_id:
        raise ValueError("YouTube video ID is required")
    with _connect() as db:
        db.execute("""UPDATE publications SET status='scheduled',
            youtube_video_id=?,error=?,updated_at=?
            WHERE id=? AND status IN ('publishing','uploaded')""",
            (youtube_video_id, warning, datetime.now(timezone.utc).isoformat(), publication_id))


def fail_publication(publication_id: str, error: str):
    with _connect() as db:
        row = db.execute("SELECT attempts,max_attempts FROM publications WHERE id=?",
                         (publication_id,)).fetchone()
        if not row:
            return
        status = "queued" if row["attempts"] < row["max_attempts"] else "failed"
        db.execute("UPDATE publications SET status=?,error=?,updated_at=? WHERE id=?",
                   (status, str(error)[:2000], datetime.now(timezone.utc).isoformat(),
                    publication_id))
        return status


def list_publications(limit: int = 30):
    with _connect() as db:
        rows = db.execute("SELECT * FROM publications ORDER BY publish_at LIMIT ?",
                          (min(max(limit, 1), 100),)).fetchall()
        return [_decode(row) for row in rows]


def recover_interrupted_publications() -> int:
    with _connect() as db:
        cur = db.execute("""UPDATE publications
            SET status=CASE WHEN youtube_video_id IS NOT NULL THEN 'uploaded' ELSE 'queued' END,
            attempts=MAX(0,attempts-1),updated_at=?
            WHERE status='publishing'""", (datetime.now(timezone.utc).isoformat(),))
        return cur.rowcount
