"""Middleware автоматического маппинга участников групп."""
from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import Message

from app.database import session_scope
from app.models import UserRole
from app.services import get_team_chat, telegram_full_name, upsert_user


class MemberSyncMiddleware(BaseMiddleware):
    """При активности в зарегистрированной группе заводит/обновляет User.

    Существующие роли не понижаются: руководитель, добавленный ранее, остаётся
    руководителем, новый участник получает роль executor по умолчанию.
    """

    async def __call__(
        self,
        handler: Callable[[Message, dict[str, Any]], Awaitable[Any]],
        event: Message,
        data: dict[str, Any],
    ) -> Any:
        chat = event.chat
        tg_user = event.from_user
        if (
            chat is not None
            and chat.type in ("group", "supergroup")
            and tg_user is not None
            and not tg_user.is_bot
        ):
            with session_scope() as session:
                if get_team_chat(session, chat.id) is not None:
                    upsert_user(
                        session,
                        telegram_id=tg_user.id,
                        username=tg_user.username,
                        full_name=telegram_full_name(tg_user),
                        default_role=UserRole.executor,
                    )
        return await handler(event, data)
