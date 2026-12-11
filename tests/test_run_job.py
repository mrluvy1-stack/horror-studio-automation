import json
from pathlib import Path
from app import run_job


def test_execute_job_runs_pipeline_uploads_and_reports(monkeypatch, tmp_path):
    token = tmp_path / "token.json"
    token.write_text("{}")
    monkeypatch.setattr(run_job, "_worker_request", lambda path, *args, **kwargs: {"auto_publish": True} if path == "/internal/settings" else {})
    monkeypatch.setattr(run_job, "fetch_youtube_credentials", lambda: token)
    monkeypatch.setattr(run_job, "build_authorized_client", lambda path: "youtube-client")
    monkeypatch.setattr(run_job, "GeminiStoryProvider", lambda: "story-provider")
    monkeypatch.setattr(run_job, "CloudflareFluxImageProvider", lambda: "image-provider")
    monkeypatch.setattr(run_job, "PiperVoiceProvider", lambda **kwargs: "voice-provider")
    class FakePipeline:
        def __init__(self, *args, **kwargs):
            self.progress_callback = kwargs.get("progress_callback")
        def produce(self, job, workspace):
            if self.progress_callback:
                self.progress_callback(15, "Scene generation started")
            workspace = Path(workspace)
            (workspace / "story.json").write_text(json.dumps({
                "title": "The Door Beneath",
                "description": "An original horror story.",
                "tags": ["horror"],
            }))
            (workspace / "final.mp4").write_bytes(b"video")
            (workspace / "thumbnail.jpg").write_bytes(b"thumbnail")
            return str(workspace / "final.mp4")
    monkeypatch.setattr(run_job, "ProductionPipeline", FakePipeline)
    uploaded = []
    def fake_upload(client, video_path, title, description, tags, **kwargs):
        uploaded.append((client, video_path, title, kwargs))
        if kwargs.get("on_uploaded"):
            kwargs["on_uploaded"]("yt-123")
        return {"id": "yt-123"}
    monkeypatch.setattr(run_job, "upload_video", fake_upload)
    monkeypatch.setattr(run_job, "apply_verified_longform_thumbnail", lambda *args: None)
    marked = []
    monkeypatch.setattr(run_job, "mark_job_uploaded",
                        lambda job_id, video_id, publish_at, story: marked.append((job_id, video_id, story["title"])))
    reports = []
    monkeypatch.setattr(run_job, "report_job",
                        lambda job_id, status, **kwargs: reports.append((job_id, status, kwargs)))
    monkeypatch.setenv("JOB_WORKSPACE_ROOT", str(tmp_path / "jobs"))

    result = run_job.execute_job(
        "job-123", "longform", "2099-12-11T17:00:00Z", "A haunted house story"
    )
    assert result["youtube_video_id"] == "yt-123"
    assert uploaded[0][0] == "youtube-client"
    assert uploaded[0][2] == "The Door Beneath"
    assert uploaded[0][3]["publish_at"] is None
    assert uploaded[0][3]["thumbnail_path"] is None
    assert uploaded[0][3]["cleanup"] is False
    assert marked == []  # completion is reported only after thumbnail verification
    assert reports[0][1] == "scheduled"
    assert reports[0][2]["story"]["title"] == "The Door Beneath"


def test_execute_job_reports_failure_before_upload(monkeypatch, tmp_path):
    token = tmp_path / "token.json"
    token.write_text("{}")
    monkeypatch.setattr(run_job, "_worker_request", lambda path, *args, **kwargs: {"auto_publish": True} if path == "/internal/settings" else {})
    monkeypatch.setattr(run_job, "fetch_youtube_credentials", lambda: token)
    monkeypatch.setattr(run_job, "build_authorized_client",
                        lambda path: (_ for _ in ()).throw(RuntimeError("OAuth failed")))
    monkeypatch.setattr(run_job, "GeminiStoryProvider", lambda: "story-provider")
    monkeypatch.setattr(run_job, "CloudflareFluxImageProvider", lambda: "image-provider")
    monkeypatch.setattr(run_job, "PiperVoiceProvider", lambda **kwargs: "voice-provider")
    class FakePipeline:
        def __init__(self, *args, **kwargs):
            pass
        def produce(self, job, workspace):
            workspace = Path(workspace)
            (workspace / "story.json").write_text(json.dumps({
                "title": "Test horror story", "description": "A test.",
                "tags": ["horror"], "scenes": []
            }))
            (workspace / "final.mp4").write_bytes(b"video")
            return str(workspace / "final.mp4")
    monkeypatch.setattr(run_job, "ProductionPipeline", FakePipeline)
    reports = []
    monkeypatch.setattr(run_job, "report_job",
                        lambda job_id, status, **kwargs: reports.append((status, kwargs)))
    monkeypatch.setenv("JOB_WORKSPACE_ROOT", str(tmp_path / "jobs"))
    import pytest
    with pytest.raises(RuntimeError, match="OAuth failed"):
        run_job.execute_job("job-456", "short", "2099-12-11T17:00:00Z")
    assert reports[0][0] == "failed"
