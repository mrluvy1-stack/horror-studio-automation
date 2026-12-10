"""Timezone-aware weekly publication slots; never schedules Shorts on long-form day."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from app.config import settings

def upcoming_slots(days: int=14) -> list[dict]:
    tz=ZoneInfo(settings.app_timezone)
    now=datetime.now(tz)
    slots=[]
    for offset in range(days):
        day=(now+timedelta(days=offset)).date()
        wd=day.weekday()
        if wd == settings.longform_weekday % 7:
            times=[("longform",settings.longform_publish_time)]
        elif wd == 6:
            times=[("short",t) for t in settings.sunday_shorts_publish_times.split(",")[:settings.shorts_per_sunday]]
        else:
            times=[("short",t) for t in settings.shorts_publish_times.split(",")[:settings.shorts_per_day_weekdays]]
        for kind,raw in times:
            hour,minute=map(int,raw.strip().split(":"))
            when=datetime(day.year,day.month,day.day,hour,minute,tzinfo=tz)
            if when>now: slots.append({"kind":kind,"publish_at":when.isoformat()})
    return slots
