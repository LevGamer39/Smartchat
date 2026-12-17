"""Точка входа бота: aiogram long polling."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeDefault,
)

from app import config, pipeline
from app import scheduler as task_scheduler
from app.database import create_tables
from app.handlers import demo, drafts, group, private, start, tasks
from app.middlewares import MemberSyncMiddleware

COMMANDS = [
    BotCommand(command="start", description="Профиль и выбор роли"),
    BotCommand(command="task", description="Создать поручение из текста"),
    BotCommand(command="help", description="Справка"),
    BotCommand(command="cancel", description="Отменить черновик"),
]

GROUP_COMMANDS = [
    BotCommand(command="task", description="Создать поручение из текста", is_ephemeral=True),
    BotCommand(command="help", description="Справка", is_ephemeral=True),
    BotCommand(command="cancel", description="Отменить черновик", is_ephemeral=True),
]


def build_dispatcher() -> Dispatcher:
    dp = Dispatcher()
    dp.message.outer_middleware(MemberSyncMiddleware())
    dp.include_router(start.router)
    dp.include_router(demo.router)
    dp.include_router(private.router)
    dp.include_router(drafts.router)
    dp.include_router(tasks.router)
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
        await bot.delete_my_commands(scope=BotCommandScopeDefault())
        await bot.set_my_commands(
            COMMANDS, scope=BotCommandScopeAllPrivateChats()
        )
        await bot.set_my_commands(
            GROUP_COMMANDS, scope=BotCommandScopeAllGroupChats()
        )
        task_scheduler.start(bot)
        await dp.start_polling(bot)
    finally:
        task_scheduler.shutdown()
        pipeline.debouncer.cancel_all()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
