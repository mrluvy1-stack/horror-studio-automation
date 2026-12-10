"""Telegram bot with a strict owner allowlist."""
import asyncio
from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import Message
from app.config import settings
from app.scheduler import build_weekly_plan

dp = Dispatcher()

def authorized(message: Message) -> bool:
    return bool(settings.telegram_allowed_user_id) and str(message.from_user.id) == settings.telegram_allowed_user_id.strip()

@dp.message(Command("start", "help"))
async def help_cmd(message: Message):
    if authorized(message):
        await message.answer("Horror Studio\n/status — status\n/schedule — schedule preview")

@dp.message(Command("status"))
async def status_cmd(message: Message):
    if authorized(message):
        await message.answer("Telegram bot is responding. Generation and upload are disabled until providers and YouTube OAuth are configured.")

@dp.message(Command("schedule"))
async def schedule_cmd(message: Message):
    if not authorized(message): return
    plan = build_weekly_plan(settings)
    names = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]
    await message.answer("\n".join(f"{names[d['weekday']]}: " + ", ".join(f"{i['kind']} {i['time']}" for i in d["items"]) for d in plan["days"]))

async def run_bot():
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is missing")
    await dp.start_polling(Bot(settings.telegram_bot_token))

if __name__ == "__main__":
    asyncio.run(run_bot())
