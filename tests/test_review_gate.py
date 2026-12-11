from pathlib import Path
import pytest
from app import run_job


def test_compress_for_telegram_creates_review_copy(monkeypatch, tmp_path):
    video = tmp_path / "large.mp4"
    video.write_bytes(b"original")
    def fake_run(args, **kwargs):
        if args[0] == "ffprobe":
            return type("Result", (), {"stdout": "600"})()
        Path(args[-1]).write_bytes(b"compressed-review-copy")
        return type("Result", (), {"stdout": ""})()
    monkeypatch.setattr(run_job.subprocess, "run", fake_run)
    result = run_job.compress_for_telegram(video)
    assert result.name == "telegram-review.mp4"
    assert result.read_bytes() == b"compressed-review-copy"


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
