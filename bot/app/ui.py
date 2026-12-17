"""Единая отправка сообщений: в личке слоты обновляются/удаляются, в группе — эфемерно."""
from __future__ import annotations

import logging
import time

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import EphemeralMessageParameters, InlineKeyboardMarkup

logger = logging.getLogger(__name__)

# (chat_id, user_id, slot) -> message_id
_slots: dict[tuple[int, int, str], int] = {}
_ADMIN_TTL = 600.0
_admin_cache: dict[int, tuple[float, bool]] = {}


async def _delete(bot: Bot, chat_id: int, message_id: int) -> None:
    try:
        await bot.delete_message(chat_id, message_id)
    except TelegramAPIError:
        pass


async def send_private(
    bot: Bot,
    chat_id: int,
    text: str,
    *,
    slot: str = "notice",
    user_id: int | None = None,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> int | None:
    """notice/menu и слоты `notice:*` — удалить прошлое и отправить новое (с уведомлением);
    остальные слоты — заменить. Возвращает id сообщения (для ответов реплаем)."""
    key = (chat_id, user_id or chat_id, slot)
    old_id = _slots.get(key)
    if old_id is not None:
        if slot in {"notice", "menu"} or slot.startswith("notice:"):
            await _delete(bot, chat_id, old_id)
            _slots.pop(key, None)
        else:
            try:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=old_id,
                    text=text,
                    reply_markup=reply_markup,
                )
                return old_id
            except TelegramAPIError as exc:
                if "message is not modified" in str(exc):
                    return old_id
                _slots.pop(key, None)
    try:
        message = await bot.send_message(chat_id, text, reply_markup=reply_markup)
    except TelegramAPIError as exc:
        logger.warning("Не смог написать %s: %s", chat_id, exc)
        return None
    message_id = getattr(message, "message_id", None)
    if message_id is not None:
        _slots[key] = message_id
    return message_id


async def _is_admin(bot: Bot, chat_id: int) -> bool:
    now = time.monotonic()
    cached = _admin_cache.get(chat_id)
    if cached and now - cached[0] < _ADMIN_TTL:
        return cached[1]
    try:
        member = await bot.get_chat_member(chat_id, bot.id)
        ok = member.status in ("administrator", "creator")
    except TelegramAPIError:
        ok = False
    _admin_cache[chat_id] = (now, ok)
    return ok


async def send_group(
    bot: Bot,
    chat_id: int,
    text: str,
    *,
    user_id: int | None = None,
    callback_query_id: str | None = None,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> bool:
    """Группа: всегда новое сообщение; персональный ответ — эфемерно."""
    params = None
    if callback_query_id:
        params = EphemeralMessageParameters(callback_query_id=callback_query_id)
    elif user_id is not None and await _is_admin(bot, chat_id):
        params = EphemeralMessageParameters(receiver_user_id=user_id)
    if params is not None:
        try:
            await bot.send_message(
                chat_id,
                text,
                reply_markup=reply_markup,
                ephemeral_message_parameters=params,
            )
            return True
        except TelegramAPIError as exc:
            logger.warning("Эфемерное сообщение не отправлено, шлю обычное: %s", exc)
    try:
        await bot.send_message(chat_id, text, reply_markup=reply_markup)
        return True
    except TelegramAPIError as exc:
        logger.warning("Не смог написать в группу %s: %s", chat_id, exc)
        return False


def reset() -> None:
    """Сбросить состояние слотов (для тестов)."""
    _slots.clear()
    _admin_cache.clear()
