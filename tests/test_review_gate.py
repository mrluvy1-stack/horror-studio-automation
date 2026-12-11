from pathlib import Path
import pytest
from app import run_job


def test_review_video_refuses_files_over_telegram_limit(monkeypatch, tmp_path):
    video = tmp_path / "large.mp4"
    with video.open("wb") as handle:
        handle.truncate(50 * 1024 * 1024)
    with pytest.raises(RuntimeError, match="50 MB"):
        run_job.send_review_video("job-123", video, {"title": "Test", "tags": []})


def test_wait_for_review_returns_approval(monkeypatch):
    monkeypatch.setattr(run_job, "_worker_request", lambda path: {"status": "approved"})
    assert run_job.wait_for_review("job-123", timeout_seconds=1) == "approved"


def test_wait_for_review_returns_rejection(monkeypatch):
    monkeypatch.setattr(run_job, "_worker_request", lambda path: {"status": "rejected"})
    assert run_job.wait_for_review("job-123", timeout_seconds=1) == "rejected"


def test_wait_for_review_rejects_unexpected_state(monkeypatch):
    monkeypatch.setattr(run_job, "_worker_request", lambda path: {"status": "processing"})
    with pytest.raises(RuntimeError, match="Unexpected review state"):
        run_job.wait_for_review("job-123", timeout_seconds=1)
