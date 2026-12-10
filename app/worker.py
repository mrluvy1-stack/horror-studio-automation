"""Worker executes production jobs and stages successful renders for publication."""
import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.config import settings
from app.queue import initialize, claim_next, complete, fail, defer, recover_interrupted
from app.usage import DailyImageBudgetExceeded
from app.notifications import send_telegram_message
from app.publish_queue import initialize_publish_queue, enqueue_publication
from app.auto_queue import fill_production_queue
from app.story import GeminiStoryProvider
from app.cloudflare_images import CloudflareFluxImageProvider
from app.piper_voice import PiperVoiceProvider
from app.production import ProductionPipeline

log = logging.getLogger("horror.worker")


async def process_job(job: dict):
    workspace = Path("/data/jobs") / str(job["id"])
    pipeline = ProductionPipeline(
        story_provider=GeminiStoryProvider(),
        image_provider=CloudflareFluxImageProvider(),
        voice_provider=PiperVoiceProvider(),
    )
    return await asyncio.to_thread(pipeline.produce, job, workspace)


async def run_worker():
    initialize()
    initialize_publish_queue()
    recovered = recover_interrupted()
    if recovered:
        log.warning("Recovered %s interrupted job(s) to the queue", recovered)
    fill_production_queue(days=settings.auto_queue_days)
    last_schedule_refresh = time.monotonic()
    while True:
        if time.monotonic() - last_schedule_refresh >= 300:
            try:
                fill_production_queue(days=settings.auto_queue_days)
            except Exception:
                log.exception("Could not refresh scheduled production slots")
            last_schedule_refresh = time.monotonic()
        job = claim_next()
        if not job:
            await asyncio.sleep(5)
            continue
        try:
            path = await process_job(job)
            publish_at = (job.get("payload") or {}).get("publish_at")
            if publish_at:
                enqueue_publication(
                    production_job_id=job["id"], kind=job["kind"],
                    payload=job.get("payload") or {}, video_path=path,
                    publish_at=publish_at,
                )
            complete(job["id"], path)
            log.info("Production job %s is ready at %s", job["id"], path)
        except DailyImageBudgetExceeded as exc:
            retry_at = (
                datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
                + timedelta(days=1)
            ).isoformat()
            log.warning("Deferring job %s until the UTC image quota resets: %s", job["id"], exc)
            defer(job["id"], str(exc), retry_at)
            send_telegram_message(
                f"Horror Studio paused production for {job['id'][:8]} because the daily image budget is used. "
                f"It will resume after {retry_at} UTC."
            )
        except Exception as exc:
            log.exception("Job %s failed", job["id"])
            status = fail(job["id"], str(exc))
            if status == "failed":
                send_telegram_message(
                    f"Horror Studio production failed after its retries. Job: {job['id']}\n{str(exc)[:1200]}"
                )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker())
