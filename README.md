# Horror Studio Automation

Telegram-controlled production backend for Horror Studio.

## Honest status
The repository now contains a connected story → image → local narration → FFmpeg rendering pipeline and separate production/publication queues. It is still not deployed or end-to-end verified: credentials, a persistent host, YouTube OAuth, scheduled uploader execution, and live provider tests remain outstanding. Never commit secrets.

## Design
FastAPI health/schedule API; Telegram control bot; SQLite ledger; FFmpeg image/narration assembly; Gemini story generation; Cloudflare image generation; local Piper voice; separate production and publication queues; dedicated scheduled YouTube publisher service.

## Image generation
The image adapter uses Cloudflare Workers AI REST API with `@cf/black-forest-labs/flux-1-schnell`. Configure `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` privately in the deployment environment. The adapter saves generated image bytes and fails closed on API errors. It enforces a default internal cap of 80 generated images per UTC day. When the cap is reached, a partially completed job is paused until the next UTC reset and resumes from its saved script, images, and narration rather than starting over. Usage is visible through Telegram `/usage` and the protected API `/usage` endpoint. Cloudflare's free Workers AI allocation is 10,000 Neurons/day; FLUX pricing varies by image tiles and inference steps, so this cap is deliberately conservative and cannot account for other AI usage on the same Cloudflare account. The adapter defaults to 4 steps. Check the [current pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/) and dashboard before changing the cap.

## Story and narration
The Gemini adapter creates a JSON storyboard and validates the requested scene count before production. Configure `GEMINI_API_KEY` and, if needed, `GEMINI_MODEL`. The default model ID is configurable.

Narration uses local Piper TTS, not a paid per-character speech API. The worker downloads the configured voice once into `PIPER_DATA_DIR` (default `/data/voices`). The default `en_US-john-medium` voice is listed by Piper's [commercial-use guide](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md) as public-domain; retain the actual downloaded voice's `MODEL_CARD` and verify its training chain. Piper engine licensing is GPL-3.0-or-later. This is a practical free starting voice, not a claim of studio-quality acting. Voice files download automatically the first time the worker needs narration.

The production pipeline retains scripts and generated assets on failure. It renders vertical Shorts and horizontal long-form videos with captions, pan/zoom movement, an original procedural low-frequency horror ambience bed, and subtle per-scene procedural effects selected from the scene sound prompt (for example wind, rain, heartbeat, impact, or metallic creak). These are synthesized textures, not a licensed Foley library, realistic sampled effects, or a full orchestral score. Long-form videos also receive a generated 1280×720 title thumbnail, which is uploaded before temporary assets are removed. These are cinematic illustrated videos, not AI-generated live-action footage.

## Schedule policy
- Monday-Saturday: two Shorts/day.
- Sunday: three Shorts total.
- One weekly long-form video on a separately configured day.
- No Shorts on the long-form day.
- Default timezone: Africa/Lagos.
- The worker fills a two-day production horizon from the configured publication schedule, prevents duplicate slots, and stages each verified render in the separate publication queue while continuing with the next job.

## Run
Copy .env.example to .env, add secrets privately, then run docker compose up --build -d. Persistent /data storage is required. Configure a Google OAuth **Web application** client and add the exact value of `YOUTUBE_OAUTH_REDIRECT_URI` to its authorized redirect URIs. Place its client JSON at `./secrets/youtube-client-secret.json`, set `YOUTUBE_OAUTH_REDIRECT_URI=https://your-public-domain/oauth/youtube/callback` in `.env` (and add that exact URL in Google Cloud), then send `/auth` to the Telegram bot. Open the Google consent link and approve YouTube upload access. The callback stores the refresh token at `YOUTUBE_TOKEN_FILE` with restrictive file permissions. The publisher requires a valid owner OAuth token at that path. The OAuth web callback is implemented but still needs the actual deployed public URL and the owner's Google consent before uploads can be tested. YouTube's API requires scheduled videos to be private; a publishAt time in the past can publish immediately, so the app rejects near-due uploads. See https://developers.google.com/youtube/data/reference/rest/v3/videos.

Free hosts may sleep, limit storage, or disallow long FFmpeg jobs. Verify current terms and quotas. Check commercial-use licenses for every generation provider. The application intentionally does not publish until credentials and a validated render are present.
