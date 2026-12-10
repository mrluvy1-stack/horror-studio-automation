# Cloudflare control plane

This is the free-tier control-plane path for the project. The Cloudflare Worker handles Telegram commands, the publishing calendar, D1 queue state, daily image-budget reservations, and encrypted YouTube OAuth storage. It dispatches actual FFmpeg/Piper production to a short-lived GitHub Actions runner. The Worker itself does not attempt to run FFmpeg.

## D1 database

1. Create a D1 database in the Cloudflare dashboard.
2. Open its Console and execute the complete contents of `cloudflare/schema.sql`.
3. Add a D1 binding named `DB` to the Worker.

## Worker

Upload `cloudflare/worker.js` as a module Worker. Add a Cron Trigger of `*/5 * * * *`. The Worker also dispatches the next production job immediately when a previous job reports completion. It requires a two-hour lead before a scheduled release to leave enough time for image generation, narration, and rendering.

Required Worker variables:

| Variable | Value |
|---|---|
| `GITHUB_OWNER` | `mrluvy1-stack` |
| `GITHUB_REPO` | `horror-studio-automation` |
| `GITHUB_REF` | `main` |
| `APP_TIMEZONE` | `Africa/Lagos` |
| `LONGFORM_WEEKDAY` | `5` (Monday=0; Saturday) |
| `LONGFORM_PUBLISH_TIME` | `17:00` |
| `SHORTS_PUBLISH_TIMES` | `10:00,18:00` |
| `SUNDAY_SHORTS_PUBLISH_TIMES` | `09:00,14:00,19:00` |
| `AUTO_QUEUE_DAYS` | `2` |
| `DAILY_IMAGE_LIMIT` | `80` |
| `MAX_CONCURRENT_PRODUCTION` | `1` |

Required Worker secrets:

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_WEBHOOK_SECRET` (Telegram secret-token format: 1–256 characters, A–Z/a–z/0–9/_/-)
- `TELEGRAM_ALLOWED_USER_ID`
- `WORKER_ACTION_SECRET` (also add the same value to GitHub Actions secrets)
- `GITHUB_TOKEN` (fine-grained GitHub token with Actions: write and repository metadata read)
- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`
- `YOUTUBE_OAUTH_REDIRECT_URI` (exact Worker URL ending in `/oauth/youtube/callback`)
- `TOKEN_ENCRYPTION_KEY` (long random secret; the Worker derives an AES-GCM key from it)

## Telegram webhook

After the Worker is deployed, call `POST https://YOUR-WORKER-URL/internal/telegram/set-webhook` with header `Authorization: Bearer WORKER_ACTION_SECRET`. The Worker registers its own webhook URL and secret token with Telegram. Only the configured Telegram user ID can issue commands. The `/queue` command shows the current production percentage and the latest scene/render stage.

## Google OAuth

Create a Google OAuth client of type **Web application**, enable YouTube Data API v3, and add the exact Worker callback URL as an authorized redirect URI. The Telegram `/auth` command returns the Google consent link. The Worker stores the returned token encrypted in D1; GitHub Actions retrieves a short-lived credential document through the authenticated internal endpoint. The token is not stored in the repository.

## GitHub Actions secrets

The production workflow requires these repository Actions secrets:

- `WORKER_BASE_URL`: the deployed Worker origin, without a trailing slash
- `WORKER_ACTION_SECRET`: same value as the Worker secret
- `GEMINI_API_KEY`
- `CLOUDFLARE_ACCOUNT_ID`
- `CLOUDFLARE_API_TOKEN`: Workers AI inference permission for the target account

The workflow is dispatched by the Worker with a job ID, content type, and scheduled release time. It runs the Python production pipeline, gets the YouTube OAuth credential from the Worker, uploads the video privately with the scheduled `publishAt` time, and calls the Worker completion endpoint.

## Safety and billing

- The Worker never enables paid Cloudflare products or upgrades an account.
- The D1 image counter reserves each image request atomically and pauses at the daily cap. If the scheduled release still has at least a two-hour lead after the next UTC reset, the job is re-queued and its script is retained in D1; images and narration from the temporary runner are regenerated on retry. If the slot would be too late, it is marked failed and the next scheduled slot continues.
- The GitHub runner is temporary; video assets are removed only after YouTube returns a video ID. The story metadata is retained in the runner workspace only for the duration of the run unless explicitly uploaded as an artifact.
- A production run that does not report back within three hours is marked failed for manual inspection; it is not automatically re-dispatched because the YouTube upload might already have succeeded.
- Cloudflare Worker/D1 free-plan quotas and GitHub Actions included minutes still apply. Private-repository Actions usage must be monitored after the repository is made private.


**Important for unattended publishing:** if the Google OAuth consent screen is an External app left in **Testing**, Google expires refresh tokens after 7 days for scopes beyond basic profile/email. That would stop scheduled uploads until you authorize again. Before relying on daily automation, change the app publishing status to **In production**. Google may show an unverified-app warning or require verification depending on the app's use and audience. See Google's [refresh-token rules](https://developers.google.com/identity/protocols/oauth2#expiration) and [production-readiness guidance](https://developers.google.com/identity/protocols/oauth2/production-readiness/overview).