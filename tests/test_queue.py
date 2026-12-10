import app.queue as queue

def test_queue_claim_complete(tmp_path, monkeypatch):
    monkeypatch.setattr(queue,"DB_PATH",str(tmp_path/"queue.db"))
    queue.initialize()
    created=queue.enqueue("short",{"topic":"haunted hotel"})
    claimed=queue.claim_next()
    assert claimed["id"] == created["id"]
    assert claimed["status"] == "processing"
    queue.complete(created["id"],"/tmp/test.mp4")
    assert queue.get_job(created["id"])["status"] == "ready"

def test_failed_job_retries_then_stops(tmp_path, monkeypatch):
    monkeypatch.setattr(queue,"DB_PATH",str(tmp_path/"queue.db"))
    queue.initialize()
    job=queue.enqueue("short",{},None)
    for _ in range(3):
        queue.claim_next()
        queue.fail(job["id"],"test failure")
    assert queue.get_job(job["id"])["status"] == "failed"


def test_recover_interrupted_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(queue, "DB_PATH", str(tmp_path / "queue.db"))
    queue.initialize()
    job = queue.enqueue("longform", {"topic": "the silent village"})
    claimed = queue.claim_next()
    assert claimed["status"] == "processing"
    assert queue.recover_interrupted() == 1
    recovered = queue.get_job(job["id"])
    assert recovered["status"] == "queued"

def test_defer_pauses_job_without_consuming_retry(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(queue, "DB_PATH", str(tmp_path / "queue.db"))
    queue.initialize()
    job = queue.enqueue("short", {})
    claimed = queue.claim_next()
    retry_at = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    queue.defer(job["id"], "daily image budget reached", retry_at)
    deferred = queue.get_job(job["id"])
    assert deferred["status"] == "queued"
    assert deferred["attempts"] == 0
    assert deferred["scheduled_at"] == retry_at
    assert deferred["error"] == "daily image budget reached"
    assert queue.claim_next() is None
