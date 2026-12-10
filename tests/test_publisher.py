import json
from pathlib import Path
from app import publisher


def test_process_next_publication_uploads_and_marks_scheduled(monkeypatch, tmp_path):
    video = tmp_path / "final.mp4"
    video.write_bytes(b"video")
    (tmp_path / "story.json").write_text(json.dumps({
        "title": "The Door Beneath",
        "description": "A horror story.",
        "tags": ["horror"],
    }))
    (tmp_path / "thumbnail.jpg").write_bytes(b"thumbnail")
    item = {
        "id": "pub-1", "video_path": str(video),
        "publish_at": "2099-12-11T10:00:00+00:00",
    }
    captured = {}
    monkeypatch.setattr(publisher, "build_authorized_client", lambda path: "youtube-client")
    monkeypatch.setattr(publisher, "claim_next_publication", lambda: item)
    def upload_and_record(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        kwargs["on_uploaded"]("yt-video-1")
        return {"id": "yt-video-1"}
    monkeypatch.setattr(publisher, "upload_video", upload_and_record)
    marked = []
    monkeypatch.setattr(publisher, "mark_publication_uploaded",
                        lambda pub_id, video_id: marked.append((pub_id, video_id)))
    completed = []
    monkeypatch.setattr(publisher, "complete_publication",
                        lambda pub_id, video_id, warning=None: completed.append((pub_id, video_id, warning)))
    monkeypatch.setattr(publisher, "fail_publication", lambda *args: None)
    assert publisher.process_next_publication() is True
    assert captured["args"][0] == "youtube-client"
    assert captured["args"][2:5] == ("The Door Beneath", "A horror story.", ["horror"])
    assert captured["kwargs"]["cleanup"] is True
    assert captured["kwargs"]["thumbnail_path"] == str(tmp_path / "thumbnail.jpg")
    assert marked == [("pub-1", "yt-video-1")]
    assert completed == [("pub-1", "yt-video-1", None)]


def test_process_next_publication_refuses_near_or_past_publish_time(monkeypatch, tmp_path):
    video = tmp_path / "final.mp4"
    video.write_bytes(b"video")
    (tmp_path / "story.json").write_text(json.dumps({
        "title": "The Door Beneath", "description": "A story.", "tags": []
    }))
    item = {"id": "pub-2", "video_path": str(video),
            "publish_at": "2020-01-01T00:00:00+00:00"}
    monkeypatch.setattr(publisher, "send_telegram_message", lambda message: True)
    monkeypatch.setattr(publisher, "build_authorized_client", lambda path: "client")
    monkeypatch.setattr(publisher, "claim_next_publication", lambda: item)
    failed = []
    monkeypatch.setattr(publisher, "fail_publication",
                        lambda pub_id, error: failed.append((pub_id, error)))
    import pytest
    with pytest.raises(RuntimeError, match="refusing an immediate public upload"):
        publisher.process_next_publication()
    assert failed and failed[0][0] == "pub-2"


def test_already_uploaded_publication_is_finalized_without_reupload(monkeypatch, tmp_path):
    (tmp_path / "story.json").write_text("{}")
    item = {
        "id": "pub-existing", "video_path": str(tmp_path / "final.mp4"),
        "publish_at": "2020-01-01T00:00:00+00:00",
        "already_uploaded": True, "youtube_video_id": "yt-existing",
    }
    monkeypatch.setattr(publisher, "build_authorized_client", lambda path: "client")
    monkeypatch.setattr(publisher, "claim_next_publication", lambda: item)
    monkeypatch.setattr(publisher, "upload_video",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not upload twice")))
    cleaned = []
    monkeypatch.setattr(publisher, "cleanup_after_verified_upload",
                        lambda workspace, result, keep=(): cleaned.append(result["id"]))
    completed = []
    monkeypatch.setattr(publisher, "complete_publication",
                        lambda pub_id, video_id, warning=None: completed.append((pub_id, video_id)))
    monkeypatch.setattr(publisher, "fail_publication", lambda *args: None)
    assert publisher.process_next_publication() is True
    assert cleaned == ["yt-existing"]
    assert completed == [("pub-existing", "yt-existing")]
