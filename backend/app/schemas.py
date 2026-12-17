"""Pydantic-схемы входа/выхода API."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models import TaskStatus, UserRole

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
TIME_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"


class RegisterIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    login: str | None = Field(
        default=None, min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$"
    )
    email: str | None = Field(default=None, max_length=255, pattern=EMAIL_PATTERN)
    password: str = Field(min_length=8, max_length=72)
    first_name: str = Field(min_length=1, max_length=255)
    last_name: str = Field(min_length=1, max_length=255)
    role: UserRole = UserRole.employee

    @model_validator(mode="after")
    def require_identity(self):
        if not self.login and not self.email:
            raise ValueError("Укажите логин или почту")
        return self


class LoginIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    login: str | None = Field(default=None, min_length=1, max_length=255)
    email: str | None = Field(default=None, min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=72)

    @model_validator(mode="after")
    def require_identity(self):
        if not self.login and not self.email:
            raise ValueError("Укажите логин или почту")
        return self


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    login: str
    email: str | None = None
    telegram_id: int | None = None
    tg_username: str | None = None
    first_name: str
    last_name: str
    role: UserRole
    role_description: str | None = None
    work_start: str = "09:00"
    work_end: str = "18:00"
    aliases: list[str] = Field(default_factory=list)


class ProfileUpdateIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    first_name: str | None = Field(default=None, min_length=1, max_length=255)
    last_name: str | None = Field(default=None, max_length=255)
    role_description: str | None = Field(default=None, max_length=255)
    work_start: str | None = Field(default=None, pattern=TIME_PATTERN)
    work_end: str | None = Field(default=None, pattern=TIME_PATTERN)
    aliases: list[str] | None = Field(default=None, max_length=20)

    @field_validator("aliases")
    @classmethod
    def clean_aliases(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned: list[str] = []
        for alias in value:
            item = (alias or "").strip()[:255]
            if item and item not in cleaned:
                cleaned.append(item)
        return cleaned


class EmailChangeIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=255, pattern=EMAIL_PATTERN)


class PasswordForgotIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=255, pattern=EMAIL_PATTERN)


class ActionTokenIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    token: str = Field(min_length=1, max_length=4096)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=72)


class PasswordConfirmIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    token: str = Field(min_length=1, max_length=4096)
    new_password: str = Field(min_length=8, max_length=72)


class TelegramLinkIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    code: str = Field(pattern=r"^\d{6}$")


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class TaskCreateIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    employee_id: UUID | None = None
    project_id: UUID
    deadline: datetime | None = None
    expected_result: str | None = Field(default=None, max_length=2000)


class TaskStatusIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    status: TaskStatus | None = None
    comment: str | None = Field(default=None, max_length=2000)


class DeadlineRequestIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    deadline: datetime
    reason: str = Field(min_length=1, max_length=2000)


class DeadlineDecisionIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    approve: bool
    comment: str | None = Field(default=None, max_length=2000)


class PersonalNoteIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=255)
    remind_at: datetime | None = None
    done: bool = False


class PersonalNoteUpdateIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=255)
    remind_at: datetime | None = None
    done: bool | None = None
