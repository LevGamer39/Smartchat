"""Личка: онбординг /start, выбор роли, /help."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    CallbackQuery,
    Message,
)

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
    UserRole.executor: "Сотрудник",
}

ONBOARDING_TEXT = (
    "👋 Привет! Я ИИ-ассистент по поручениям.\n\n"
    "Выберите свою роль — от неё зависит, какие действия вам доступны:\n"
    "• 👔 Руководитель — ставит задачи и подтверждает результаты;\n"
    "• 🛠 Сотрудник — получает задачи и сдаёт результат."
)

HELP_MANAGER = (
    "📋 Как пользоваться — руководитель\n\n"
    "• Пришлите поручение текстом или голосом — соберу карточку и попрошу подтвердить.\n"
    "• Не распознал — /task <текст> или ответьте /task на сообщение.\n"
    "• В группе ловлю поручения по @упоминанию и словам «сделай», «задача», «дедлайн»; "
    "карточку пришлю в личку.\n"
    "• /web — открыть веб-кабинет.\n\n"
    "Команды: /start, /task, /web, /help, /cancel.\n"
    "Для групп: в BotFather отключите Group Privacy (/setprivacy → Disable)."
)

HELP_EXECUTOR = (
    "📋 Как пользоваться — сотрудник\n\n"
    "• /tasks — мои задачи; откройте карточку и выберите действие.\n"
    "• Сдать: кнопка «Сдать результат» или просто файл/фото/текст «готово».\n"
    "• Вопрос, перенос, пауза — кнопки в карточке или в чек-ине.\n"
    "• /web — открыть веб-кабинет.\n\n"
    "Команды: /start, /tasks, /web, /help, /cancel."
)

ROLE_COMMANDS = {
    UserRole.manager: [
        BotCommand(command="start", description="Профиль и выбор роли"),
        BotCommand(command="task", description="Создать поручение из текста"),
        BotCommand(command="web", description="Открыть веб-кабинет"),
        BotCommand(command="help", description="Справка"),
        BotCommand(command="cancel", description="Отменить черновик"),
    ],
    UserRole.executor: [
        BotCommand(command="start", description="Профиль и выбор роли"),
        BotCommand(command="tasks", description="Мои активные задачи"),
        BotCommand(command="web", description="Открыть веб-кабинет"),
        BotCommand(command="help", description="Справка"),
        BotCommand(command="cancel", description="Отменить ожидание"),
    ],
}


async def apply_role_commands(bot: Bot, chat_id: int, role: UserRole) -> None:
    """Ставит персональное меню команд Telegram под роль пользователя."""
    setter = getattr(bot, "set_my_commands", None)
    if setter is None:
        return
    try:
        await setter(
            ROLE_COMMANDS[role],
            scope=BotCommandScopeChat(chat_id=chat_id),
        )
    except TelegramAPIError:
        pass


def welcome_text(user: User) -> str:
    role_title = ROLE_TITLES.get(user.role, user.role.value)
    if user.role == UserRole.manager:
        hint = "Добавьте меня в рабочий чат или пришлите поручение в личку."
    else:
        hint = "Ваши задачи — /tasks. Сдать результат можно кнопкой в карточке или файлом/фото/текстом."
    return (
        f"✅ Вы в системе, {user.full_name}.\n"
        f"Ваша роль: {role_title}.\n\n"
        f"{hint}"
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
        role = user.role if user else None

    if role is not None:
        await apply_role_commands(bot, message.chat.id, role)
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

    await apply_role_commands(bot, callback.from_user.id, role)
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
        slot="link",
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
    if message.from_user is None:
        return
    with session_scope() as session:
        user = get_user_by_telegram_id(session, message.from_user.id)
        role = user.role if user else None
    if role is None:
        await ui.send_private(
            bot,
            message.chat.id,
            ONBOARDING_TEXT,
            slot="menu",
            reply_markup=role_keyboard(),
        )
        return
    text = HELP_MANAGER if role == UserRole.manager else HELP_EXECUTOR
    await apply_role_commands(bot, message.chat.id, role)
    await ui.send_private(
        bot,
        message.chat.id,
        text,
        slot="menu",
        reply_markup=telegram_link_keyboard(),
    )
