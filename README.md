# Horror Studio Automation

Telegram-controlled production backend for Horror Studio.

## Honest status
This is an application scaffold, not a deployed autonomous studio. Automatic publishing requires private credentials, provider integrations, YouTube OAuth, and persistent hosting. Never commit secrets.

## Design
FastAPI health/schedule API; Telegram control bot; SQLite ledger; APScheduler; FFmpeg image/narration assembly; YouTube Data API upload adapter. Production and publishing queues are designed as separate concerns.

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
