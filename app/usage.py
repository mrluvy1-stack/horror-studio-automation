"""Persistent UTC-day image-generation budget guard."""
from datetime import datetime, timezone
from app.queue import _connect


class DailyImageBudgetExceeded(RuntimeError):
    pass


def _day_key(now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Usage timestamps must be timezone-aware.")
    return current.astimezone(timezone.utc).date().isoformat()


def _initialize_usage_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS image_usage (
        utc_day TEXT PRIMARY KEY,
        images INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL
    )""")


def reserve_image_slot(daily_limit: int, now: datetime | None = None) -> dict:
    limit = int(daily_limit)
    if limit < 1:
        raise ValueError("Daily image limit must be at least 1.")
    day = _day_key(now)
    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    with _connect() as db:
        db.execute("BEGIN IMMEDIATE")
        _initialize_usage_table(db)
        db.execute(
            "INSERT OR IGNORE INTO image_usage(utc_day,images,updated_at) VALUES(?,0,?)",
            (day, timestamp),
        )
        row = db.execute("SELECT images FROM image_usage WHERE utc_day=?", (day,)).fetchone()
        if row["images"] >= limit:
            raise DailyImageBudgetExceeded(
                f"Daily Cloudflare image budget reached ({row['images']}/{limit} UTC). "
                "Generation is paused until the UTC daily reset."
            )
        used = row["images"] + 1
        db.execute("UPDATE image_usage SET images=?,updated_at=? WHERE utc_day=?",
                   (used, timestamp, day))
        return {"utc_day": day, "used": used, "limit": limit, "remaining": limit - used}


def image_usage_snapshot(daily_limit: int, now: datetime | None = None) -> dict:
    limit = int(daily_limit)
    day = _day_key(now)
    with _connect() as db:
        _initialize_usage_table(db)
        row = db.execute("SELECT images FROM image_usage WHERE utc_day=?", (day,)).fetchone()
        used = int(row["images"]) if row else 0
    return {"utc_day": day, "used": used, "limit": limit, "remaining": max(0, limit - used)}
