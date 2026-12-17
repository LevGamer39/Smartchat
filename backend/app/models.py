"""ORM-модели web-части SmartChat.

Идентификаторы — UUIDv7: колонка получает ``DEFAULT uuidv7()`` в PostgreSQL,
а ORM-объект — id ещё до flush через ``default=uuid.uuid7``.
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UserRole(str, enum.Enum):
    manager = "manager"
    employee = "employee"


class TaskStatus(str, enum.Enum):
    in_progress = "in_progress"
    blocked = "blocked"
    pending_acceptance = "pending_acceptance"
    revision = "revision"
    done = "done"


class TaskPriority(str, enum.Enum):
    low = "low"
    medium = "medium"
    high = "high"


def uuid_pk() -> Column:
    return Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid7,
        server_default=text("uuidv7()"),
    )


class User(Base):
    __tablename__ = "users"

    id = uuid_pk()
    login = Column(String(255), unique=True, nullable=False, index=True)
    email = Column(String(255), unique=True, nullable=True)
    tg_username = Column(String(255), unique=True, nullable=True)
    telegram_id = Column(BigInteger, unique=True, nullable=True, index=True)
    first_name = Column(String(255), nullable=False)
    last_name = Column(String(255), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(
        SAEnum(UserRole, name="user_role"),
        nullable=False,
        default=UserRole.employee,
    )
    team_id = Column(
        UUID(as_uuid=True), ForeignKey("teams.id", ondelete="SET NULL"), nullable=True
    )
    role_description = Column(String(255), nullable=True, default="Сотрудник")
    work_start = Column(String(5), nullable=False, default="09:00", server_default="09:00")
    work_end = Column(String(5), nullable=False, default="18:00", server_default="18:00")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    team = relationship("Team", back_populates="members")
    aliases = relationship("UserAlias", back_populates="user", cascade="all, delete-orphan")

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


class TelegramLinkCode(Base):
    """Одноразовый код привязки Telegram, который создаёт бот."""

    __tablename__ = "bot_telegram_link_codes"

    id = uuid_pk()
    code = Column(String(6), unique=True, nullable=False, index=True)
    telegram_id = Column(BigInteger, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class UserAlias(Base):
    __tablename__ = "user_aliases"

    id = uuid_pk()
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    alias = Column(String(255), nullable=False)

    user = relationship("User", back_populates="aliases")


class Team(Base):
    __tablename__ = "teams"

    id = uuid_pk()
    name = Column(String(255), unique=True, nullable=False)

    members = relationship("User", back_populates="team")


class Project(Base):
    __tablename__ = "projects"

    id = uuid_pk()
    name = Column(String(255), unique=True, nullable=False)

    tasks = relationship("Task", back_populates="project")


class Task(Base):
    __tablename__ = "tasks"

    id = uuid_pk()
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    author_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    employee_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    project_id = Column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    deadline = Column(DateTime(timezone=True), nullable=True)
    status = Column(
        SAEnum(TaskStatus, name="task_status"),
        nullable=False,
        default=TaskStatus.in_progress,
    )
    status_description = Column(Text, nullable=True)  # причина препятствия
    revision_comment = Column(Text, nullable=True)  # правка при возврате
    expected_result = Column(Text, nullable=True)
    submitted_result = Column(Text, nullable=True)
    submitted_file = Column(String(255), nullable=True)
    requested_deadline = Column(DateTime(timezone=True), nullable=True)
    request_reason = Column(Text, nullable=True)
    priority = Column(
        SAEnum(TaskPriority, name="task_priority"),
        nullable=False,
        default=TaskPriority.low,
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    project = relationship("Project", back_populates="tasks")
    employee = relationship("User", foreign_keys=[employee_id])
    author = relationship("User", foreign_keys=[author_id])
    events = relationship(
        "TaskEvent",
        back_populates="task",
        cascade="all, delete-orphan",
        order_by="TaskEvent.created_at",
    )
    submissions = relationship(
        "TaskSubmission",
        back_populates="task",
        cascade="all, delete-orphan",
        order_by="TaskSubmission.created_at",
    )


class TaskSubmission(Base):
    """Сданный сотрудником результат: комментарий, ссылка и/или файл."""

    __tablename__ = "task_submissions"

    id = uuid_pk()
    task_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    author_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    comment = Column(Text, nullable=True)
    link = Column(Text, nullable=True)
    file_name = Column(String(255), nullable=True)
    stored_name = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    task = relationship("Task", back_populates="submissions")
    author = relationship("User")


class PersonalNote(Base):
    """Личное напоминание сотрудника: видно только владельцу."""

    __tablename__ = "personal_notes"

    id = uuid_pk()
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = Column(String(255), nullable=False)
    remind_at = Column(DateTime(timezone=True), nullable=True)
    done = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class TaskEvent(Base):
    """Строка истории поручения: создание, смена статуса, комментарий."""

    __tablename__ = "task_events"

    id = uuid_pk()
    task_id = Column(
        UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    author_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    text = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    task = relationship("Task", back_populates="events")
    author = relationship("User")
