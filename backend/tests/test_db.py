"""UUIDv7 первичные ключи и поведение PostgreSQL-схемы."""
import uuid

from sqlalchemy import select, text

from app.models import Task, TaskEvent, User
from app.services import create_task


def test_orm_ids_are_uuidv7(db):
    from app.models import Project

    project = Project(name="Север")
    db.add(project)
    db.commit()
    assert isinstance(project.id, uuid.UUID)
    assert project.id.version == 7


def test_column_default_is_uuidv7_in_database(db):
    default = db.execute(
        text(
            "SELECT column_default FROM information_schema.columns "
            "WHERE table_name = 'tasks' AND column_name = 'id'"
        )
    ).scalar()
    assert default == "uuidv7()"


def test_raw_insert_uses_server_default(db):
    row = db.execute(
        text(
            "INSERT INTO projects (name) VALUES ('Маяк') RETURNING id"
        )
    ).first()
    db.commit()
    assert isinstance(row[0], uuid.UUID)
    assert row[0].version == 7


def test_ids_sort_in_creation_order(db):
    from app.models import Project

    ids = []
    for name in ("Север", "Маяк", "Гранит"):
        project = Project(name=name)
        db.add(project)
        db.flush()
        ids.append(project.id)
    db.commit()
    assert ids == sorted(ids)


def test_events_cascade_with_task(db):
    from app.models import Project

    project = Project(name="Север")
    db.add(project)
    db.flush()
    task = create_task(db, name="Смета", project_id=project.id, author=None)
    db.commit()
    event_ids = [event.id for event in task.events]
    assert event_ids

    db.delete(task)
    db.commit()
    assert db.scalars(select(TaskEvent).where(TaskEvent.id.in_(event_ids))).all() == []


def test_migrate_schema_restores_telegram_id(db):
    from app.database import migrate_schema

    db.execute(text("ALTER TABLE users DROP COLUMN IF EXISTS telegram_id"))
    db.commit()
    migrate_schema()
    migrate_schema()

    column = db.execute(
        text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_name = 'users' AND column_name = 'telegram_id'"
        )
    ).scalar()
    index = db.execute(
        text(
            "SELECT 1 FROM pg_indexes "
            "WHERE tablename = 'users' AND indexname = 'ix_users_telegram_id'"
        )
    ).scalar()
    assert column == 1
    assert index == 1


def test_user_full_name(db):
    user = User(
        login="x",
        first_name="Илья",
        last_name="Волков",
        password_hash="h",
        role="employee",
    )
    db.add(user)
    db.commit()
    assert user.full_name == "Илья Волков"
