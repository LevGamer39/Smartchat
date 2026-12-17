"""Подтверждение, редактирование и отмена карточки-черновика."""
from __future__ import annotations

from uuid import UUID

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery

from app import pipeline
from app.database import session_scope
from app.keyboards import executor_keyboard
from app.models import DraftStatus, User
from app.services import create_task_from_draft, get_draft

router = Router(name="draft_callbacks")


def _executor_card(draft, executor: User, manager: User) -> str:
    return (
        "🆕 Вам поставили задачу\n\n"
        f"Задача: {draft.title or '—'}\n"
        f"Постановщик: {manager.full_name}\n"
        f"Дедлайн: {pipeline.format_deadline(draft.deadline)}\n"
        f"Ожидали: {draft.expected_result or '—'}"
        + (
            f"\nКонтекст: «{draft.source_context[:300]}»"
            if draft.source_context
            else ""
        )
    )


async def _edit_card(bot: Bot, callback: CallbackQuery, text: str) -> None:
    if callback.message is None:
        return
    try:
        await bot.edit_message_text(
            chat_id=callback.message.chat.id,
            message_id=callback.message.message_id,
            text=text,
            reply_markup=None,
        )
    except TelegramAPIError:
        await bot.send_message(callback.message.chat.id, text)


@router.callback_query(F.data.startswith("draft:"))
async def on_draft_action(callback: CallbackQuery, bot: Bot) -> None:
    if callback.from_user is None:
        await callback.answer()
        return
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return
    try:
        draft_id = UUID(parts[2])
    except ValueError:
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return
    action = parts[1]

    with session_scope() as session:
        draft = get_draft(session, draft_id)
        manager = session.get(User, draft.manager_id) if draft else None
        if draft is None or manager is None:
            await callback.answer("Черновик не найден.", show_alert=True)
            return
        if manager.telegram_id != callback.from_user.id:
            await callback.answer("Это карточка другого руководителя.", show_alert=True)
            return

        manager_tg = manager.telegram_id
        executor = session.get(User, draft.executor_id) if draft.executor_id else None
        task_id = None

        if action == "cancel":
            draft.status = DraftStatus.cancelled
            edit_text = "❌ Черновик отменён."
            answer_text = "Отменено"
            result = "cancel"
        elif action == "edit":
            draft.status = DraftStatus.needs_clarification
            draft.missing_fields = []
            draft.clarification_question = None
            edit_text = "✏️ Что изменить? Пришлите текст или голосовое сообщение."
            answer_text = "Жду правку"
            result = "edit"
        elif action == "confirm":
            if draft.status != DraftStatus.pending_confirmation:
                await callback.answer("Карточка уже обработана.", show_alert=True)
                return
            if not draft.executor_id or not draft.deadline or not draft.expected_result:
                await callback.answer(
                    "В карточке не хватает данных. Нажмите «Изменить».",
                    show_alert=True,
                )
                return
            if executor is None:
                await callback.answer("Исполнитель не найден.", show_alert=True)
                return
            task = create_task_from_draft(session, draft)
            task_id = task.id
            edit_text = "✅ Задача создана и отправлена исполнителю."
            answer_text = "Задача создана"
            result = "confirm"
            executor_tg = executor.telegram_id
            executor_card = _executor_card(draft, executor, manager)
        else:
            await callback.answer("Неизвестное действие.", show_alert=True)
            return

    await callback.answer(answer_text)
    await _edit_card(bot, callback, edit_text)

    if result == "confirm":
        delivered = await pipeline.send_user_dm(
            bot,
            executor_tg,
            executor_card,
            reply_markup=executor_keyboard(task_id),
            slot=f"task:{task_id}",
        )
        if not delivered:
            await pipeline.send_user_dm(
                bot,
                manager_tg,
                "⚠️ Задача создана, но я не смог написать исполнителю в личку. "
                "Попросите его нажать /start у бота.",
            )
