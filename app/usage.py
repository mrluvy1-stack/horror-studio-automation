"""Persistent UTC-day image budget guard, with Cloudflare D1 support for CI runners."""
from datetime import datetime, timezone
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.queue import _connect
from app.config import settings


class DailyImageBudgetExceeded(RuntimeError):
    pass


def _day_key(now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Usage timestamps must be timezone-aware.")
    return current.astimezone(timezone.utc).date().isoformat()


def _remote_request(method: str, path: str, payload: dict | None = None):
    base = settings.worker_base_url.rstrip("/")
    secret = settings.worker_action_secret
    if not base or not secret:
        raise RuntimeError("Cloudflare Worker URL and action secret must both be configured.")
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        base + path, data=data,
        headers={
            "Authorization": f"Bearer {secret}",
            "Content-Type": "application/json",
            "User-Agent": "HorrorStudioAutomation/1.0 (+https://github.com/mrluvy1-stack/horror-studio-automation)",
        },
        method=method,
    )
    try:
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        if exc.code == 429:
            raise DailyImageBudgetExceeded(
                "Cloudflare account daily image budget is exhausted; pause until UTC reset."
            ) from exc
        raise RuntimeError(f"Cloudflare usage service returned HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError("Could not reach Cloudflare usage service.") from exc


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
    if settings.worker_base_url:
        return _remote_request("POST", "/internal/usage/reserve", {"limit": limit})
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
    if settings.worker_base_url:
        remote = _remote_request("GET", "/internal/usage")
        used = int(remote.get("images", remote.get("used", 0)))
        remote_limit = int(remote.get("limit", limit))
        return {
            "utc_day": remote.get("utc_day", _day_key(now)),
            "used": used,
            "limit": remote_limit,
            "remaining": max(0, remote_limit - used),
        }
    day = _day_key(now)
    with _connect() as db:
        _initialize_usage_table(db)
        row = db.execute("SELECT images FROM image_usage WHERE utc_day=?", (day,)).fetchone()
        used = int(row["images"]) if row else 0
    return {"utc_day": day, "used": used, "limit": limit, "remaining": max(0, limit - used)}
