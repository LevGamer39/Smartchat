"""Этап 3: чек-ины, блокеры, сдача результата и приёмка."""
from __future__ import annotations

import logging
from uuid import UUID

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, Message

from app import pipeline, ui
from app.database import session_scope
from app.keyboards import (
    acceptance_keyboard,
    blocker_alert_keyboard,
    checkin_keyboard,
)
from app.llm import LLMError, llm
from app.models import ProofKind, Task, TaskStatus, User
from app.services import (
    TaskTransitionError,
    add_task_proof,
    get_active_task_for_executor,
    get_user_by_telegram_id,
    get_user_by_username,
    pop_pending_action,
    set_pending_action,
    shift_deadline,
    transition_task,
)

logger = logging.getLogger(__name__)
router = Router(name="task_flow")

BLOCKER_MIN_CONFIDENCE = 0.5


def _short(text: str | None, limit: int = 500) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _tg_id(message: Message | None) -> int | None:
    if message is None or message.from_user is None:
        return None
    return message.from_user.id


async def _edit(bot: Bot, callback: CallbackQuery, text: str) -> None:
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


async def _prompt(callback: CallbackQuery, bot: Bot, text: str) -> None:
    """Вопрос после кнопки: в группе — виден только нажавшему, в личке — уведомление."""
    if callback.message is None:
        return
    if callback.message.chat.type != "private":
        await ui.send_group(
            bot, callback.message.chat.id, text, callback_query_id=callback.id
        )
        return
    await pipeline.send_user_dm(bot, callback.message.chat.id, text)


async def _proof_from_message(bot: Bot, message: Message) -> tuple[str, ProofKind, str | None] | None:
    """Текст ответа исполнителя: текст, подпись, расшифровка голосового."""
    if message.text:
        return message.text, ProofKind.text, None
    if message.caption:
        return message.caption, ProofKind.text, None

    voice = message.voice or message.audio
    if voice is not None:
        from app.stt import transcribe_voice

        await pipeline.send_user_dm(bot, message.chat.id, "⏳ Слушаю голосовое...")
        try:
            text = await transcribe_voice(bot, voice)
        except Exception:
            logger.exception("Ошибка транскрибации ответа исполнителя")
            await pipeline.send_user_dm(bot, message.chat.id, "⚠️ Не разобрал голосовое.")
            return None
        if not text:
            await pipeline.send_user_dm(bot, message.chat.id, "⚠️ Не разобрал речь.")
            return None
        return text, ProofKind.audio, voice.file_id

    document = message.document
    if document is not None:
        return document.file_name or "файл", ProofKind.file, document.file_id
    if message.photo:
        return "фото", ProofKind.photo, message.photo[-1].file_id
    return None


async def submit_result(
    bot: Bot,
    *,
    task_id: UUID,
    executor_id: UUID,
    text: str,
    kind: ProofKind = ProofKind.text,
    file_id: str | None = None,
) -> str:
    with session_scope() as session:
        task = session.get(Task, task_id)
        if task is None or task.executor_id != executor_id:
            return "not_found"
        add_task_proof(
            session,
            task_id=task.id,
            author_id=executor_id,
            kind=kind,
            text_content=text,
            telegram_file_id=file_id,
        )
        task.submitted_result = text
        try:
            transition_task(session, task, TaskStatus.pending_acceptance)
        except TaskTransitionError:
            return "already"
        manager = session.get(User, task.manager_id)
        manager_tg = manager.telegram_id if manager else None
        title, expected = task.title, task.expected_result

    if manager_tg is None:
        return "submitted"

    verdict = None
    if kind in {ProofKind.text, ProofKind.audio}:
        try:
            verdict = await llm.check_acceptance(expected, text)
        except LLMError as exc:
            logger.warning("Сверка результата недоступна: %s", exc)
    lines = [
        "🟣 Исполнитель сдал результат",
        "",
        f"Задача: {title}",
        f"Прислали: {_short(text, 700)}",
        "",
    ]
    if verdict is None:
        lines.append("Сверка не делалась — проверьте результат вручную.")
    else:
        lines.append(
            "Сверка: "
            + ("✓ совпадает" if verdict.matches else "⚠ есть расхождения")
            + f" ({verdict.confidence:.0%})"
        )
        if verdict.summary:
            lines.append(verdict.summary)
        if verdict.gaps:
            lines.append("Чего не хватает: " + "; ".join(verdict.gaps))
    await pipeline.send_user_dm(
        bot,
        manager_tg,
        "\n".join(lines),
        acceptance_keyboard(task_id),
        slot=f"task:{task_id}",
    )
    if file_id:
        try:
            if kind == ProofKind.photo:
                await bot.send_photo(manager_tg, file_id)
            else:
                await bot.send_document(manager_tg, file_id)
        except TelegramAPIError as exc:
            logger.warning("Не смог переслать вложение: %s", exc)
    return "submitted"


