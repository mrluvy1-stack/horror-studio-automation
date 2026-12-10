# Owner setup required

These steps cannot be completed by a GitHub code commit alone.

1. In GitHub, open Settings → General → Danger Zone → Change repository visibility and make this repository **Private**. It is currently public because the connected GitHub integration cannot change repository visibility.
2. Choose a deployment host supporting Docker, persistent disks, outbound network access, and long-running FFmpeg processes. A sleeping/free web host is not reliable for daily unattended publishing.
3. Add environment variables from .env.example in the host's secret manager. Never paste bot tokens or API keys into chat or commit them.
4. Set TELEGRAM_ALLOWED_USER_ID to your numeric Telegram account ID. This is not the bot username.
5. Add YouTube OAuth client JSON as secrets/youtube-client-secret.json and complete Google consent. Keep the refresh token in the persistent /data volume.
6. Choose text, image and speech providers. Confirm current free-tier limits and commercial-use permissions before enabling monetized content.
7. Deploy and verify /health. Start the Telegram bot service and test /status and /schedule.
8. Test an upload with privacy=private before enabling scheduled public publishing.

The present code does not yet implement the autonomous generation worker, durable job state/retries, publication scheduler, or end-to-end QA gate. Those are required before calling the system complete.
