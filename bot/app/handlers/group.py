"""Групповые чаты: регистрация, триггерный перехват и склейка контекста."""
from __future__ import annotations

import logging
from uuid import UUID

from aiogram import Bot, F, Router
from aiogram.types import ChatMemberUpdated, Message

from app import pipeline
from app.database import session_scope
from app.models import User, UserRole
from app.services import get_team_chat, register_team_chat, telegram_full_name, upsert_user
from app.stt import transcribe_voice

logger = logging.getLogger(__name__)
router = Router(name="group")


@router.my_chat_member(F.chat.type.in_({"group", "supergroup"}))
async def on_my_chat_member(event: ChatMemberUpdated) -> None:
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
        await pipeline.process_text(
            bot,
            manager_id=manager_id,
            text=text,
            source_chat_id=chat_id,
            source_message_id=messages[-1].message_id,
            source_context=text,
            team_chat_id=team_chat_id,
            group_chat_id=chat_id,
            private=False,
        )
    except Exception:
        logger.exception("Ошибка обработки группового сообщения")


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

    key = (message.chat.id, tg_user.id)
    raw_text = message.text or message.caption or ""
    reply = message.reply_to_message
    reply_to_bot = bool(
        reply is not None
        and reply.from_user is not None
        and reply.from_user.is_bot
    )
    active = pipeline.buffer.is_active(key)
    trigger = pipeline.has_trigger(raw_text, reply_to_bot=reply_to_bot)
    if not active and not trigger:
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
