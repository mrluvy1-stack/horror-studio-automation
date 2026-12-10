"""Best-effort Telegram notifications for terminal job states."""
import json
import logging
from urllib.request import Request, urlopen

from app.config import settings

log = logging.getLogger("horror.notifications")


def send_telegram_message(message: str) -> bool:
    token = settings.telegram_bot_token
    chat_id = settings.telegram_allowed_user_id
    if not token or not chat_id:
        return False
    payload = json.dumps({
        "chat_id": str(chat_id),
        "text": str(message)[:4000],
        "disable_web_page_preview": True,
    }).encode("utf-8")
    request = Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=12) as response:
            return 200 <= response.status < 300
    except Exception as exc:
        # Notifications must never crash production or publishing.
        log.warning("Telegram notification failed (network or API error).")
        return False
