"""Этап 3: чек-ины, блокеры, сдача результата и приёмка."""
from __future__ import annotations

import logging
import re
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
    executor_keyboard,
    extension_keyboard,
    question_keyboard,
    task_pick_keyboard,
)
from app.llm import LLMError, llm
from app.models import ProofKind, Task, TaskStatus, User
from app.services import (
    TaskTransitionError,
    add_task_proof,
    approve_deadline_change,
    get_active_tasks_for_executor,
    get_user_by_telegram_id,
    get_user_by_username,
    pop_pending_action,
    pop_pending_content,
    reject_deadline_change,
    request_deadline_change,
    set_pending_action,
    set_pending_content,
    shift_deadline,
    transition_task,
)

logger = logging.getLogger(__name__)
router = Router(name="task_flow")

BLOCKER_MIN_CONFIDENCE = 0.5
_EXTENSION_RE = re.compile(r"(?i)(перен|сдвин|продл|не успе|отлож|давай на|можно на|на завтра|позже)")


def _short(text: str | None, limit: int = 500) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def _tg_id(message: Message | None) -> int | None:
    if message is None or message.from_user is None:
        return None
    return message.from_user.id


_STATUS_LABELS = {
    TaskStatus.in_progress: "🔵 В работе",
    TaskStatus.blocked: "⏸ На паузе",
    TaskStatus.pending_acceptance: "🟣 На приёмке",
    TaskStatus.done: "✓ Закрыто",
}


def _task_card_text(session, task: Task) -> str:
    manager = session.get(User, task.manager_id)
    lines = [
        "📋 Карточка задачи",
        "",
        f"Задача: {task.title}",
        f"Статус: {_STATUS_LABELS.get(task.status, task.status.value)}",
        f"Постановщик: {manager.full_name if manager else '—'}",
        f"Дедлайн: {pipeline.format_deadline(task.deadline)}",
        f"Ожидали: {task.expected_result}",
    ]
    if task.rework_note:
        lines.append(f"Правка руководителя: {task.rework_note}")
    if task.description:
        lines.append(f"Описание: {_short(task.description, 500)}")
    return "\n".join(lines)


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
        name = document.file_name or "файл"
        caption = (message.caption or "").strip()
        return (f"{caption} ({name})" if caption else name), ProofKind.file, document.file_id
    if message.photo:
        return ((message.caption or "").strip() or "фото"), ProofKind.photo, message.photo[-1].file_id
    return None


async def _parse_extension(text: str):
    try:
        verdict = await llm.detect_extension(text, pipeline.now_iso())
    except LLMError as exc:
        logger.warning("Детектор переноса недоступен: %s", exc)
        return None
    if (
        not verdict.has_request
        or verdict.confidence < BLOCKER_MIN_CONFIDENCE
        or not verdict.deadline_iso
    ):
        return None
    deadline = pipeline.parse_deadline(verdict.deadline_iso, text)
    if deadline is None:
        return None
    return deadline, verdict.reason


async def _send_question(
    bot: Bot,
    *,
    task_id: UUID,
    executor_id: UUID,
    text: str,
    kind: ProofKind = ProofKind.text,
    file_id: str | None = None,
) -> bool:
    with session_scope() as session:
        task = session.get(Task, task_id)
        if task is None or task.executor_id != executor_id:
            return False
        add_task_proof(
            session,
            task_id=task.id,
            author_id=executor_id,
            kind=kind,
            text_content=text,
            telegram_file_id=file_id,
        )
        manager = session.get(User, task.manager_id)
        manager_tg = manager.telegram_id if manager else None
        executor = session.get(User, task.executor_id)
        executor_name = executor.full_name if executor else "Сотрудник"
        title = task.title
    if manager_tg is None:
        return False
    await pipeline.send_user_dm(
        bot,
        manager_tg,
        "❓ Вопрос от сотрудника\n\n"
        f"Задача: {title}\n"
        f"Сотрудник: {executor_name}\n"
        f"Вопрос: {_short(text, 700)}",
        question_keyboard(task_id),
        slot=f"notice:question:{task_id}",
    )
    if file_id and kind == ProofKind.audio:
        try:
            await bot.send_voice(manager_tg, file_id)
        except TelegramAPIError as exc:
            logger.warning("Не смог переслать голосовой вопрос: %s", exc)
    return True