async def mark_blocked(
    bot: Bot,
    *,
    task_id: UUID,
    executor_id: UUID,
    text: str,
    kind: ProofKind = ProofKind.text,
    file_id: str | None = None,
) -> str:
    with session_scope() as session:
        task = session.get(Task, task_id)
        if task is None or task.executor_id != executor_id:
            return "not_found"
        add_task_proof(
            session,
            task_id=task.id,
            author_id=executor_id,
            kind=kind,
            text_content=text,
            telegram_file_id=file_id,
        )
        if task.status != TaskStatus.blocked:
            try:
                transition_task(session, task, TaskStatus.blocked)
            except TaskTransitionError:
                pass
        manager = session.get(User, task.manager_id)
        manager_tg = manager.telegram_id if manager else None
        executor = session.get(User, task.executor_id)
        executor_name = executor.full_name if executor else "Исполнитель"
        title, deadline = task.title, task.deadline

    if manager_tg is not None:
        alert = (
            "⚠ Препятствие у исполнителя\n\n"
            f"Задача: {title}\n"
            f"Исполнитель: {executor_name}\n"
            f"Дедлайн: {pipeline.format_deadline(deadline)}\n"
            f"Причина: {_short(text, 700)}"
        )
        await pipeline.send_user_dm(
            bot,
            manager_tg,
            alert,
            blocker_alert_keyboard(task_id),
            slot=f"task:{task_id}",
        )
        if file_id:
            try:
                await bot.send_voice(manager_tg, file_id)
            except TelegramAPIError:
                try:
                    await bot.send_audio(manager_tg, file_id)
                except TelegramAPIError as exc:
                    logger.warning("Не смог переслать аудио-пруф: %s", exc)
    return "blocked"


async def on_executor_message(message: Message, bot: Bot, user_id: UUID) -> None:
    """Свободный ответ исполнителя: сдача, блокер или заметка по задаче."""
    tg_id = _tg_id(message)
    if tg_id is None:
        return
    parsed = await _proof_from_message(bot, message)
    if parsed is None:
        await pipeline.send_user_dm(
            bot, message.chat.id, "Пришлите текст, голосовое сообщение или файл."
        )
        return
    text, kind, file_id = parsed

    with session_scope() as session:
        action = pop_pending_action(session, user_id)
    if action is not None:
        name, task_id = action
        if name == "submit":
            result = await submit_result(
                bot,
                task_id=task_id,
                executor_id=user_id,
                text=text,
                kind=kind,
                file_id=file_id,
            )
            reply = {
                "submitted": "📎 Результат отправил руководителю на приёмку.",
                "already": "Результат уже на приёмке.",
                "not_found": "Задача не найдена.",
            }.get(result, "⚠️ Не получилось сохранить результат.")
            await pipeline.send_user_dm(bot, message.chat.id, reply)
            return
        if name == "blocker":
            await mark_blocked(
                bot,
                task_id=task_id,
                executor_id=user_id,
                text=text,
                kind=kind,
                file_id=file_id,
            )
            await pipeline.send_user_dm(
                bot, message.chat.id, "⏸ Пауза передана руководителю."
            )
            return

    with session_scope() as session:
        task = get_active_task_for_executor(session, user_id)
        task_id = task.id if task else None

    if task_id is None:
        add_note = "Сейчас у вас нет активных задач."
        await pipeline.send_user_dm(bot, message.chat.id, add_note)
        return

    try:
        verdict = await llm.detect_blocker(text)
    except LLMError as exc:
        logger.warning("Детектор блокеров недоступен: %s", exc)
        verdict = None

    if (
        verdict is not None
        and verdict.has_blocker
        and verdict.confidence >= BLOCKER_MIN_CONFIDENCE
    ):
        await mark_blocked(
            bot,
            task_id=task_id,
            executor_id=user_id,
            text=text,
            kind=kind,
            file_id=file_id,
        )
        await pipeline.send_user_dm(
            bot, message.chat.id, "⏸ Похоже на препятствие — передал руководителю."
        )
        return

    with session_scope() as session:
        add_task_proof(
            session,
            task_id=task_id,
            author_id=user_id,
            kind=kind,
            text_content=text,
            telegram_file_id=file_id,
        )
    await pipeline.send_user_dm(bot, message.chat.id, "📝 Записал в нить задачи.")


