from app.config import Settings

def _times(value: str) -> list[str]:
    return [x.strip() for x in value.split(",") if x.strip()]

def build_weekly_plan(cfg: Settings) -> dict:
    long_day = cfg.longform_weekday % 7
    days = []
    for weekday in range(7):
        if weekday == long_day:
            items = [{"kind": "longform", "time": cfg.longform_publish_time}]
        elif weekday == 6:
            items = [{"kind": "short", "time": t} for t in _times(cfg.sunday_shorts_publish_times)[:cfg.shorts_per_sunday]]
        else:
            items = [{"kind": "short", "time": t} for t in _times(cfg.shorts_publish_times)[:cfg.shorts_per_day_weekdays]]
        days.append({"weekday": weekday, "items": items})
    return {"timezone": cfg.app_timezone, "days": days, "policy": "No Shorts on long-form day."}
