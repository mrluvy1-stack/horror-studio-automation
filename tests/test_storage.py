import pytest

from app.storage import cleanup_after_verified_upload


def test_cleanup_requires_confirmed_youtube_video_id(tmp_path):
    workspace = tmp_path / "job-1"
    workspace.mkdir()
    image = workspace / "scene.png"
    image.write_bytes(b"image")
    with pytest.raises(ValueError, match="not been confirmed"):
        cleanup_after_verified_upload(workspace, {})
    assert image.exists()


def test_cleanup_removes_job_assets_after_upload(tmp_path):
    workspace = tmp_path / "job-2"
    workspace.mkdir()
    (workspace / "scene.png").write_bytes(b"image")
    (workspace / "voice.mp3").write_bytes(b"audio")
    (workspace / "render.mp4").write_bytes(b"video")
    removed = cleanup_after_verified_upload(workspace, {"id": "youtube-video-123"})
    assert removed == 3
    assert not workspace.exists()


def test_cleanup_can_keep_audit_file(tmp_path):
    workspace = tmp_path / "job-3"
    workspace.mkdir()
    (workspace / "metadata.json").write_text('{"title":"Test"}')
    (workspace / "scene.png").write_bytes(b"image")
    removed = cleanup_after_verified_upload(
        workspace, {"id": "youtube-video-456"}, keep=("metadata.json",)
    )
    assert removed == 1
    assert (workspace / "metadata.json").exists()
    assert not (workspace / "scene.png").exists()


def test_cleanup_rejects_keep_path_escape(tmp_path):
    workspace = tmp_path / "job-4"
    workspace.mkdir()
    with pytest.raises(ValueError, match="inside the workspace"):
        cleanup_after_verified_upload(
            workspace, {"id": "youtube-video-789"}, keep=("../important.txt",)
        )
