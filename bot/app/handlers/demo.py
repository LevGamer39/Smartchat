"""Демо-меню жюри: /demo и кнопки симуляции."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app import demo, scheduler, summary, ui
from app.database import session_scope
from app.models import UserRole
from app.services import telegram_full_name, upsert_user

router = Router(name="demo")

DEMO_TEXT = (
    "🎬 Демо-режим\n\n"
    "Симулируйте сценарии руководителя и исполнителя без реальных данных."
)


def demo_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="☀️ Симулировать утро 09:00", callback_data="demo:morning")],
            [InlineKeyboardButton(text="⏰ Запустить чек-ин перед дедлайном", callback_data="demo:checkin")],
            [InlineKeyboardButton(text="🔄 Сбросить и загрузить демо-сценарий", callback_data="demo:seed")],
        ]
    )


@router.message(Command("demo"), F.chat.type == "private")
async def cmd_demo(message: Message, bot: Bot) -> None:
    if message.from_user is None:
        return
    with session_scope() as session:
        manager = upsert_user(
            session,
            telegram_id=message.from_user.id,
            username=message.from_user.username,
            full_name=telegram_full_name(message.from_user),
            role=UserRole.manager,
        )
        demo.seed_demo(session, manager.id)
    await ui.send_private(
        bot, message.chat.id, DEMO_TEXT, slot="menu", reply_markup=demo_keyboard()
    )


@router.callback_query(F.data.startswith("demo:"))
async def on_demo_action(callback: CallbackQuery, bot: Bot) -> None:
    if callback.from_user is None:
        await callback.answer()
        return
    action = (callback.data or "").split(":", 1)[1]
    with session_scope() as session:
        manager = upsert_user(
            session,
            telegram_id=callback.from_user.id,
            username=callback.from_user.username,
            full_name=telegram_full_name(callback.from_user),
            role=UserRole.manager,
        )
        manager_id = manager.id
        if action == "seed":
            demo.seed_demo(session, manager_id)

    if action == "seed":
        await callback.answer("Демо-сценарий загружен")
        if callback.message is not None:
            await ui.send_private(
                bot,
                callback.message.chat.id,
                "🔄 Демо-сценарий перезалит.",
                slot="notice",
            )
        return
    if action == "morning":
        await callback.answer("Собираю сводку")
        await summary.send_morning_summary(manager_id)
        return
    if action == "checkin":
        await callback.answer("Отправляю чек-ины")
        await scheduler.send_checkins(bot, force=True, manager_id=manager_id)
        return
    await callback.answer("Неизвестное действие.", show_alert=True)
