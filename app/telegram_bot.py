"""Telegram bot with strict owner allowlist."""
import asyncio
from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import Message
from app.config import settings
from app.scheduler import build_weekly_plan
from app.queue import initialize, list_jobs
from app.publish_queue import initialize_publish_queue, list_publications

dp = Dispatcher()


def authorized(message: Message) -> bool:
    return bool(settings.telegram_allowed_user_id) and str(message.from_user.id) == settings.telegram_allowed_user_id.strip()


@dp.message(Command("start", "help"))
async def help_cmd(message: Message):
    if authorized(message):
        await message.answer(
            "Horror Studio controls\n/status — service status\n"
            "/schedule — weekly schedule\n/queue — production queue\n"
            "/publish — YouTube publication queue"
        )


@dp.message(Command("status"))
async def status_cmd(message: Message):
    if authorized(message):
        await message.answer(
            "Telegram bot is online. Automatic generation and publishing remain "
            "disabled until provider integrations and YouTube OAuth are completed."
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
    lines = [f"{j['kind']} | {j['status']} | {j['id'][:8]}" for j in jobs]
    await message.answer("\n".join(lines))


@dp.message(Command("publish"))
async def publish_cmd(message: Message):
    if not authorized(message):
        return
    initialize_publish_queue()
    items = list_publications(10)
    if not items:
        await message.answer("YouTube publication queue is empty.")
        return
    lines = [
        f"{item['kind']} | {item['status']} | {item['publish_at']} | "
        f"{item['id'][:8]}"
        for item in items
    ]
    await message.answer("\n".join(lines))


async def run_bot():
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is missing")
    initialize()
    initialize_publish_queue()
    await dp.start_polling(Bot(settings.telegram_bot_token))


if __name__ == "__main__":
    asyncio.run(run_bot())
