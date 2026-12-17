"""Демо-данные из макета: создаются один раз, когда пользователей ещё нет."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    PersonalNote,
    Project,
    Task,
    TaskStatus,
    TaskSubmission,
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
DEMO_PASSWORD = "demo12345"


def seed_demo(db: Session) -> bool:
    """Наполняет пустую базу демо-командой и восемью поручениями.

    Возвращает ``False``, если в базе уже есть пользователи. У всех
    демо-учёток пароль ``demo12345`` (руководитель — ``alexander``).
    """
    if db.scalar(select(func.count()).select_from(User)):
        return False

    demo_hash = hash_password(DEMO_PASSWORD)

    team = Team(name="Команда")
    db.add(team)
    projects = {
        name: Project(name=name) for name in ("Север", "Маяк", "Гранит")
    }
    db.add_all(projects.values())

    employees: dict[str, User] = {}
    manager: User | None = None
    for login, first_name, last_name, role_description in PEOPLE:
        role = UserRole.manager if login == "alexander" else UserRole.employee
        employee = User(
            login=login,
            first_name=first_name,
            last_name=last_name,
            password_hash=demo_hash,
            role=role,
            role_description=role_description,
            team=team,
        )
        db.add(employee)
        employees[login] = employee
        if role == UserRole.manager:
            manager = employee
    db.flush()

    now = utcnow()

    def add_task(
        *,
        name: str,
        project: str,
        owner: str,
        author: User | None = None,
        deadline,
        status: TaskStatus,
        expected_result: str,
        description: str = "",
        status_description: str | None = None,
        submitted_result: str | None = None,
        submitted_file: str | None = None,
        submit: bool = False,
        events: list[str] = (),
    ) -> Task:
        task = Task(
            name=name,
            description=description or None,
            project_id=projects[project].id,
            employee_id=employees[owner].id,
            author_id=(author or manager).id,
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
        if submit and submitted_result:
            db.add(
                TaskSubmission(
                    task_id=task.id,
                    author_id=task.employee_id,
                    comment=submitted_result,
                    file_name=submitted_file,
                    stored_name=submitted_file,
                )
            )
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
        submit=True,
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

    db.add_all(
        [
            PersonalNote(
                user_id=manager.id,
                title="Позвонить клиенту по смету «Север»",
                done=False,
            ),
            PersonalNote(
                user_id=manager.id,
                title="Проверить отчёт «Гранит»",
                done=True,
            ),
        ]
    )

    return True
