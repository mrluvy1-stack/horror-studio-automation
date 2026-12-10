from app import youtube as yt


class FakeRequest:
    def __init__(self, result=None):
        self.result = result or {}
        self.executed = False

    def execute(self):
        self.executed = True
        return self.result


class FakeVideos:
    def __init__(self, response):
        self.response = response
        self.request = None

    def insert(self, **kwargs):
        self.request = (kwargs, FakeRequest(self.response))
        return self.request[1]


class FakeThumbnails:
    def __init__(self, error=False):
        self.request = None
        self.error = error

    def set(self, **kwargs):
        self.request = (kwargs, FakeRequest({"ok": True}))
        if self.error:
            class FailedRequest:
                def execute(self):
                    raise RuntimeError("thumbnail service unavailable")
            return FailedRequest()
        return self.request[1]


class FakeYouTube:
    def __init__(self, response, thumbnail_error=False):
        self._videos = FakeVideos(response)
        self._thumbs = FakeThumbnails(thumbnail_error)

    def videos(self):
        return self._videos

    def thumbnails(self):
        return self._thumbs


def test_scheduled_upload_sets_private_and_publish_at(monkeypatch, tmp_path):
    monkeypatch.setattr(yt, "MediaFileUpload", lambda *a, **k: "media")
    client = FakeYouTube({"id": "abc123"})
    result = yt.upload_video(
        client, "render.mp4", "Title", "Description", ["horror"],
        publish_at="2026-12-11T17:00:00Z",
    )
    assert result["id"] == "abc123"
    body = client._videos.request[0]["body"]
    assert body["status"]["privacyStatus"] == "private"
    assert body["status"]["publishAt"] == "2026-12-11T17:00:00Z"


def test_cleanup_only_after_upload_and_thumbnail_success(monkeypatch):
    monkeypatch.setattr(yt, "MediaFileUpload", lambda *a, **k: "media")
    cleaned = []
    monkeypatch.setattr(yt, "cleanup_after_verified_upload",
                        lambda workspace, result, keep=(): cleaned.append((workspace, result["id"], tuple(keep))))
    client = FakeYouTube({"id": "abc123"})
    yt.upload_video(
        client, "render.mp4", "Title", "Description", [],
        thumbnail_path="thumb.jpg", workspace="/tmp/job", cleanup=True,
    )
    assert cleaned == [("/tmp/job", "abc123", ("story.json",))]
    assert client._thumbs.request[0]["videoId"] == "abc123"


def test_missing_video_id_never_cleans(monkeypatch):
    monkeypatch.setattr(yt, "MediaFileUpload", lambda *a, **k: "media")
    cleaned = []
    monkeypatch.setattr(yt, "cleanup_after_verified_upload",
                        lambda *a: cleaned.append(True))
    client = FakeYouTube({})
    import pytest
    with pytest.raises(RuntimeError, match="keeping production files"):
        yt.upload_video(
            client, "render.mp4", "Title", "Description", [],
            workspace="/tmp/job", cleanup=True,
        )
    assert cleaned == []


def test_scheduled_upload_rejects_public_privacy(monkeypatch):
    import pytest
    with pytest.raises(ValueError, match="initially be private"):
        yt.upload_video(
            FakeYouTube({"id": "abc"}), "render.mp4", "Title", "Description", [],
            privacy="public", publish_at="2026-12-11T17:00:00Z",
        )



def test_thumbnail_failure_does_not_fail_or_repeat_video_upload(monkeypatch):
    monkeypatch.setattr(yt, "MediaFileUpload", lambda *a, **k: "media")
    cleaned = []
    monkeypatch.setattr(yt, "cleanup_after_verified_upload",
                        lambda workspace, result, keep=(): cleaned.append(result["id"]))
    client = FakeYouTube({"id": "abc123"}, thumbnail_error=True)
    recorded = []
    result = yt.upload_video(
        client, "render.mp4", "Title", "Description", [],
        thumbnail_path="thumb.jpg", workspace="/tmp/job", cleanup=True,
        on_uploaded=lambda video_id: recorded.append(video_id),
    )
    assert result["id"] == "abc123"
    assert "thumbnail service unavailable" in result["_thumbnail_error"]
    assert recorded == ["abc123"]
    assert cleaned == ["abc123"]


def test_cleanup_failure_is_warning_after_successful_upload(monkeypatch):
    monkeypatch.setattr(yt, "MediaFileUpload", lambda *a, **k: "media")
    monkeypatch.setattr(yt, "cleanup_after_verified_upload",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("disk busy")))
    result = yt.upload_video(
        FakeYouTube({"id": "abc123"}), "render.mp4", "Title", "Description", [],
        workspace="/tmp/job", cleanup=True,
    )
    assert result["id"] == "abc123"
    assert "disk busy" in result["_cleanup_error"]