async def _submit_extension_request(
    bot: Bot,
    *,
    task_id: UUID,
    executor_id: UUID,
    text: str,
    new_deadline,
    reason: str,
) -> str:
    with session_scope() as session:
        task = session.get(Task, task_id)
        if task is None or task.executor_id != executor_id:
            return "not_found"
        old_deadline = task.deadline
        request_deadline_change(
            session, task, new_deadline=new_deadline, reason=reason or text
        )
        add_task_proof(
            session,
            task_id=task.id,
            author_id=executor_id,
            kind=ProofKind.text,
            text_content=f"Запрос переноса срока: {pipeline.format_deadline(old_deadline)} → "
            f"{pipeline.format_deadline(new_deadline)}. {reason or text}",
        )
        manager = session.get(User, task.manager_id)
        manager_tg = manager.telegram_id if manager else None
        executor = session.get(User, task.executor_id)
        executor_name = executor.full_name if executor else "Сотрудник"
        title = task.title
    if manager_tg is None:
        return "not_found"
    lines = [
        "🕒 Запрос переноса срока",
        "",
        f"Задача: {title}",
        f"Сотрудник: {executor_name}",
        f"Сейчас: {pipeline.format_deadline(old_deadline)}",
        f"Просит: {pipeline.format_deadline(new_deadline)}",
        f"Срок: {pipeline.format_deadline_diff(old_deadline, new_deadline)}",
    ]
    if reason:
        lines.append(f"Причина: {_short(reason, 500)}")
    await pipeline.send_user_dm(
        bot,
        manager_tg,
        "\n".join(lines),
        extension_keyboard(task_id),
        slot=f"notice:extension:{task_id}",
    )
    return "sent"


