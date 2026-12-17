"""ORM-модели домена бота.

Таблицы и enum'ы имеют префикс ``bot_``, чтобы выделить схему бота в общей БД.
Первичные ключи — UUIDv7 (см. правила БД в корневом AGENTS.md).
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def uuid_pk() -> Column:
    return Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid7,
        server_default=text("uuidv7()"),
    )


class UserRole(str, enum.Enum):
    manager = "manager"
    executor = "executor"


class TaskStatus(str, enum.Enum):
    in_progress = "in_progress"
    blocked = "blocked"
    pending_acceptance = "pending_acceptance"
    done = "done"


class ProofKind(str, enum.Enum):
    text = "text"
    audio = "audio"
    file = "file"
    photo = "photo"


class DraftStatus(str, enum.Enum):
    needs_clarification = "needs_clarification"
    pending_confirmation = "pending_confirmation"
    confirmed = "confirmed"
    cancelled = "cancelled"


class User(Base):
    __tablename__ = "bot_users"

    id = uuid_pk()
    telegram_id = Column(BigInteger, unique=True, nullable=False, index=True)
    username = Column(String(255), nullable=True)
    full_name = Column(String(255), nullable=False)
    role = Column(
        SAEnum(UserRole, name="bot_user_role"),
        nullable=False,
        default=UserRole.executor,
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class TeamChat(Base):
    __tablename__ = "bot_team_chats"

    id = uuid_pk()
    chat_id = Column(BigInteger, unique=True, nullable=False, index=True)
    title = Column(String(255), nullable=True)
    manager_id = Column(
        UUID(as_uuid=True), ForeignKey("bot_users.id"), nullable=False
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    manager = relationship("User")


class Task(Base):
    __tablename__ = "bot_tasks"

    id = uuid_pk()
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)

    manager_id = Column(
        UUID(as_uuid=True), ForeignKey("bot_users.id"), nullable=False
    )
    executor_id = Column(
        UUID(as_uuid=True), ForeignKey("bot_users.id"), nullable=False
    )
    team_chat_id = Column(
        UUID(as_uuid=True), ForeignKey("bot_team_chats.id"), nullable=True
    )

    source_chat_id = Column(BigInteger, nullable=True)
    source_message_id = Column(BigInteger, nullable=True)
    source_context = Column(Text, nullable=True)

    deadline = Column(DateTime(timezone=True), nullable=False)
    expected_result = Column(Text, nullable=False)
    submitted_result = Column(Text, nullable=True)
    # Когда отправили чек-ин исполнителю, чтобы не слать его повторно.
    checkin_sent_at = Column(DateTime(timezone=True), nullable=True)
    # Запрос исполнителя на перенос срока (ждёт решения руководителя).
    requested_deadline = Column(DateTime(timezone=True), nullable=True)
    request_reason = Column(Text, nullable=True)
    # Комментарий руководителя при возврате на доработку (сбрасывается при сдаче).
    rework_note = Column(Text, nullable=True)

    status = Column(
        SAEnum(TaskStatus, name="bot_task_status"),
        nullable=False,
        default=TaskStatus.in_progress,
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
    )

    manager = relationship("User", foreign_keys=[manager_id])
    executor = relationship("User", foreign_keys=[executor_id])
    proofs = relationship(
        "TaskProof",
        back_populates="task",
        cascade="all, delete-orphan",
    )


class TaskProof(Base):
    __tablename__ = "bot_task_proofs"

    id = uuid_pk()
    task_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bot_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    author_id = Column(
        UUID(as_uuid=True), ForeignKey("bot_users.id"), nullable=False
    )
    kind = Column(
        SAEnum(ProofKind, name="bot_proof_kind"),
        nullable=False,
        default=ProofKind.text,
    )
    text_content = Column(Text, nullable=True)
    telegram_file_id = Column(String, nullable=True)
    telegram_message_id = Column(BigInteger, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    task = relationship("Task", back_populates="proofs")
    author = relationship("User")


class TaskDraft(Base):
    """Черновик карточки до подтверждения руководителем."""

    __tablename__ = "bot_task_drafts"

    id = uuid_pk()
    manager_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bot_users.id"),
        nullable=False,
        index=True,
    )
    executor_id = Column(
        UUID(as_uuid=True), ForeignKey("bot_users.id"), nullable=True
    )
    executor_username = Column(String(255), nullable=True)
    team_chat_id = Column(
        UUID(as_uuid=True), ForeignKey("bot_team_chats.id"), nullable=True
    )

    title = Column(String(255), nullable=True)
    description = Column(Text, nullable=True)
    deadline = Column(DateTime(timezone=True), nullable=True)
    expected_result = Column(Text, nullable=True)

    source_chat_id = Column(BigInteger, nullable=True)
    source_message_id = Column(BigInteger, nullable=True)
    source_context = Column(Text, nullable=True)

    missing_fields = Column(JSONB, nullable=True)
    clarification_question = Column(Text, nullable=True)
    clarification_message_id = Column(BigInteger, nullable=True)
    status = Column(
        SAEnum(DraftStatus, name="bot_draft_status"),
        nullable=False,
        default=DraftStatus.needs_clarification,
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
    )

    manager = relationship("User", foreign_keys=[manager_id])
    executor = relationship("User", foreign_keys=[executor_id])


class PendingAction(Base):
    """Ожидание ответа на кнопку: переживает рестарт бота."""

    __tablename__ = "bot_pending_actions"

    id = uuid_pk()
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bot_users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bot_tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    action = Column(String(32), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class PendingContent(Base):
    """Контент сотрудника, ждущий выбора задачи (переживает рестарт бота)."""

    __tablename__ = "bot_pending_contents"

    id = uuid_pk()
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bot_users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action = Column(String(32), nullable=False)
    text = Column(Text, nullable=True)
    kind = Column(String(16), nullable=False, default=ProofKind.text.value)
    file_id = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class TelegramLinkCode(Base):
    """Одноразовый код привязки Telegram↔web (создаёт бот, гасит web)."""

    __tablename__ = "bot_telegram_link_codes"

    id = uuid_pk()
    code = Column(String(6), unique=True, nullable=False, index=True)
    telegram_id = Column(BigInteger, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
