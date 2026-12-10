from datetime import datetime, timezone, timedelta
import pytest
from app import usage


def test_reserves_slots_until_daily_limit(tmp_path, monkeypatch):
    monkeypatch.setattr("app.queue.DB_PATH", str(tmp_path / "usage.db"))
    now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
    assert usage.reserve_image_slot(2, now)["remaining"] == 1
    assert usage.reserve_image_slot(2, now)["remaining"] == 0
    with pytest.raises(usage.DailyImageBudgetExceeded, match="2/2"):
        usage.reserve_image_slot(2, now)


def test_usage_resets_at_utc_day_boundary(tmp_path, monkeypatch):
    monkeypatch.setattr("app.queue.DB_PATH", str(tmp_path / "usage.db"))
    day_one = datetime(2026, 12, 10, 23, 59, tzinfo=timezone.utc)
    day_two = day_one + timedelta(minutes=2)
    usage.reserve_image_slot(1, day_one)
    assert usage.image_usage_snapshot(1, day_one)["used"] == 1
    assert usage.image_usage_snapshot(1, day_two)["used"] == 0
    assert usage.reserve_image_slot(1, day_two)["used"] == 1


def test_naive_timestamp_is_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        usage.reserve_image_slot(10, datetime(2026, 12, 10, 12))


def test_remote_worker_reserves_daily_image_slot(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "worker_base_url", "https://studio.example")
    monkeypatch.setattr(settings, "worker_action_secret", "private")
    captured = {}
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return b'{"utc_day":"2026-12-10","used":5,"limit":80,"remaining":75}'
    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["auth"] = request.get_header("Authorization")
        captured["payload"] = request.data.decode()
        return Response()
    monkeypatch.setattr(usage, "urlopen", fake_urlopen)
    result = usage.reserve_image_slot(80)
    assert result["used"] == 5
    assert captured["url"] == "https://studio.example/internal/usage/reserve"
    assert captured["auth"] == "Bearer private"
    assert '"limit": 80' in captured["payload"]


def test_remote_worker_quota_429_defers_until_reset(monkeypatch):
    import io
    from urllib.error import HTTPError
    from app.config import settings
    monkeypatch.setattr(settings, "worker_base_url", "https://studio.example")
    monkeypatch.setattr(settings, "worker_action_secret", "private")
    error = HTTPError("https://studio.example", 429, "quota", {}, io.BytesIO(b"limit reached"))
    monkeypatch.setattr(usage, "urlopen", lambda *a, **k: (_ for _ in ()).throw(error))
    with pytest.raises(usage.DailyImageBudgetExceeded, match="daily image budget"):
        usage.reserve_image_slot(80)


def test_remote_usage_snapshot_normalizes_worker_response(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "worker_base_url", "https://studio.example")
    monkeypatch.setattr(settings, "worker_action_secret", "private")
    monkeypatch.setattr(usage, "_remote_request", lambda *a, **k: {
        "utc_day": "2026-12-10", "images": 12, "limit": 80
    })
    result = usage.image_usage_snapshot(80)
    assert result == {"utc_day": "2026-12-10", "used": 12, "limit": 80, "remaining": 68}
