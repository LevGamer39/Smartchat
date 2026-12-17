from uuid import UUID

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app import config


def role_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👔 Руководитель", callback_data="role:manager")],
            [InlineKeyboardButton(text="🛠 Сотрудник", callback_data="role:executor")],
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
    rows = [
        [InlineKeyboardButton(text="✓ Принял в работу", callback_data=f"task:ack:{task_id}")],
        [
            InlineKeyboardButton(text="📎 Сдать результат", callback_data=f"task:submit:{task_id}"),
            InlineKeyboardButton(text="⏸ Пауза", callback_data=f"task:blocker:{task_id}"),
        ],
        [
            InlineKeyboardButton(text="❓ Задать вопрос", callback_data=f"task:question:{task_id}"),
            InlineKeyboardButton(text="🕒 Запросить перенос", callback_data=f"task:extension:{task_id}"),
        ],
    ]
    if config.WEB_URL:
        rows.append(
            [InlineKeyboardButton(text="🌐 Открыть на сайте", url=config.WEB_URL)]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def question_keyboard(task_id: UUID) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✍️ Ответить", callback_data=f"mg:answer:{task_id}")],
        ]
    )


def extension_keyboard(task_id: UUID) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Согласовать", callback_data=f"mg:ext_ok:{task_id}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"mg:ext_no:{task_id}"),
            ],
        ]
    )


def task_pick_keyboard(tasks, action: str) -> InlineKeyboardMarkup:
    """Кнопки выбора задачи, когда активных задач несколько."""
    rows = [
        [
            InlineKeyboardButton(
                text=f"{task.title[:30]} — до {task.deadline:%d.%m %H:%M}",
                callback_data=f"task:{action}:{task.id}",
            )
        ]
        for task in tasks
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def tasks_list_keyboard(tasks) -> InlineKeyboardMarkup:
    """Кнопки открытия карточек задач из /tasks."""
    rows = [
        [
            InlineKeyboardButton(
                text=f"📋 {task.title[:35]}",
                callback_data=f"task:card:{task.id}",
            )
        ]
        for task in tasks
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def checkin_keyboard(task_id: UUID) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✓ Всё по плану", callback_data=f"task:plan:{task_id}")],
            [InlineKeyboardButton(text="⏸ Пауза", callback_data=f"task:blocker:{task_id}")],
            [InlineKeyboardButton(text="📎 Сдать результат", callback_data=f"task:submit:{task_id}")],
            [
                InlineKeyboardButton(text="❓ Вопрос", callback_data=f"task:question:{task_id}"),
                InlineKeyboardButton(text="🕒 Перенос", callback_data=f"task:extension:{task_id}"),
            ],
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
            [InlineKeyboardButton(text="✍️ Написать сотруднику", callback_data=f"mg:message:{task_id}")],
            [InlineKeyboardButton(text="🔔 Напомнить участнику", callback_data=f"mg:remind:{task_id}")],
        ]
    )
