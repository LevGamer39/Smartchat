"""Демо-данные из макета: создаются один раз, когда пользователей ещё нет."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Project,
    Task,
    TaskStatus,
    Team,
    User,
    UserRole,
    utcnow,
)
from app.security import hash_password
from app.services import record_event

PEOPLE = [
    ("maria", "Мария", "Орлова", "Сметы и закупки"),
    ("ilya", "Илья", "Волков", "Договоры"),
    ("anna", "Анна", "Белова", "Планирование"),
    ("alexey", "Алексей", "Смирнов", "Клиенты"),
    ("alexander", "Александр", "К.", "Руководитель"),
]


def seed_demo(db: Session) -> bool:
    """Наполняет пустую базу демо-командой и шестью поручениями.

    Возвращает ``False``, если в базе уже есть пользователи. Пароли
    демо-сотрудников — случайный хеш: войти под ними нельзя, учётная
    запись руководителя создаётся регистрацией.
    """
    if db.scalar(select(func.count()).select_from(User)):
        return False

    unusable_hash = hash_password(uuid.uuid4().hex)

    team = Team(name="Команда")
    db.add(team)
    projects = {
        name: Project(name=name) for name in ("Север", "Маяк", "Гранит")
    }
    db.add_all(projects.values())

    employees: dict[str, User] = {}
    for login, first_name, last_name, role_description in PEOPLE:
        employee = User(
            login=login,
            first_name=first_name,
            last_name=last_name,
            password_hash=unusable_hash,
            role=UserRole.employee,
            role_description=role_description,
            team=team,
        )
        db.add(employee)
        employees[login] = employee
    db.flush()

    now = utcnow()

    def add_task(
        *,
        name: str,
        project: str,
        owner: str,
        deadline,
        status: TaskStatus,
        expected_result: str,
        description: str = "",
        status_description: str | None = None,
        submitted_result: str | None = None,
        submitted_file: str | None = None,
        events: list[str] = (),
    ) -> Task:
        task = Task(
            name=name,
            description=description or None,
            project_id=projects[project].id,
            employee_id=employees[owner].id,
            deadline=deadline,
            status=status,
            status_description=status_description,
            expected_result=expected_result,
            submitted_result=submitted_result,
            submitted_file=submitted_file,
        )
        db.add(task)
        db.flush()
        for text in ("Поручение создано", *events):
            record_event(db, task, text)
        db.flush()
        return task

    add_task(
        name="Подготовить смету",
        project="Север",
        owner="maria",
        deadline=now + timedelta(hours=3),
        status=TaskStatus.blocked,
        description="Смета на поставку по ноябрьскому тарифу.",
        expected_result="PDF с итоговой суммой",
        status_description="Мария ждёт цены от поставщика",
        events=[
            "Голосовое Марии: «Поставщик ещё не прислал цены. Можно взять тариф за ноябрь?»",
            "Ассистент отметил препятствие",
        ],
    )
    add_task(
        name="Согласовать договор",
        project="Маяк",
        owner="ilya",
        deadline=now + timedelta(hours=6),
        status=TaskStatus.pending_acceptance,
        description="Согласовать договор поставки с «Маяком».",
        expected_result="Договор с согласованным сроком оплаты и графиком поставок",
        status_description=None,
        submitted_result="Срок оплаты изменился с 10 до 15 дней.",
        submitted_file="Договор_Маяк_v2.pdf",
        events=["Илья отправил результат: «Исправил пункт 4.2 и приложил график поставок»"],
    )
    add_task(
        name="Отправить письмо клиенту",
        project="Маяк",
        owner="alexey",
        deadline=now - timedelta(hours=3),
        status=TaskStatus.in_progress,
        description="Письмо клиенту с итогами встречи.",
        expected_result="Письмо отправлено клиенту",
        events=["Срок вышел, статуса нет"],
    )
    add_task(
        name="Отправить макеты",
        project="Гранит",
        owner="maria",
        deadline=now + timedelta(days=1, hours=1),
        status=TaskStatus.in_progress,
        description="Макеты лендинга для «Гранита».",
        expected_result="Ссылка на макеты",
    )
    add_task(
        name="Обновить план запуска",
        project="Север",
        owner="anna",
        deadline=now + timedelta(days=1),
        status=TaskStatus.in_progress,
        description="План запуска с учётом сдачи сметы.",
        expected_result="Обновлённый план запуска",
    )
    add_task(
        name="Собрать вопросы команды",
        project="Север",
        owner="alexey",
        deadline=now + timedelta(hours=20),
        status=TaskStatus.in_progress,
        description="Вопросы команды к следующему этапу.",
        expected_result="Список вопросов команды",
    )
    return True
