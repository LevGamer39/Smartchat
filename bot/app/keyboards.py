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
