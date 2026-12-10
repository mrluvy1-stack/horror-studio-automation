# Horror Studio Automation

Telegram-controlled production backend for Horror Studio.

## Honest status
The repository now contains a connected story → image → local narration → FFmpeg rendering pipeline and separate production/publication queues. It is still not deployed or end-to-end verified: credentials, a persistent host, YouTube OAuth, scheduled uploader execution, and live provider tests remain outstanding. Never commit secrets.

## Design
FastAPI health/schedule API; Telegram control bot; SQLite ledger; APScheduler; FFmpeg image/narration assembly; YouTube Data API upload adapter. Production and publishing queues are designed as separate concerns.

## Image generation
The image adapter uses Cloudflare Workers AI REST API with `@cf/black-forest-labs/flux-1-schnell`. Configure `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` privately in the deployment environment. The adapter saves generated image bytes and fails closed on API errors. Check the Cloudflare dashboard and current model pricing/limits before setting an image budget; usage depends on model and settings. The adapter defaults to 4 steps.

## Story and narration
The Gemini adapter creates a JSON storyboard and validates the requested scene count before production. Configure `GEMINI_API_KEY` and, if needed, `GEMINI_MODEL`. The default model ID is configurable.

Narration uses local Piper TTS, not a paid per-character speech API. The worker downloads the configured voice once into `PIPER_DATA_DIR` (default `/data/voices`). The default `en_US-john-medium` voice is listed by Piper's [commercial-use guide](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md) as public-domain; retain the actual downloaded voice's `MODEL_CARD` and verify its training chain. Piper engine licensing is GPL-3.0-or-later. This is a practical free starting voice, not a claim of studio-quality acting. Voice files download automatically the first time the worker needs narration.

The production pipeline retains scripts and generated assets on failure. It renders vertical Shorts and horizontal long-form videos with captions and pan/zoom movement. These are cinematic illustrated videos, not AI-generated live-action footage.

## Schedule policy
- Monday-Saturday: two Shorts/day.
- Sunday: three Shorts total.
- One weekly long-form video on a separately configured day.
- No Shorts on the long-form day.
- Default timezone: Africa/Lagos.
- The worker fills a two-day production horizon from the configured publication schedule, prevents duplicate slots, and stages each verified render in the separate publication queue while continuing with the next job.

## Run
Copy .env.example to .env, add secrets privately, then run docker compose up --build -d. Persistent /data storage is required. Configure YouTube OAuth and Telegram allowlist before enabling publishing.

Free hosts may sleep, limit storage, or disallow long FFmpeg jobs. Verify current terms and quotas. Check commercial-use licenses for every generation provider. The application intentionally does not publish until credentials and a validated render are present.