async def _request_extension(
    bot: Bot, *, task_id: UUID, executor_id: UUID, text: str
) -> tuple[str, object | None]:
    parsed = await _parse_extension(text)
    if parsed is None:
        return "unparsed", None
    deadline, reason = parsed
    result = await _submit_extension_request(
        bot,
        task_id=task_id,
        executor_id=executor_id,
        text=text,
        new_deadline=deadline,
        reason=reason,
    )
    return result, deadline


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
        task.rework_note = None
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
        "🟣 Сотрудник сдал результат",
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
        slot=f"notice:acceptance:{task_id}",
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
        executor_name = executor.full_name if executor else "Сотрудник"
        title, deadline = task.title, task.deadline

    if manager_tg is not None:
        alert = (
            "⚠ Препятствие у сотрудника\n\n"
            f"Задача: {title}\n"
            f"Сотрудник: {executor_name}\n"
            f"Дедлайн: {pipeline.format_deadline(deadline)}\n"
            f"Причина: {_short(text, 700)}"
        )
        await pipeline.send_user_dm(
            bot,
            manager_tg,
            alert,
            blocker_alert_keyboard(task_id),
            slot=f"notice:blocker:{task_id}",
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
    """Свободный ответ исполнителя: сдача, блокер, вопрос, перенос или заметка."""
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
        if name == "question":
            ok = await _send_question(
                bot,
                task_id=task_id,
                executor_id=user_id,
                text=text,
                kind=kind,
                file_id=file_id,
            )
            await pipeline.send_user_dm(
                bot,
                message.chat.id,
                "❓ Вопрос передал руководителю." if ok else "Задача не найдена.",
            )
            return
        if name == "extension":
            result, deadline = await _request_extension(
                bot, task_id=task_id, executor_id=user_id, text=text
            )
            if result == "unparsed":
                with session_scope() as session:
                    set_pending_action(
                        session, user_id=user_id, action="extension", task_id=task_id
                    )
                await pipeline.send_user_dm(
                    bot,
                    message.chat.id,
                    "Не понял новый срок. Напишите, например: «завтра к 12:00».",
                )
            elif result == "not_found":
                await pipeline.send_user_dm(bot, message.chat.id, "Задача не найдена.")
            else:
                await pipeline.send_user_dm(
                    bot,
                    message.chat.id,
                    "🕒 Запрос на перенос отправлен руководителю: "
                    f"{pipeline.format_deadline(deadline)}.",
                )
            return

    with session_scope() as session:
        active = get_active_tasks_for_executor(session, user_id)
        active_ids = [task.id for task in active]
    if not active_ids:
        await pipeline.send_user_dm(
            bot, message.chat.id, "Сейчас у вас нет активных задач."
        )
        return

    attachment = kind in {ProofKind.file, ProofKind.photo}
    extension = None
    verdict = None
    if not attachment and _EXTENSION_RE.search(text or ""):
        extension = await _parse_extension(text)
    if not attachment and extension is None:
        try:
            verdict = await llm.detect_blocker(text)
        except LLMError as exc:
            logger.warning("Детектор блокеров недоступен: %s", exc)
            verdict = None
    is_blocker = (
        verdict is not None
        and verdict.has_blocker
        and verdict.confidence >= BLOCKER_MIN_CONFIDENCE
    )
    is_submission = (
        verdict is not None
        and getattr(verdict, "is_submission", False)
        and not is_blocker
    )

    if len(active_ids) > 1 and (
        attachment or extension is not None or is_blocker or is_submission
    ):
        pick_action = (
            "submit"
            if attachment or is_submission
            else ("extension" if extension else "blocker")
        )
        with session_scope() as session:
            set_pending_content(
                session,
                user_id=user_id,
                action=pick_action,
                text=text,
                kind=kind,
                file_id=file_id,
            )
            keyboard = task_pick_keyboard(
                get_active_tasks_for_executor(session, user_id), pick_action
            )
        await pipeline.send_user_dm(
            bot,
            message.chat.id,
            "У вас несколько активных задач — выберите, к какой относится сообщение:",
            keyboard,
        )
        return

    task_id = active_ids[0]

    if attachment or is_submission:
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

    if extension is not None:
        new_deadline, reason = extension
        result = await _submit_extension_request(
            bot,
            task_id=task_id,
            executor_id=user_id,
            text=text,
            new_deadline=new_deadline,
            reason=reason,
        )
        if result == "not_found":
            await pipeline.send_user_dm(bot, message.chat.id, "Задача не найдена.")
        else:
            await pipeline.send_user_dm(
                bot,
                message.chat.id,
                "🕒 Запрос на перенос отправлен руководителю: "
                f"{pipeline.format_deadline(new_deadline)}.",
            )
        return

    if is_blocker:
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
        await pipeline.send_user_dm(bot, message.chat.id, "✅ Переслал сотруднику.")
        return True

    if name == "rework":
        with session_scope() as session:
            task = session.get(Task, task_id)
            if task is not None:
                task.rework_note = text
            add_task_proof(
                session, task_id=task_id, author_id=user_id, text_content=text
            )
        if executor_tg is not None:
            await pipeline.send_user_dm(
                bot,
                executor_tg,
                f"🎙 На доработку по задаче «{title}»:\n{text}\n\n"
                "Пришлите исправленный результат.",
                reply_markup=executor_keyboard(task_id),
                slot=f"notice:task:{task_id}",
            )
        await pipeline.send_user_dm(bot, message.chat.id, "✅ Правка ушла сотруднику.")
        return True

    if name == "answer":
        with session_scope() as session:
            add_task_proof(
                session,
                task_id=task_id,
                author_id=user_id,
                text_content=f"Ответ руководителя: {text}",
            )
        if executor_tg is not None:
            await pipeline.send_user_dm(
                bot,
                executor_tg,
                f"💬 Ответ руководителя по задаче «{title}»:\n{text}",
                reply_markup=executor_keyboard(task_id),
                slot=f"notice:task:{task_id}",
            )
        await pipeline.send_user_dm(bot, message.chat.id, "✅ Ответ переслал сотруднику.")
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

    deferred = None
    title = None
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

        if action == "card":
            if not is_executor:
                await callback.answer("Это задача другого сотрудника.", show_alert=True)
                return
            card_text = _task_card_text(session, task)
            await callback.answer("Открываю")
            deferred = ("card", card_text)
        elif action == "ack":
            if not is_executor:
                await callback.answer("Это задача другого сотрудника.", show_alert=True)
                return
            add_task_proof(
                session,
                task_id=task.id,
                author_id=user.id,
                text_content="Задача принята в работу",
            )
            manager = session.get(User, task.manager_id)
            manager_tg = manager.telegram_id if manager else None
            await callback.answer("Принято в работу")
            deferred = ("ack", manager_tg, user.full_name, task.title)
        elif action in {"plan", "blocker", "submit", "question", "extension"}:
            if not is_executor:
                await callback.answer("Это задача другого сотрудника.", show_alert=True)
                return
            if action == "plan":
                add_task_proof(
                    session,
                    task_id=task.id,
                    author_id=user.id,
                    text_content="Сотрудник подтвердил: всё по плану",
                )
                await callback.answer("Принято")
                await _edit(bot, callback, f"✓ Всё по плану: {task.title}")
                return
            stored = pop_pending_content(session, user.id)
            if stored is not None and stored[0] == action:
                await callback.answer("Принято")
                deferred = (action, user.id, stored[1:])
            else:
                set_pending_action(
                    session, user_id=user.id, action=action, task_id=task_id
                )
                await callback.answer("Жду ответ")
                prompts = {
                    "blocker": "Что случилось? Опишите препятствие текстом или голосовым — передам руководителю.",
                    "submit": "Пришлите результат текстом, голосовым или файлом.",
                    "question": "Какой вопрос по задаче? Пришлите текстом или голосовым.",
                    "extension": "На какой срок перенести? Напишите, например: «завтра к 12:00».",
                }
                await _prompt(callback, bot, prompts[action])
                return

        elif action in {"accept", "rework"}:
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

    if deferred is not None:
        kind = deferred[0]
        if kind == "card":
            _, card_text = deferred
            chat_id = callback.message.chat.id if callback.message is not None else tg_id
            await pipeline.send_user_dm(
                bot,
                chat_id,
                card_text,
                reply_markup=executor_keyboard(task_id),
                slot=f"task:{task_id}",
            )
            return
        if kind == "ack":
            _, manager_tg, executor_name, task_title = deferred
            if manager_tg is not None:
                await pipeline.send_user_dm(
                    bot,
                    manager_tg,
                    f"✓ Задача «{task_title}» принята в работу ({executor_name}).",
                )
            if callback.message is not None and getattr(callback.message, "text", None):
                current = callback.message.text
                if "✓ Принято в работу" not in current:
                    try:
                        await bot.edit_message_text(
                            chat_id=callback.message.chat.id,
                            message_id=callback.message.message_id,
                            text=f"{current}\n\n✓ Принято в работу",
                            reply_markup=callback.message.reply_markup,
                        )
                    except TelegramAPIError:
                        pass
            return
        _, executor_id, (text, proof_kind, file_id) = deferred
        chat_id = callback.message.chat.id if callback.message is not None else tg_id
        if kind == "submit":
            result = await submit_result(
                bot,
                task_id=task_id,
                executor_id=executor_id,
                text=text,
                kind=proof_kind,
                file_id=file_id,
            )
            reply = {
                "submitted": "📎 Результат отправил руководителю на приёмку.",
                "already": "Результат уже на приёмке.",
                "not_found": "Задача не найдена.",
            }.get(result, "⚠️ Не получилось сохранить результат.")
            await pipeline.send_user_dm(bot, chat_id, reply)
        elif kind == "blocker":
            await mark_blocked(
                bot,
                task_id=task_id,
                executor_id=executor_id,
                text=text,
                kind=proof_kind,
                file_id=file_id,
            )
            await pipeline.send_user_dm(bot, chat_id, "⏸ Пауза передана руководителю.")
        elif kind == "question":
            ok = await _send_question(
                bot,
                task_id=task_id,
                executor_id=executor_id,
                text=text,
                kind=proof_kind,
                file_id=file_id,
            )
            await pipeline.send_user_dm(
                bot, chat_id, "❓ Вопрос передал руководителю." if ok else "Задача не найдена."
            )
        elif kind == "extension":
            parsed = await _parse_extension(text)
            if parsed is None:
                await pipeline.send_user_dm(
                    bot,
                    chat_id,
                    "Не понял новый срок. Нажмите «🕒 Запросить перенос» и напишите, например: «завтра к 12:00».",
                )
            else:
                new_deadline, reason = parsed
                result = await _submit_extension_request(
                    bot,
                    task_id=task_id,
                    executor_id=executor_id,
                    text=text,
                    new_deadline=new_deadline,
                    reason=reason,
                )
                if result == "not_found":
                    await pipeline.send_user_dm(bot, chat_id, "Задача не найдена.")
                else:
                    await pipeline.send_user_dm(
                        bot,
                        chat_id,
                        "🕒 Запрос на перенос отправлен руководителю: "
                        f"{pipeline.format_deadline(new_deadline)}.",
                    )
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
            "Что доработать? Пришлите текст или голосовое — перешлю сотруднику.",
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
            old_deadline = task.deadline
            deadline = shift_deadline(session, task, days=1)
            deadline_text = pipeline.format_deadline(deadline)
            diff_text = pipeline.format_deadline_diff(old_deadline, deadline)
            await callback.answer("Дедлайн сдвинут")
        elif action in {"message", "remind", "answer"}:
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
        elif action == "ext_ok":
            approved = approve_deadline_change(session, task)
            if approved is None:
                await callback.answer("Нет запроса на перенос.", show_alert=True)
                return
            old_deadline, new_deadline = approved
            diff_text = pipeline.format_deadline_diff(old_deadline, new_deadline)
            add_task_proof(
                session,
                task_id=task.id,
                author_id=user.id,
                text_content=f"Руководитель согласовал перенос срока: {diff_text}",
            )
            await callback.answer("Перенос согласован")
        elif action == "ext_no":
            reject_deadline_change(session, task)
            current_deadline = task.deadline
            await callback.answer("Перенос отклонён")
        else:
            await callback.answer("Неизвестное действие.", show_alert=True)
            return

    if action == "extend":
        await _edit(bot, callback, f"📅 Дедлайн «{title}»: {deadline_text}")
        if executor_tg is not None:
            await pipeline.send_user_dm(
                bot,
                executor_tg,
                f"📅 По задаче «{title}» новый дедлайн: {deadline_text}.\n"
                f"Срок: {diff_text}",
                reply_markup=checkin_keyboard(task_id),
                slot=f"notice:task:{task_id}",
            )
        return

    if action == "ext_ok":
        await _edit(bot, callback, f"📅 Перенос согласован: {title}\nСрок: {diff_text}")
        if executor_tg is not None:
            await pipeline.send_user_dm(
                bot,
                executor_tg,
                f"📅 Перенос согласован по задаче «{title}».\nСрок: {diff_text}",
                reply_markup=checkin_keyboard(task_id),
                slot=f"notice:task:{task_id}",
            )
        return

    if action == "ext_no":
        await _edit(bot, callback, f"❌ Перенос отклонён: {title}")
        if executor_tg is not None:
            await pipeline.send_user_dm(
                bot,
                executor_tg,
                f"❌ Руководитель отклонил перенос срока по задаче «{title}». "
                f"Действуем в прежний срок: {pipeline.format_deadline(current_deadline)}.",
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
        prompts = {
            "remind": "Кому напомнить? Пришлите @username участника и текст напоминания.",
            "message": "Что написать сотруднику? Пришлите текст — перешлю по задаче.",
            "answer": "Что ответить сотруднику? Пришлите текст или голосовое.",
        }
        await _prompt(callback, bot, prompts.get(action, ""))
