# Horror Studio Automation

Telegram-controlled production backend for Horror Studio.

## Honest status
This is an application scaffold with a first real image-provider adapter, not a deployed autonomous studio. Automatic publishing requires private credentials, the remaining story/voice integrations, YouTube OAuth, and persistent hosting. Never commit secrets.

## Design
FastAPI health/schedule API; Telegram control bot; SQLite ledger; APScheduler; FFmpeg image/narration assembly; YouTube Data API upload adapter. Production and publishing queues are designed as separate concerns.

## Image generation
The first image adapter uses Cloudflare Workers AI REST API with `@cf/black-forest-labs/flux-1-schnell`. Configure `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` privately in the deployment environment. The adapter writes generated JPEG/PNG bytes to the requested scene path and fails closed on API errors.

Cloudflare's current Workers AI Free allocation is 10,000 Neurons per day, resetting at 00:00 UTC. Image consumption is model/size/step dependent; do not treat this as a fixed number of images. Check the Cloudflare dashboard and current model pricing before setting a production image budget. The adapter defaults to 4 steps and can be adjusted with `CLOUDFLARE_IMAGE_STEPS` (1-8).

## Schedule policy
- Monday-Saturday: two Shorts/day.
- Sunday: three Shorts total.
- One weekly long-form video on a separately configured day.
- No Shorts on the long-form day.
- Default timezone: Africa/Lagos.
- A completed render should enter the publication queue while production moves to the next job.

## Run
Copy .env.example to .env, add secrets privately, then run docker compose up --build -d. Persistent /data storage is required. Configure YouTube OAuth and Telegram allowlist before enabling publishing.

Free hosts may sleep, limit storage, or disallow long FFmpeg jobs. Verify current terms and quotas. Check commercial-use licenses for every generation provider. The application intentionally does not publish until credentials and a validated render are present.
