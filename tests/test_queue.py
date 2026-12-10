from datetime import datetime, timedelta, timezone
import pytest
from app import queue


def test_claim_and_complete_job(tmp_path, monkeypatch):
    monkeypatch.setattr(queue, "DB_PATH", str(tmp_path / "queue.db"))
    queue.initialize()
    job = queue.enqueue("short", {"title": "The Visitor"})
    claimed = queue.claim_next()
    assert claimed["id"] == job["id"]
    assert claimed["status"] == "processing"
    queue.complete(job["id"], "/tmp/final.mp4")
    finished = queue.get_job(job["id"])
    assert finished["status"] == "ready"
    assert finished["output_path"] == "/tmp/final.mp4"


def test_job_retries_until_max_attempts(tmp_path, monkeypatch):
    monkeypatch.setattr(queue, "DB_PATH", str(tmp_path / "queue.db"))
    queue.initialize()
    job = queue.enqueue("short", {})
    for expected in ("queued", "queued", "failed"):
        queue.claim_next()
        assert queue.fail(job["id"], "render failed") == expected
    assert queue.get_job(job["id"])["attempts"] == 3


def test_recover_interrupted_job_without_consuming_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(queue, "DB_PATH", str(tmp_path / "queue.db"))
    queue.initialize()
    job = queue.enqueue("short", {})
    queue.claim_next()
    assert queue.recover_interrupted() == 1
    recovered = queue.get_job(job["id"])
    assert recovered["status"] == "queued"
    assert recovered["attempts"] == 0


def test_defer_pauses_job_without_consuming_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(queue, "DB_PATH", str(tmp_path / "queue.db"))
    queue.initialize()
    job = queue.enqueue("short", {})
    queue.claim_next()
    retry_at = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    queue.defer(job["id"], "daily image budget reached", retry_at)
    deferred = queue.get_job(job["id"])
    assert deferred["status"] == "queued"
    assert deferred["attempts"] == 0
    assert deferred["scheduled_at"] == retry_at
    assert deferred["error"] == "daily image budget reached"
    assert queue.claim_next() is None


def test_fail_returns_terminal_status(tmp_path, monkeypatch):
    monkeypatch.setattr(queue, "DB_PATH", str(tmp_path / "queue.db"))
    queue.initialize()
    job = queue.enqueue("short", {})
    queue.claim_next()
    assert queue.fail(job["id"], "first") == "queued"
    queue.claim_next()
    assert queue.fail(job["id"], "second") == "queued"
    queue.claim_next()
    assert queue.fail(job["id"], "third") == "failed"
