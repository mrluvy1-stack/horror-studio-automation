# Horror Studio Automation

Telegram-controlled production and publishing system for the Horror Studio YouTube channel.

## Honest status
The repository contains the production pipeline, Cloudflare D1/Worker control-plane source, a GitHub Actions one-shot production workflow, and a separate Docker Compose alternative. The Cloudflare Worker is deployed, the Telegram approval gate is live in the Worker, and the production workflow code is merged. The first complete render → Telegram review → approval → YouTube scheduled upload still needs a live end-to-end run. CI tests do not prove external Gemini, image inference, Telegram media delivery, or YouTube upload integrations work. Never commit secrets.

## Architecture
The recommended no-paid-container path is Cloudflare Workers + D1 for Telegram, scheduling, durable job state, encrypted YouTube OAuth, and the daily image budget. The Worker dispatches a temporary GitHub Actions runner for each production job; the runner uses Gemini, Piper and FFmpeg, sends the completed MP4 to the owner in Telegram, and waits for an explicit Approve or Reject action before any YouTube upload. Auto-publish is OFF by default and can only be enabled with `/autopublish on` in the owner-authorized Telegram chat. When approved (or when the owner explicitly enables auto-publish), the runner uploads to YouTube with a future private `publishAt` time and reports the YouTube ID back to D1. This avoids running FFmpeg inside a Worker or paying for Cloudflare Containers. See [Cloudflare setup](cloudflare/README.md).

The repository also retains a Docker Compose path with FastAPI, Telegram polling, SQLite queues, a Python worker, and a scheduled YouTube publisher. That path requires a persistent container host and storage; it is not the preferred no-paid-host design.

## Image generation
The image adapter uses Cloudflare Workers AI `@cf/black-forest-labs/flux-1-schnell` with the model's documented `steps` parameter (default 4). The internal budget is 80 images per UTC day. When the Cloudflare Worker is configured, reservations are atomic in D1 and shared across GitHub Actions runs; the local Docker path uses its persistent SQLite database. Jobs pause at the daily cap and resume after UTC reset if enough time remains before their scheduled release. A slot that would be too late is skipped rather than published late. The Worker never enables billing or upgrades a Cloudflare plan.

Cloudflare documents a 10,000-Neuron daily free allocation; actual image cost depends on output tiles and inference steps. The 80-image cap is a conservative internal guard, not a guarantee that the entire Cloudflare account has no other AI usage. Check [current Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/) and the account dashboard.

## Story, narration, and sound
Gemini creates a JSON storyboard with scene narration, image prompts, and sound-effect cues. The pipeline validates scene count and duration, reuses saved story/assets on local retries, and creates consistent image-based horror sequences with camera movement and captions.

Narration uses local Piper TTS, not a paid per-character speech API. The default `en_US-john-medium` voice is listed in Piper's [commercial-use guide](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md) as public-domain; retain its downloaded `MODEL_CARD` and verify the training chain. Piper engine licensing is GPL-3.0-or-later. This is a free starting voice, not a claim of studio-quality character acting.

FFmpeg assembles vertical Shorts and horizontal long-form videos with captions, pan/zoom movement, a locally generated horror ambience bed, and subtle procedural per-scene sound textures selected from the scene cue (wind, rain, heartbeat, impact, metallic creak). These are synthesized textures, not a licensed Foley library or a full orchestral score. Long-form videos receive a generated 1280×720 title thumbnail. This is cinematic illustrated horror, not AI-generated live-action footage.

## Publishing schedule
- Monday–Saturday: two Shorts/day, except the weekly long-form day.
- Sunday: three Shorts total.
- One weekly long-form video on its separately configured day.
- No Shorts on the long-form day.
- Default timezone: `Africa/Lagos`.
- The Worker queues two days ahead, requires a two-hour production lead, and starts the next job as soon as the previous upload is accepted by YouTube.

## Cloudflare + GitHub Actions setup

1. Create a Cloudflare D1 database and execute `cloudflare/schema.sql`.
2. Deploy `cloudflare/worker.js`, bind D1 as `DB`, and add a `*/5 * * * *` Cron Trigger.
3. Add the Worker variables and secrets listed in [cloudflare/README.md](cloudflare/README.md).
4. Add GitHub Actions secrets: `WORKER_BASE_URL`, `WORKER_ACTION_SECRET`, `GEMINI_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`, and `CLOUDFLARE_API_TOKEN`.
5. Configure a Google OAuth Web application with the Worker callback URL and enable YouTube Data API v3.
6. Set the Telegram webhook using the protected Worker endpoint, then send `/auth` to the bot and approve YouTube access.
7. Check `/status`, `/schedule`, `/queue`, `/publish`, and `/usage` in Telegram. The Worker re-registers the webhook on its first cron run after deployment so Telegram sends `callback_query` updates. Review actions are owner-ID restricted. Large Telegram review copies are compressed below the 50 MB bot upload limit; the original render is retained for YouTube. If compression or delivery fails, no YouTube upload occurs.

The Worker encrypts the YouTube refresh token in D1. If Google's OAuth consent screen is an External app left in **Testing**, refresh tokens expire after seven days for non-basic scopes; change publishing status to **In production** before relying on unattended publishing. Google may show an unverified-app warning or require verification depending on use. See Google's [refresh-token rules](https://developers.google.com/identity/protocols/oauth2#expiration).

The production workflow runs in a temporary GitHub Actions runner. Failed job assets are retained as a GitHub artifact for three days; after a successful YouTube upload, generated media is deleted and the story metadata is retained in D1. GitHub Actions included minutes and Cloudflare Free quotas still apply, especially after the repository is made private.

## Local Docker Compose alternative

Copy `.env.example` to `.env`, set the required credentials privately, then run:

```bash
docker compose up --build -d
```

This alternative needs a persistent host and `/data` volume. For Google OAuth, place the Web application client JSON at `./secrets/youtube-client-secret.json`, set the exact public `YOUTUBE_OAUTH_REDIRECT_URI`, and follow [the YouTube OAuth guide](docs/YOUTUBE_OAUTH_SETUP.md).

## Verification
GitHub Actions currently passes 78 tests, including FFmpeg rendering/thumbnail/sound integration checks, a real Piper voice smoke test, Cloudflare Worker syntax validation, D1 schema validation, and Docker Compose configuration validation. A green CI run still does not replace the pending live Gemini/Cloudflare/YouTube end-to-end test. YouTube scheduled videos must be private when uploaded and must have a future `publishAt` time; the system refuses near-due uploads rather than accidentally publishing immediately. See [YouTube videos.insert](https://developers.google.com/youtube/v3/docs/videos/insert).
