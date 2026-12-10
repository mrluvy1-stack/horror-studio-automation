from app import auto_queue
from app import queue


def test_fill_production_queue_is_idempotent(monkeypatch, tmp_path):
    monkeypatch.setattr(queue, "DB_PATH", str(tmp_path / "queue.db"))
    queue.initialize()
    monkeypatch.setattr(auto_queue, "upcoming_slots", lambda days: [
        {"kind": "short", "publish_at": "2026-12-11T10:00:00+01:00"},
        {"kind": "longform", "publish_at": "2026-12-13T17:00:00+01:00"},
    ])
    first = auto_queue.fill_production_queue(2)
    second = auto_queue.fill_production_queue(2)
    assert len(first) == 2
    assert [x["id"] for x in first] == [x["id"] for x in second]
    assert len(queue.list_jobs()) == 2


def test_queue_horizon_is_bounded():
    import pytest
    with pytest.raises(ValueError, match="between 1 and 14"):
        auto_queue.fill_production_queue(30)
