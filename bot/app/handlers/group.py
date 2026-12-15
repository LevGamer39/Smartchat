"""Групповые чаты: регистрация при добавлении бота."""
from __future__ import annotations

from typing import Any

from aiogram import F, Router
from aiogram.types import ChatMemberUpdated

from app.database import session_scope
from app.models import UserRole
from app.services import register_team_chat, telegram_full_name, upsert_user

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
