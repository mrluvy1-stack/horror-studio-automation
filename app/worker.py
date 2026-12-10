"""Worker loop. Generation is deliberately fail-closed until providers are configured."""
import asyncio, logging
from app.queue import initialize, claim_next, complete, fail

log=logging.getLogger("horror.worker")

async def process_job(job: dict):
    # Placeholder guard: do not mark a job ready without real assets and QA.
    raise RuntimeError("Production pipeline providers and QA gate are not configured; refusing to create or publish a placeholder.")

async def run_worker():
    initialize()
    while True:
        job=claim_next()
        if not job:
            await asyncio.sleep(5)
            continue
        try:
            path=await process_job(job)
            complete(job["id"],path)
        except Exception as exc:
            log.exception("Job %s failed",job["id"])
            fail(job["id"],str(exc))

if __name__=="__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker())
