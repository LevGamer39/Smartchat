from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def role_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👔 Руководитель", callback_data="role:manager")],
            [InlineKeyboardButton(text="🛠 Исполнитель", callback_data="role:executor")],
        ]
    )
