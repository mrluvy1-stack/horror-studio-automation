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
