"""Worker loop. Jobs are recovered safely after an interrupted process."""
import asyncio
import logging

from app.queue import initialize, claim_next, complete, fail, recover_interrupted

log = logging.getLogger("horror.worker")


async def process_job(job: dict):
    # Keep this fail-closed until story, image and voice providers are configured.
    raise RuntimeError(
        "Generation providers and end-to-end QA are not configured; refusing to create or publish a placeholder."
    )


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
        except Exception as exc:
            log.exception("Job %s failed", job["id"])
            fail(job["id"], str(exc))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker())
