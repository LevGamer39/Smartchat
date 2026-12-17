"""Личка: онбординг /start, выбор роли, /help."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from app import ui
from app.database import session_scope
from app.keyboards import role_keyboard, telegram_link_keyboard
from app.models import User, UserRole
from app.services import (
    create_telegram_link_code,
    get_user_by_telegram_id,
    telegram_full_name,
    upsert_user,
)

router = Router(name="private_start")

ROLE_TITLES = {
    UserRole.manager: "Руководитель",
    UserRole.executor: "Исполнитель",
}

ONBOARDING_TEXT = (
    "👋 Привет! Я ИИ-ассистент по поручениям.\n\n"
    "Выберите свою роль — от неё зависит, какие действия вам доступны:\n"
    "• 👔 Руководитель — ставит задачи и подтверждает результаты;\n"
    "• 🛠 Исполнитель — получает задачи и сдаёт результат."
)

HELP_TEXT = (
    "📋 Как пользоваться\n\n"
    "1. Выберите роль командой /start.\n"
    "2. Пришлите поручение текстом или голосовым — я соберу карточку на подтверждение. "
    "Если не распознал, пришлите командой /task <текст>.\n"
    "3. Добавьте меня в рабочий групповой чат — поручения из переписки я буду "
    "ловить и присылать вам на подтверждение в личку.\n"
    "4. Важно: в BotFather отключите Group Privacy (/setprivacy → Disable), "
    "иначе я не вижу сообщения группы.\n\n"
    "Команды: /start — профиль и роль, /task — создать поручение, "
    "/help — эта справка."
)


def welcome_text(user: User) -> str:
    role_title = ROLE_TITLES.get(user.role, user.role.value)
    return (
        f"✅ Вы в системе, {user.full_name}.\n"
        f"Ваша роль: {role_title}.\n\n"
        "Добавьте меня в рабочий чат или пришлите поручение в личку."
    )


@router.message(CommandStart(), F.chat.type == "private")
async def cmd_start(message: Message, bot: Bot) -> None:
    tg_user = message.from_user
    if tg_user is None:
        return
    with session_scope() as session:
        user = get_user_by_telegram_id(session, tg_user.id)
        has_user = user is not None
        text = welcome_text(user) if user else ONBOARDING_TEXT

    await ui.send_private(
        bot,
        message.chat.id,
        text,
        slot="menu",
        reply_markup=telegram_link_keyboard() if has_user else role_keyboard(),
    )


@router.callback_query(F.data.startswith("role:"))
async def choose_role(callback: CallbackQuery, bot: Bot) -> None:
    if callback.from_user is None or callback.message is None:
        await callback.answer()
        return
    if callback.message.chat.type != "private":
        await callback.answer("Выбор роли доступен только в личке с ботом.", show_alert=True)
        return

    raw_role = callback.data.split(":", 1)[1] if callback.data else ""
    try:
        role = UserRole(raw_role)
    except ValueError:
        await callback.answer("Неизвестная роль.", show_alert=True)
        return

    with session_scope() as session:
        user = upsert_user(
            session,
            telegram_id=callback.from_user.id,
            username=callback.from_user.username,
            full_name=telegram_full_name(callback.from_user),
            role=role,
        )
        text = welcome_text(user)

    await callback.answer(f"Роль сохранена: {ROLE_TITLES[role]}")
    try:
        await bot.edit_message_text(
            chat_id=callback.message.chat.id,
            message_id=callback.message.message_id,
            text=text,
            reply_markup=telegram_link_keyboard(),
        )
    except Exception:
        pass


async def _send_link_code(bot: Bot, chat_id: int, telegram_id: int) -> None:
    with session_scope() as session:
        link = create_telegram_link_code(session, telegram_id=telegram_id)
        code = link.code
    await ui.send_private(
        bot,
        chat_id,
        "🔗 Код для привязки Telegram\n\n"
        f"{code}\n\n"
        "Введите его на сайте в разделе «Telegram». "
        "Код действует 1 час и используется один раз.",
        slot="notice",
    )


@router.callback_query(F.data == "tg_link:code")
async def on_telegram_link_code(callback: CallbackQuery, bot: Bot) -> None:
    if callback.from_user is None or callback.message is None:
        await callback.answer()
        return
    if callback.message.chat.type != "private":
        await callback.answer(
            "Получить код можно только в личке с ботом.", show_alert=True
        )
        return
    await callback.answer("Код готов")
    await _send_link_code(bot, callback.message.chat.id, callback.from_user.id)


@router.message(
    F.chat.type == "private", F.text.regexp(r"(?i)^\s*получить код\s*$")
)
async def on_telegram_link_text(message: Message, bot: Bot) -> None:
    if message.from_user is None:
        return
    await _send_link_code(bot, message.chat.id, message.from_user.id)


@router.message(Command("help"), F.chat.type == "private")
async def cmd_help(message: Message, bot: Bot) -> None:
    await ui.send_private(
        bot,
        message.chat.id,
        HELP_TEXT,
        slot="menu",
        reply_markup=telegram_link_keyboard(),
    )
