"""Личка: приём текста/forward/голосовых и уточнений руководителя."""
from __future__ import annotations

import logging
from uuid import UUID

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import Message

from app import pipeline
from app.database import session_scope
from app.handlers import tasks
from app.models import DraftStatus, UserRole
from app.services import (
    clear_pending_action,
    get_active_draft_for_manager,
    get_active_task_for_executor,
    get_open_draft_for_manager,
    get_pending_action,
    get_user_by_telegram_id,
)
from app.stt import transcribe_voice
from app.ux import send_progress

logger = logging.getLogger(__name__)
router = Router(name="private_input")

_progress: dict[tuple[int, int], int] = {}

RESULT_TEXTS = {
    "preview": "✅ Карточка отправлена ниже. Проверьте и подтвердите.",
    "clarify": "❓ Нужно уточнить — вопрос отправил сообщением ниже.",
    "promise": "📝 Записал ваше обещание в личный контур.",
    "ignored": "🤔 Не вижу конкретного поручения.",
    "not_found": "Не нашёл профиль. Нажмите /start.",
    "error": "⚠️ Не смог разобрать сообщение. Попробуйте ещё раз позже.",
}


async def _show_progress(
    bot: Bot,
    key: tuple[int, int],
    chat_id: int,
    text: str,
) -> int:
    message_id = _progress.get(key)
    if message_id is not None:
        try:
            await bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=text)
            return message_id
        except TelegramAPIError:
            _progress.pop(key, None)
    message = await send_progress(bot, chat_id, text)
    _progress[key] = message.message_id
    return message.message_id


async def _finish_progress(bot: Bot, key: tuple[int, int], chat_id: int, result: str) -> None:
    message_id = _progress.pop(key, None)
    if message_id is None:
        return
    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=RESULT_TEXTS.get(result, RESULT_TEXTS["error"]),
        )
    except TelegramAPIError:
        pass


async def _message_text(message: Message, bot: Bot, key: tuple[int, int]) -> str | None:
    if message.text:
        return message.text
    if message.caption:
        return message.caption
    voice = message.voice or message.audio
    if voice is None:
        await message.answer("Пока понимаю текст, forward и голосовые сообщения.")
        return None

    await _show_progress(bot, key, message.chat.id, "⏳ Анализирую голосовое...")
    try:
        transcript = await transcribe_voice(bot, voice)
    except Exception:
        logger.exception("Ошибка транскрибации")
        await _finish_progress(bot, key, message.chat.id, "error")
        return None
    if not transcript:
        await _show_progress(
            bot, key, message.chat.id, "⚠️ Не разобрал речь. Попробуйте ещё раз."
        )
        return None
    await _show_progress(
        bot, key, message.chat.id, f"🎤 Распознал: {transcript[:300]}"
    )
    return transcript


async def _flush_private(
    bot: Bot,
    key: tuple[int, int],
    manager_id: UUID,
    chat_id: int,
) -> None:
    messages = pipeline.buffer.pop(key)
    if not messages:
        return
    text = "\n".join(item.text for item in messages)
    try:
        result = await pipeline.process_text(
            bot,
            manager_id=manager_id,
            text=text,
            source_chat_id=chat_id,
            source_message_id=messages[-1].message_id,
            source_context=text,
            private=True,
        )
    except Exception:
        logger.exception("Ошибка обработки личного сообщения")
        result = "error"
    await _finish_progress(bot, key, chat_id, result)


@router.message(Command("cancel"), F.chat.type == "private")
async def cmd_cancel(message: Message) -> None:
    if message.from_user is None:
        return
    key = (message.chat.id, message.from_user.id)
    pipeline.buffer.clear(key)
    pipeline.debouncer.cancel(key)
    _progress.pop(key, None)
    with session_scope() as session:
        user = get_user_by_telegram_id(session, message.from_user.id)
        if user is None:
            await message.answer("Сначала нажмите /start.")
            return
        clear_pending_action(session, user.id)
        draft = get_active_draft_for_manager(session, user.id)
        if draft is None:
            await message.answer("Нет активного черновика.")
            return
        draft.status = DraftStatus.cancelled
    await message.answer("❌ Черновик отменён.")


@router.message(F.chat.type == "private")
async def on_private_message(message: Message, bot: Bot) -> None:
    if message.from_user is None:
        return
    if message.text and message.text.startswith("/"):
        return

    with session_scope() as session:
        user = get_user_by_telegram_id(session, message.from_user.id)
        if user is None:
            await message.answer("Сначала нажмите /start, чтобы выбрать роль.")
            return
        user_id = user.id
        role = user.role
        owns_task = get_active_task_for_executor(session, user.id) is not None
        pending_action = get_pending_action(session, user.id)
        draft = (
            get_open_draft_for_manager(session, user.id)
            if role == UserRole.manager
            else None
        )
        draft_id = draft.id if draft else None

    # Руководитель, которому назначена активная задача, отвечает как исполнитель,
    # если ждёт сдачи/блокера по ней (кнопки task:*), а не mg:*.
    if role != UserRole.manager or (
        owns_task
        and draft_id is None
        and (pending_action is None or pending_action in {"submit", "blocker"})
    ):
        await tasks.on_executor_message(message, bot, user_id)
        return

    manager_id = user_id
    key = (message.chat.id, message.from_user.id)
    text = await _message_text(message, bot, key)
    if not text:
        return

    if await tasks.handle_manager_pending(message, bot, user_id, text):
        return

    if draft_id is not None:
        await _show_progress(bot, key, message.chat.id, "⏳ Применяю уточнение...")
        try:
            result = await pipeline.apply_clarification(bot, draft_id, text)
        except Exception:
            logger.exception("Ошибка применения уточнения")
            result = "error"
        await _finish_progress(bot, key, message.chat.id, result)
        return

    await _show_progress(bot, key, message.chat.id, "⏳ Анализирую...")
    pipeline.buffer.add(key, text, message.message_id)
    pipeline.schedule_flush(
        key,
        lambda: _flush_private(bot, key, manager_id, message.chat.id),
    )
