"""Worker executes the real storyboard pipeline and never publishes placeholders."""
import asyncio
import logging
from pathlib import Path

from app.config import settings
from app.queue import initialize, claim_next, complete, fail, recover_interrupted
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
    recovered = recover_interrupted()
    if recovered:
        log.warning("Recovered %s interrupted job(s) to the queue", recovered)
    while True:
        job = claim_next()
        if not job:
            await asyncio.sleep(5)
            continue
        try:
            path = await process_job(job)
            complete(job["id"], path)
            log.info("Production job %s is ready at %s", job["id"], path)
        except Exception as exc:
            log.exception("Job %s failed", job["id"])
            fail(job["id"], str(exc))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker())
