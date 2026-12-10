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