async def handle_manager_pending(
    message: Message, bot: Bot, user_id: UUID, text: str
) -> bool:
    """Ответ руководителя после кнопки: сообщение, напоминание или правка."""
    with session_scope() as session:
        action = pop_pending_action(session, user_id)
        if action is None:
            return False
        name, task_id = action
        task = session.get(Task, task_id)
        if task is None or task.manager_id != user_id:
            return False
        executor = session.get(User, task.executor_id)
        executor_tg = executor.telegram_id if executor else None
        title = task.title

    if name == "message":
        if executor_tg is not None:
            await pipeline.send_user_dm(
                bot, executor_tg, f"✍️ Сообщение по задаче «{title}»:\n{text}"
            )
        await pipeline.send_user_dm(bot, message.chat.id, "✅ Переслал исполнителю.")
        return True

    if name == "rework":
        with session_scope() as session:
            add_task_proof(
                session, task_id=task_id, author_id=user_id, text_content=text
            )
        if executor_tg is not None:
            await pipeline.send_user_dm(
                bot,
                executor_tg,
                f"🎙 На доработку по задаче «{title}»:\n{text}\n\n"
                "Пришлите исправленный результат.",
            )
        await pipeline.send_user_dm(bot, message.chat.id, "✅ Правка ушла исполнителю.")
        return True

    if name == "remind":
        match = pipeline.MENTION_RE.search(text)
        if match is None:
            await pipeline.send_user_dm(
                bot, message.chat.id, "Укажите @username участника в сообщении."
            )
            return True
        username = match.group(0)
        with session_scope() as session:
            participant = get_user_by_username(session, username)
            participant_tg = participant.telegram_id if participant else None
        if participant_tg is None:
            await pipeline.send_user_dm(
                bot, message.chat.id, f"Не нашёл {username} среди участников."
            )
            return True
        note = text.replace(username, "", 1).strip() or "Проверьте статус задачи."
        await pipeline.send_user_dm(
            bot, participant_tg, f"🔔 Напоминание по задаче «{title}»:\n{note}"
        )
        await pipeline.send_user_dm(bot, message.chat.id, "✅ Напоминание отправил.")
        return True
    return False


@router.callback_query(F.data.startswith("task:"))
async def on_task_button(callback: CallbackQuery, bot: Bot) -> None:
    if callback.from_user is None:
        await callback.answer()
        return
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return
    try:
        task_id = UUID(parts[2])
    except ValueError:
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return
    action = parts[1]
    tg_id = callback.from_user.id

    with session_scope() as session:
        user = get_user_by_telegram_id(session, tg_id)
        task = session.get(Task, task_id)
        if user is None or task is None:
            await callback.answer("Задача не найдена.", show_alert=True)
            return
        is_executor = task.executor_id == user.id
        is_manager = task.manager_id == user.id
        executor_tg = None
        if is_manager:
            executor = session.get(User, task.executor_id)
            executor_tg = executor.telegram_id if executor else None

        if action in {"plan", "blocker", "submit"}:
            if not is_executor:
                await callback.answer("Это задача другого исполнителя.", show_alert=True)
                return
            if action == "plan":
                add_task_proof(
                    session,
                    task_id=task.id,
                    author_id=user.id,
                    text_content="Исполнитель подтвердил: всё по плану",
                )
                await callback.answer("Принято")
                await _edit(bot, callback, f"✓ Всё по плану: {task.title}")
                return
            set_pending_action(session, user_id=user.id, action=action, task_id=task_id)
            await callback.answer("Жду ответ")
            prompt = (
                "Что случилось? Опишите препятствие текстом или голосовым — передам руководителю."
                if action == "blocker"
                else "Пришлите результат текстом, голосовым или файлом."
            )
            await _prompt(callback, bot, prompt)
            return

        if action in {"accept", "rework"}:
            if not is_manager:
                await callback.answer("Приёмка доступна руководителю.", show_alert=True)
                return
            if task.status != TaskStatus.pending_acceptance:
                await callback.answer("Задача уже не на приёмке.", show_alert=True)
                return
            title = task.title
            if action == "accept":
                transition_task(session, task, TaskStatus.done)
                done = True
            else:
                transition_task(session, task, TaskStatus.in_progress)
                set_pending_action(
                    session, user_id=user.id, action="rework", task_id=task_id
                )
                done = False
            await callback.answer("Принято" if done else "Жду правку")
        else:
            await callback.answer("Неизвестное действие.", show_alert=True)
            return

    if action == "accept":
        await _edit(bot, callback, f"✓ Принято: {title}")
        if executor_tg is not None:
            await pipeline.send_user_dm(
                bot, executor_tg, f"✓ Руководитель принял задачу «{title}». Закрыто."
            )
    else:
        await _edit(bot, callback, f"🎙 На доработке: {title}")
        await _prompt(
            callback,
            bot,
            "Что доработать? Пришлите текст или голосовое — перешлю исполнителю.",
        )


