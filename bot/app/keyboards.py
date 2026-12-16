from uuid import UUID

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def role_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👔 Руководитель", callback_data="role:manager")],
            [InlineKeyboardButton(text="🛠 Исполнитель", callback_data="role:executor")],
        ]
    )


def draft_keyboard(draft_id: UUID) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"draft:confirm:{draft_id}")],
            [InlineKeyboardButton(text="✏️ Изменить", callback_data=f"draft:edit:{draft_id}")],
            [InlineKeyboardButton(text="❌ Отменить", callback_data=f"draft:cancel:{draft_id}")],
        ]
    )


def executor_keyboard(task_id: UUID) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📎 Сдать результат", callback_data=f"task:submit:{task_id}")],
            [InlineKeyboardButton(text="⚠ Есть блокер", callback_data=f"task:blocker:{task_id}")],
        ]
    )


def checkin_keyboard(task_id: UUID) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✓ Всё по плану", callback_data=f"task:plan:{task_id}")],
            [InlineKeyboardButton(text="⚠ Есть блокер", callback_data=f"task:blocker:{task_id}")],
            [InlineKeyboardButton(text="📎 Сдать результат", callback_data=f"task:submit:{task_id}")],
        ]
    )


def acceptance_keyboard(task_id: UUID) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✓ Принять", callback_data=f"task:accept:{task_id}")],
            [InlineKeyboardButton(text="🎙 На доработку", callback_data=f"task:rework:{task_id}")],
        ]
    )


def telegram_link_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔗 Получить код", callback_data="tg_link:code")],
        ]
    )


def blocker_alert_keyboard(task_id: UUID) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📅 +1 день", callback_data=f"mg:extend:{task_id}")],
            [InlineKeyboardButton(text="✍️ Написать исполнителю", callback_data=f"mg:message:{task_id}")],
            [InlineKeyboardButton(text="🔔 Напомнить участнику", callback_data=f"mg:remind:{task_id}")],
        ]
    )
