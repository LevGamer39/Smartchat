"""Групповые чаты: регистрация, триггерный перехват и склейка контекста."""
from __future__ import annotations

import logging
from uuid import UUID

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import ChatMemberUpdated, Message

from app import pipeline, ui
from app.database import session_scope
from app.models import DraftStatus, User, UserRole
from app.services import (
    clear_pending_action,
    get_active_draft_for_manager,
    get_draft_by_clarification_message,
    get_team_chat,
    get_user_aliases,
    get_user_by_telegram_id,
    register_team_chat,
    telegram_full_name,
    upsert_user,
)
from app.stt import transcribe_voice

logger = logging.getLogger(__name__)
router = Router(name="group")


@router.my_chat_member(F.chat.type.in_({"group", "supergroup"}))
async def on_my_chat_member(event: ChatMemberUpdated, bot: Bot) -> None:
    if event.new_chat_member.status not in ("member", "administrator"):
        return
    inviter = event.from_user
    if inviter is None or inviter.is_bot:
        return
    with session_scope() as session:
        manager = upsert_user(
            session,
            telegram_id=inviter.id,
            username=inviter.username,
            full_name=telegram_full_name(inviter),
            role=UserRole.manager,
        )
        register_team_chat(
            session,
            chat_id=event.chat.id,
            title=event.chat.title,
            manager_id=manager.id,
        )
    try:
        await bot.send_message(event.chat.id, GROUP_HELP)
    except TelegramAPIError as exc:
        logger.warning("Не смог отправить справку в группу %s: %s", event.chat.id, exc)


def _with_reply_context(message: Message, text: str) -> str:
    reply = message.reply_to_message
    if reply is None:
        return text
    reply_text = reply.text or reply.caption
    if not reply_text:
        return text
    author = "—"
    if reply.from_user is not None:
        author = telegram_full_name(reply.from_user)
    return f"[в ответ на {author}: «{reply_text[:300]}»]\n{text}"


async def _flush_group(
    bot: Bot,
    key: tuple[int, int],
    manager_id: UUID,
    chat_id: int,
    team_chat_id: int,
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
            team_chat_id=team_chat_id,
            group_chat_id=chat_id,
            group_user_id=key[1],
            private=False,
        )
        logger.info("Группа %s: разбор «%s» → %s", chat_id, text[:80], result)
    except Exception:
        logger.exception("Ошибка обработки группового сообщения")


GROUP_HELP_MANAGER = (
    "📋 Команды в группе\n\n"
    "/task <текст> — создать поручение из текста или ответом на сообщение\n"
    "/help — эта справка\n"
    "/cancel — отменить черновик и ожидание\n\n"
    "Поручения также ловлю из сообщений с @упоминанием, алиасом или словами "
    "«сделай», «подготовь», «задача», «дедлайн»."
)

GROUP_HELP_EXECUTOR = (
    "📋 Команды в группе\n\n"
    "/help — эта справка\n"
    "/cancel — отменить ожидание\n\n"
    "Задачи ставит руководитель. Ваши задачи и сдача результата — в личке "
    "с ботом: /tasks."
)

GROUP_HELP = GROUP_HELP_MANAGER


def _group_context(message: Message):
    with session_scope() as session:
        team_chat = get_team_chat(session, message.chat.id)
        if team_chat is None:
            return None
        manager = session.get(User, team_chat.manager_id)
        if manager is None:
            return None
        return manager.id, team_chat.id


@router.message(Command("help"), F.chat.type.in_({"group", "supergroup"}))
async def cmd_group_help(message: Message, bot: Bot) -> None:
    if message.from_user is None or _group_context(message) is None:
        return
    with session_scope() as session:
        user = get_user_by_telegram_id(session, message.from_user.id)
        role = user.role if user else UserRole.executor
    text = GROUP_HELP_MANAGER if role == UserRole.manager else GROUP_HELP_EXECUTOR
    await ui.send_group(bot, message.chat.id, text, user_id=message.from_user.id)


