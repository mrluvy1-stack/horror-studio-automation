import pytest
from app import publish_queue as pq


def test_publication_queue_separate_from_production(tmp_path, monkeypatch):
    monkeypatch.setattr("app.queue.DB_PATH", str(tmp_path / "studio.db"))
    pq.initialize_publish_queue()
    item = pq.enqueue_publication("job-1", "short", {"title":"Night Visitor"},
                                  "/tmp/night.mp4", "2026-12-11T20:00:00Z")
    assert item["status"] == "queued"
    assert pq.list_publications()[0]["production_job_id"] == "job-1"


def test_publication_requires_timezone(tmp_path, monkeypatch):
    monkeypatch.setattr("app.queue.DB_PATH", str(tmp_path / "studio.db"))
    pq.initialize_publish_queue()
    with pytest.raises(ValueError, match="timezone"):
        pq.enqueue_publication("job-2", "short", {}, "/tmp/a.mp4", "2026-12-11T10:00:00")


def test_duplicate_production_job_returns_existing_publication(tmp_path, monkeypatch):
    monkeypatch.setattr("app.queue.DB_PATH", str(tmp_path / "studio.db"))
    pq.initialize_publish_queue()
    args = ("job-3", "short", {}, "/tmp/a.mp4", "2026-12-11T10:00:00Z")
    first = pq.enqueue_publication(*args)
    second = pq.enqueue_publication(*args)
    assert first["id"] == second["id"]
    assert len(pq.list_publications()) == 1


def test_claim_due_publication_skips_future_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr("app.queue.DB_PATH", str(tmp_path / "studio.db"))
    pq.initialize_publish_queue()
    pq.enqueue_publication("future", "short", {}, "/tmp/a.mp4", "2099-12-11T10:00:00Z")
    assert pq.claim_due_publication() is None


def test_publication_success_records_youtube_id(tmp_path, monkeypatch):
    monkeypatch.setattr("app.queue.DB_PATH", str(tmp_path / "studio.db"))
    pq.initialize_publish_queue()
    item = pq.enqueue_publication("job-4", "longform", {}, "/tmp/a.mp4",
                                  "2020-01-01T10:00:00Z")
    claimed = pq.claim_due_publication()
    assert claimed["id"] == item["id"]
    pq.complete_publication(item["id"], "yt123")
    assert pq.list_publications()[0]["youtube_video_id"] == "yt123"
    assert pq.list_publications()[0]["status"] == "scheduled"

def test_claim_next_publication_can_upload_ahead_of_publish_time(tmp_path, monkeypatch):
    monkeypatch.setattr("app.queue.DB_PATH", str(tmp_path / "studio.db"))
    pq.initialize_publish_queue()
    item = pq.enqueue_publication("ahead", "short", {}, "/tmp/a.mp4",
                                  "2099-12-11T10:00:00Z")
    claimed = pq.claim_next_publication()
    assert claimed["id"] == item["id"]
    assert claimed["status"] == "publishing"


def test_interrupted_uploaded_publication_recovers_without_duplicate(tmp_path, monkeypatch):
    monkeypatch.setattr("app.queue.DB_PATH", str(tmp_path / "studio.db"))
    pq.initialize_publish_queue()
    item = pq.enqueue_publication("recover-uploaded", "short", {}, "/tmp/a.mp4",
                                  "2099-12-11T10:00:00Z")
    claimed = pq.claim_next_publication()
    assert claimed["already_uploaded"] is False
    pq.mark_publication_uploaded(item["id"], "yt-987")
    # Simulate a crash after the video ID was saved but before final status update.
    assert pq.recover_interrupted_publications() == 0
    recovered = pq.claim_next_publication()
    assert recovered["already_uploaded"] is True
    assert recovered["youtube_video_id"] == "yt-987"


def test_publishing_state_recovers_after_crash(tmp_path, monkeypatch):
    monkeypatch.setattr("app.queue.DB_PATH", str(tmp_path / "studio.db"))
    pq.initialize_publish_queue()
    item = pq.enqueue_publication("recover-queued", "short", {}, "/tmp/a.mp4",
                                  "2099-12-11T10:00:00Z")
    pq.claim_next_publication()
    assert pq.recover_interrupted_publications() == 1
    recovered = pq.claim_next_publication()
    assert recovered["id"] == item["id"]
    assert recovered["already_uploaded"] is False


def test_fail_publication_returns_terminal_status(tmp_path, monkeypatch):
    monkeypatch.setattr("app.queue.DB_PATH", str(tmp_path / "studio.db"))
    pq.initialize_publish_queue()
    item = pq.enqueue_publication("fail-1", "short", {}, "/tmp/a.mp4",
                                  "2099-12-11T10:00:00Z")
    for expected in ("queued", "queued", "failed"):
        pq.claim_next_publication()
        assert pq.fail_publication(item["id"], "upload error") == expected
