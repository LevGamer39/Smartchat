"""UX ожидания: typing-индикатор и редактируемое промежуточное сообщение."""
from __future__ import annotations

from aiogram import Bot
from aiogram.enums import ChatAction
from aiogram.types import Message


async def send_progress(bot: Bot, chat_id: int, text: str = "⏳ Секунду...") -> Message:
    await bot.send_chat_action(chat_id, ChatAction.TYPING)
    return await bot.send_message(chat_id, text)


async def update_progress(bot: Bot, chat_id: int, message_id: int, text: str, **kwargs) -> None:
    await bot.edit_message_text(
        text=text,
        chat_id=chat_id,
        message_id=message_id,
        **kwargs,
    )
