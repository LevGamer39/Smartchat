"""Точка входа бота: aiogram long polling."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.types import BotCommand

from app import config
from app.database import create_tables
from app.handlers import group, start
from app.middlewares import MemberSyncMiddleware

COMMANDS = [
    BotCommand(command="start", description="Профиль и выбор роли"),
    BotCommand(command="help", description="Справка"),
]


def build_dispatcher() -> Dispatcher:
    dp = Dispatcher()
    dp.message.outer_middleware(MemberSyncMiddleware())
    dp.include_router(start.router)
    dp.include_router(group.router)
    return dp


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    if not config.BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set")
    create_tables()
    bot = Bot(token=config.BOT_TOKEN)
    dp = build_dispatcher()
    try:
        await bot.set_my_commands(COMMANDS)
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
