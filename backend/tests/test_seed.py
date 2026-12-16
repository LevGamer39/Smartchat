"""Демо-данные из макета."""
from sqlalchemy import func, select

from app.models import Project, Task, TaskEvent, Team, User
from app.seed import seed_demo
from app.services import ui_status


def test_seed_creates_demo_dataset_once(db):
    assert seed_demo(db) is True
    db.commit()

    assert db.scalar(select(func.count()).select_from(User)) == 5
    assert db.scalar(select(func.count()).select_from(Team)) == 1
    assert db.scalar(select(func.count()).select_from(Project)) == 3
    assert db.scalar(select(func.count()).select_from(Task)) == 6

    tasks = {task.name: task for task in db.scalars(select(Task)).all()}
    assert ui_status(tasks["Подготовить смету"]) == "block"
    assert ui_status(tasks["Согласовать договор"]) == "review"
    assert ui_status(tasks["Отправить письмо клиенту"]) == "late"
    assert ui_status(tasks["Отправить макеты"]) == "work"
    assert tasks["Согласовать договор"].submitted_file == "Договор_Маяк_v2.pdf"
    assert tasks["Подготовить смету"].status_description == "Мария ждёт цены от поставщика"
    assert db.scalar(select(func.count()).select_from(TaskEvent)) >= 6

    # Повторный запуск на непустой базе ничего не добавляет.
    assert seed_demo(db) is False
    assert db.scalar(select(func.count()).select_from(Task)) == 6
