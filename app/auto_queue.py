"""Fill the production queue from upcoming publication slots, without duplicates."""
from app.schedule import upcoming_slots
from app.queue import enqueue_scheduled


def fill_production_queue(days: int = 2) -> list[dict]:
    if not 1 <= int(days) <= 14:
        raise ValueError("Automatic queue horizon must be between 1 and 14 days.")
    added = []
    for slot in upcoming_slots(int(days)):
        kind = slot["kind"]
        publish_at = slot["publish_at"]
        key = f"{kind}:{publish_at}"
        added.append(enqueue_scheduled(
            kind=kind,
            payload={
                "prompt": "",
                "publish_at": publish_at,
                "schedule_key": key,
            },
            schedule_key=key,
        ))
    return added
