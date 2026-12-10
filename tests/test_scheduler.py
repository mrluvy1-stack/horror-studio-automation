from app.scheduler import build_weekly_plan
from app.config import Settings

def test_longform_day_has_no_shorts():
    cfg=Settings(longform_weekday=2, shorts_per_day_weekdays=2, shorts_per_sunday=3,
                 shorts_publish_times="10:00,18:00", sunday_shorts_publish_times="09:00,14:00,19:00")
    plan=build_weekly_plan(cfg)
    assert [x["kind"] for x in plan["days"][2]["items"]] == ["longform"]
    assert len(plan["days"][6]["items"]) == 3
    assert len(plan["days"][0]["items"]) == 2