@router.callback_query(F.data == "summary:checkin")
async def on_summary_checkin(callback: CallbackQuery, bot: Bot) -> None:
    """Кнопка «Запустить чек-ин» из утренней сводки: принудительно по всем."""
    from app import scheduler

    await callback.answer("Запускаю чек-ины")
    with session_scope() as session:
        user = get_user_by_telegram_id(session, callback.from_user.id)
        manager_id = user.id if user else None
    sent = await scheduler.send_checkins(bot, force=True, manager_id=manager_id)
    if callback.message is not None:
        if callback.message.chat.type != "private":
            await ui.send_group(
                bot,
                callback.message.chat.id,
                f"🎙 Отправил чек-инов: {sent}",
                callback_query_id=callback.id,
            )
        else:
            await pipeline.send_user_dm(
                bot, callback.message.chat.id, f"🎙 Отправил чек-инов: {sent}"
            )
@router.callback_query(F.data.startswith("mg:"))
async def on_manager_alert(callback: CallbackQuery, bot: Bot) -> None:
    if callback.from_user is None:
        await callback.answer()
        return
    parts = (callback.data or "").split(":")
    if len(parts) != 3:
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return
    try:
        task_id = UUID(parts[2])
    except ValueError:
        await callback.answer("Некорректная кнопка.", show_alert=True)
        return
    action = parts[1]
    tg_id = callback.from_user.id

    with session_scope() as session:
        user = get_user_by_telegram_id(session, tg_id)
        task = session.get(Task, task_id)
        if user is None or task is None or task.manager_id != user.id:
            await callback.answer("Задача не найдена.", show_alert=True)
            return
        executor = session.get(User, task.executor_id)
        executor_tg = executor.telegram_id if executor else None
        title = task.title

        if action == "extend":
            deadline = shift_deadline(session, task, days=1)
            deadline_text = pipeline.format_deadline(deadline)
            await callback.answer("Дедлайн сдвинут")
        elif action in {"message", "remind"}:
            set_pending_action(
                session, user_id=user.id, action=action, task_id=task_id
            )
            await callback.answer("Жду текст")
        elif action == "resolve":
            if task.status != TaskStatus.blocked:
                await callback.answer("Задача не на паузе.", show_alert=True)
                return
            transition_task(session, task, TaskStatus.in_progress)
            await callback.answer("Пауза снята")
        else:
            await callback.answer("Неизвестное действие.", show_alert=True)
            return

    if action == "extend":
        await _edit(bot, callback, f"📅 Дедлайн «{title}»: {deadline_text}")
        if executor_tg is not None:
            await pipeline.send_user_dm(
                bot,
                executor_tg,
                f"📅 По задаче «{title}» новый дедлайн: {deadline_text}.",
                reply_markup=checkin_keyboard(task_id),
                slot=f"task:{task_id}",
            )
        return

    if action == "resolve":
        await _edit(bot, callback, f"▶️ Пауза снята: {title}")
        if executor_tg is not None:
            await pipeline.send_user_dm(
                bot,
                executor_tg,
                f"▶️ Руководитель снял паузу по задаче «{title}». Продолжайте.",
            )
        return

    if callback.message is not None:
        prompt = (
            "Кому напомнить? Пришлите @username участника и текст напоминания."
            if action == "remind"
            else "Что написать исполнителю? Пришлите текст — перешлю по задаче."
        )
        await _prompt(callback, bot, prompt)
