# YouTube OAuth setup

This is a one-time setup. The owner authorizes the Horror Studio channel; the application stores the refresh token in the persistent `/data` volume and never commits it to Git.

## 1. Prepare Google Cloud

1. Open [Google Cloud Console](https://console.cloud.google.com/).
2. Select or create a project.
3. Enable **YouTube Data API v3**.
4. Configure the OAuth consent screen. If the app is in Testing mode, add the Google account that owns the channel as a test user.
5. Create an OAuth client ID with application type **Web application**.
6. Add the exact callback URL from `YOUTUBE_OAUTH_REDIRECT_URI` under Authorized redirect URIs. Example: `https://your-domain.example/oauth/youtube/callback`.
7. Download the client JSON.

Google may require OAuth verification or additional consent-screen setup depending on the app's audience and scopes.

## 2. Configure the host

- Put the downloaded JSON at `./secrets/youtube-client-secret.json`.
- Set `YOUTUBE_OAUTH_REDIRECT_URI` to the public HTTPS callback URL.
- Set `ADMIN_API_TOKEN` and `TELEGRAM_ALLOWED_USER_ID` privately.
- Ensure the API and publisher containers share the same persistent `/data` volume.

Never paste the client JSON, access token, refresh token, or bot token into a chat or commit them to Git.

## 3. Authorize from Telegram

1. Start the API, Telegram bot, and publisher services.
2. Send `/auth` to the Horror Studio Telegram bot.
3. Open the Google link it returns and sign in with the account that owns the channel.
4. Approve YouTube upload access.
5. The callback page should confirm that Horror Studio is connected.
6. Send `/status` in Telegram. It should report that the OAuth token file was found.

The OAuth state expires after 15 minutes. If it expires, send `/auth` again.

## 4. What the publisher does

The publisher uploads a finished video as private with a future `publishAt` time. YouTube then handles the scheduled public release. The application enforces a 15-minute lead-time buffer; it refuses late jobs rather than risking an accidental immediate public upload.

A successful upload is recorded as `scheduled` in Telegram `/publish`. Temporary media is deleted only after YouTube returns a video ID; `story.json` is retained.

**Important for unattended publishing:** if the Google OAuth consent screen is an External app left in **Testing**, Google expires refresh tokens after 7 days for scopes beyond basic profile/email. That would stop scheduled uploads until you authorize again. Before relying on daily automation, change the app publishing status to **In production**. Google may show an unverified-app warning or require verification depending on the app's use and audience. See Google's [refresh-token rules](https://developers.google.com/identity/protocols/oauth2#expiration) and [production-readiness guidance](https://developers.google.com/identity/protocols/oauth2/production-readiness/overview).