"""ORM-модели домена бота.

Таблицы и enum'ы имеют префикс ``bot_``, чтобы выделить схему бота в общей БД.
"""
from __future__ import annotations

import enum
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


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

    id = Column(Integer, primary_key=True)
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

    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, unique=True, nullable=False, index=True)
    title = Column(String(255), nullable=True)
    manager_id = Column(ForeignKey("bot_users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    manager = relationship("User")


class Task(Base):
    __tablename__ = "bot_tasks"

    id = Column(Integer, primary_key=True)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)

    manager_id = Column(ForeignKey("bot_users.id"), nullable=False)
    executor_id = Column(ForeignKey("bot_users.id"), nullable=False)
    team_chat_id = Column(ForeignKey("bot_team_chats.id"), nullable=True)

    source_chat_id = Column(BigInteger, nullable=True)
    source_message_id = Column(BigInteger, nullable=True)
    source_context = Column(Text, nullable=True)

    deadline = Column(DateTime(timezone=True), nullable=False)
    expected_result = Column(Text, nullable=False)
    submitted_result = Column(Text, nullable=True)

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

    id = Column(Integer, primary_key=True)
    task_id = Column(
        ForeignKey("bot_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    author_id = Column(ForeignKey("bot_users.id"), nullable=False)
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

    id = Column(Integer, primary_key=True)
    manager_id = Column(ForeignKey("bot_users.id"), nullable=False, index=True)
    executor_id = Column(ForeignKey("bot_users.id"), nullable=True)
    executor_username = Column(String(255), nullable=True)
    team_chat_id = Column(ForeignKey("bot_team_chats.id"), nullable=True)

    title = Column(String(255), nullable=True)
    description = Column(Text, nullable=True)
    deadline = Column(DateTime(timezone=True), nullable=True)
    expected_result = Column(Text, nullable=True)

    source_chat_id = Column(BigInteger, nullable=True)
    source_message_id = Column(BigInteger, nullable=True)
    source_context = Column(Text, nullable=True)

    missing_fields = Column(JSON, nullable=True)
    clarification_question = Column(Text, nullable=True)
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


class PersonalPromise(Base):
    __tablename__ = "bot_personal_promises"

    id = Column(Integer, primary_key=True)
    manager_id = Column(ForeignKey("bot_users.id"), nullable=False)
    text = Column(Text, nullable=False)
    deadline = Column(DateTime(timezone=True), nullable=True)
    source_chat_id = Column(BigInteger, nullable=True)
    source_message_id = Column(BigInteger, nullable=True)
    source_context = Column(Text, nullable=True)
    status = Column(String(32), nullable=False, default="open")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    manager = relationship("User")