@router.message(Command("cancel"), F.chat.type.in_({"group", "supergroup"}))
async def cmd_group_cancel(message: Message, bot: Bot) -> None:
    if message.from_user is None:
        return
    ctx = _group_context(message)
    if ctx is None:
        return
    manager_id, _ = ctx
    key = (message.chat.id, message.from_user.id)
    pipeline.buffer.clear(key)
    pipeline.debouncer.cancel(key)
    cancelled = False
    with session_scope() as session:
        user = get_user_by_telegram_id(session, message.from_user.id)
        is_manager = user is not None and user.role == UserRole.manager
        if is_manager:
            clear_pending_action(session, manager_id)
            draft = get_active_draft_for_manager(session, manager_id)
            cancelled = draft is not None
            if draft is not None:
                draft.status = DraftStatus.cancelled
        if user is not None:
            clear_pending_action(session, user.id)
    if is_manager:
        text = "❌ Черновик отменён." if cancelled else "Нечего отменять."
    else:
        text = "Ожидание отменено."
    await ui.send_group(bot, message.chat.id, text, user_id=message.from_user.id)


@router.message(Command("task"), F.chat.type.in_({"group", "supergroup"}))
async def cmd_group_task(message: Message, bot: Bot) -> None:
    if message.from_user is None:
        return
    ctx = _group_context(message)
    if ctx is None:
        return
    with session_scope() as session:
        user = get_user_by_telegram_id(session, message.from_user.id)
        if user is not None and user.role != UserRole.manager:
            await ui.send_group(
                bot,
                message.chat.id,
                "Команда /task доступна только руководителю.",
                user_id=message.from_user.id,
            )
            return
    manager_id, team_chat_id = ctx
    parts = (message.text or "").split(maxsplit=1)
    body = parts[1].strip() if len(parts) > 1 else ""
    if not body and message.reply_to_message is not None:
        reply = message.reply_to_message
        body = (reply.text or reply.caption or "").strip()
    if not body:
        await ui.send_group(
            bot,
            message.chat.id,
            "Пришлите задачу: /task <текст> или ответьте /task на сообщение.",
            user_id=message.from_user.id,
        )
        return
    pipeline.buffer.clear((message.chat.id, message.from_user.id))
    await pipeline.process_text(
        bot,
        manager_id=manager_id,
        text=body,
        source_chat_id=message.chat.id,
        source_message_id=message.message_id,
        source_context=body,
        team_chat_id=team_chat_id,
        group_chat_id=message.chat.id,
        group_user_id=message.from_user.id,
        force_task=True,
    )


@router.message(F.chat.type.in_({"group", "supergroup"}))
async def on_group_message(message: Message, bot: Bot) -> None:
    tg_user = message.from_user
    if tg_user is None or tg_user.is_bot:
        return
    if message.text and message.text.startswith("/"):
        return

    with session_scope() as session:
        team_chat = get_team_chat(session, message.chat.id)
        if team_chat is None:
            return
        manager = session.get(User, team_chat.manager_id)
        if manager is None:
            return
        manager_id = manager.id
        team_chat_id = team_chat.id
        aliases = tuple(
            alias for alias, tg_id in get_user_aliases(session) if tg_id is not None
        )

    key = (message.chat.id, tg_user.id)
    raw_text = message.text or message.caption or ""
    reply = message.reply_to_message
    reply_to_bot = bool(
        reply is not None
        and reply.from_user is not None
        and reply.from_user.is_bot
    )
    if reply_to_bot and reply is not None:
        with session_scope() as session:
            draft = get_draft_by_clarification_message(
                session, manager_id=manager_id, message_id=reply.message_id
            )
            draft_id = draft.id if draft else None
        if draft_id is not None:
            text = raw_text
            voice = message.voice or message.audio
            if voice is not None:
                try:
                    text = await transcribe_voice(bot, voice)
                except Exception:
                    logger.exception("Ошибка транскрибации ответа на уточнение")
                    return
            if text:
                pipeline.buffer.clear(key)
                await pipeline.apply_clarification(bot, draft_id, text)
                return

    active = pipeline.buffer.is_active(key)
    trigger = pipeline.has_trigger(raw_text, reply_to_bot=reply_to_bot, aliases=aliases)
    if not active and not trigger:
        logger.info("Группа %s: без триггера «%s»", message.chat.id, raw_text[:80])
        return

    text = raw_text
    voice = message.voice or message.audio
    if voice is not None:
        try:
            text = await transcribe_voice(bot, voice)
        except Exception:
            logger.exception("Ошибка транскрибации группового голосового")
            return
    if not text:
        return

    pipeline.buffer.add(key, _with_reply_context(message, text), message.message_id)
    pipeline.schedule_flush(
        key,
        lambda: _flush_group(bot, key, manager_id, message.chat.id, team_chat_id),
    )
