"""Telegram bot with strict owner allowlist."""
import asyncio
import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import Message
from app.config import settings
from app.scheduler import build_weekly_plan
from app.queue import initialize, list_jobs
from app.publish_queue import initialize_publish_queue, list_publications
from app.usage import image_usage_snapshot

dp = Dispatcher()


def authorized(message: Message) -> bool:
    return bool(settings.telegram_allowed_user_id) and str(message.from_user.id) == settings.telegram_allowed_user_id.strip()


@dp.message(Command("start", "help"))
async def help_cmd(message: Message):
    if authorized(message):
        await message.answer(
            "Horror Studio controls\n/status — provider readiness\n"
            "/schedule — weekly schedule\n/queue — production queue\n"
            "/publish — YouTube publication queue\n/usage — daily image budget\n/auth — connect your YouTube channel"
        )


@dp.message(Command("status"))
async def status_cmd(message: Message):
    if not authorized(message):
        return
    gemini = "ready" if settings.gemini_api_key else "missing GEMINI_API_KEY"
    images = "ready" if settings.cloudflare_account_id and settings.cloudflare_api_token else "missing Cloudflare AI credentials"
    youtube = "OAuth not connected" if not __import__("pathlib").Path(settings.youtube_token_file).is_file() else "OAuth token file found"
    usage = image_usage_snapshot(settings.cloudflare_daily_image_limit)
    await message.answer(
        "Horror Studio service status\n"
        "Telegram: online\n"
        f"Story generation: {gemini}\n"
        f"Image generation: {images} ({usage['used']}/{usage['limit']} images UTC today)\n"
        f"Local Piper voice: {settings.piper_voice_id} (downloads on first job)\n"
        f"YouTube: {youtube}\n"
        "YouTube publishes videos automatically after their private scheduled uploads are accepted."
    )


@dp.message(Command("auth"))
async def auth_cmd(message: Message):
    if not authorized(message):
        return
    if not settings.admin_api_token:
        await message.answer("Admin API token is not configured.")
        return
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{settings.api_base_url.rstrip('/')}/oauth/youtube/start",
                headers={"Authorization": f"Bearer {settings.admin_api_token}"},
                timeout=aiohttp.ClientTimeout(total=20),
            ) as response:
                data = await response.json()
                if response.status != 200:
                    await message.answer(f"YouTube setup is not ready: {data.get('detail', 'unknown error')}")
                    return
        await message.answer(
            "Open this Google authorization link and approve Horror Studio's YouTube upload access:\n"
            + data["authorization_url"]
            + "\n\nThe link expires in 15 minutes. Return here after Google confirms success."
        )
    except Exception:
        await message.answer("Could not start YouTube authorization. Check the API service and OAuth settings.")


@dp.message(Command("usage"))
async def usage_cmd(message: Message):
    if not authorized(message):
        return
    usage = image_usage_snapshot(settings.cloudflare_daily_image_limit)
    await message.answer(
        f"Cloudflare image usage today (UTC): {usage['used']}/{usage['limit']}\n"
        f"Remaining internal budget: {usage['remaining']} images.\n"
        "The worker pauses image generation at the cap; it never upgrades billing automatically."
    )


@dp.message(Command("schedule"))
async def schedule_cmd(message: Message):
    if not authorized(message):
        return
    plan = build_weekly_plan(settings)
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    lines = [
        f"{names[d['weekday']]}: " + ", ".join(
            f"{i['kind']} {i['time']}" for i in d["items"]
        )
        for d in plan["days"]
    ]
    await message.answer("\n".join(lines))


@dp.message(Command("queue"))
async def queue_cmd(message: Message):
    if not authorized(message):
        return
    initialize()
    jobs = list_jobs(10)
    if not jobs:
        await message.answer("Production queue is empty.")
        return
    lines = []
    for job in jobs:
        line = f"{job['kind']} | {job['status']} | {job['id'][:8]}"
        if job.get("scheduled_at"):
            line += f"\nNext attempt: {job['scheduled_at']}"
        if job.get("error"):
            line += f"\nError: {job['error'][:180]}"
        lines.append(line)
    await message.answer("\n\n".join(lines))


@dp.message(Command("publish"))
async def publish_cmd(message: Message):
    if not authorized(message):
        return
    initialize_publish_queue()
    items = list_publications(10)
    if not items:
        await message.answer("YouTube publication queue is empty.")
        return
    lines = []
    for item in items:
        line = (
            f"{item['kind']} | {item['status']} | {item['publish_at']} | "
            f"{item['id'][:8]}"
        )
        if item.get("youtube_video_id"):
            line += f"\nYouTube: https://youtu.be/{item['youtube_video_id']}"
        if item.get("error"):
            line += f"\nError: {item['error'][:180]}"
        lines.append(line)
    await message.answer("\n\n".join(lines))


async def run_bot():
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is missing")
    initialize()
    initialize_publish_queue()
    await dp.start_polling(Bot(settings.telegram_bot_token))


if __name__ == "__main__":
    asyncio.run(run_bot())
