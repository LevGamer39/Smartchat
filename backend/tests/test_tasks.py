from datetime import datetime, timedelta, timezone
import uuid

from app.models import Task, TaskStatus


def create_task(client, headers, org, **overrides):
    payload = {
        "name": "Подготовить смету",
        "description": "Смета на поставку",
        "employee_id": org["employee_id"],
        "project_id": org["project_id"],
        "deadline": (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat(),
        "expected_result": "PDF с итоговой суммой",
        **overrides,
    }
    response = client.post("/api/tasks", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_create_task_requires_auth(client, seed_org):
    response = client.post(
        "/api/tasks",
        json={
            "name": "Без токена",
            "project_id": seed_org["project_id"],
        },
    )
    assert response.status_code == 401


def test_create_task_returns_ui_shape(client, auth_headers, seed_org):
    headers = auth_headers()
    task = create_task(client, headers, seed_org)

    assert task["title"] == "Подготовить смету"
    assert task["project"] == "Север"
    assert task["owner"] == "Мария Орлова"
    assert task["status"] == "work"
    assert task["expected_result"] == "PDF с итоговой суммой"
    assert task["events"][0]["text"] == "Поручение создано"
    assert len(task["events"]) == 1


def test_create_task_unknown_refs(client, auth_headers, seed_org):
    headers = auth_headers()
    unknown = "00000000-0000-0000-0000-000000000000"
    assert (
        client.post(
            "/api/tasks",
            json={"name": "x", "project_id": unknown},
            headers=headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/tasks",
            json={
                "name": "x",
                "project_id": seed_org["project_id"],
                "employee_id": unknown,
            },
            headers=headers,
        ).status_code
        == 404
    )


def test_create_task_validation(client, auth_headers, seed_org):
    headers = auth_headers()
    response = client.post(
        "/api/tasks", json={"name": "   ", "project_id": seed_org["project_id"]}, headers=headers
    )
    assert response.status_code == 422


def set_status(client, headers, task_id, **payload):
    return client.post(f"/api/tasks/{task_id}/status", json=payload, headers=headers)


def test_accept_flow_and_illegal_transitions(client, auth_headers, seed_org):
    headers = auth_headers()
    task = create_task(client, headers, seed_org)

    submitted = set_status(client, headers, task["id"], status="pending_acceptance")
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "review"

    accepted = set_status(client, headers, task["id"], status="done")
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "done"

    # Закрытое поручение не переоткрывается.
    reopened = set_status(client, headers, task["id"], status="in_progress")
    assert reopened.status_code == 409
    assert "Нельзя перейти" in reopened.json()["detail"]


def test_revision_and_clarify(client, auth_headers, seed_org, db):
    headers = auth_headers()
    task = create_task(client, headers, seed_org)
    assert set_status(client, headers, task["id"], status="pending_acceptance").status_code == 200

    revision = set_status(
        client,
        headers,
        task["id"],
        status="revision",
        comment="Верни срок оплаты в 10 дней",
    )
    assert revision.status_code == 200
    assert revision.json()["status"] == "revision"
    assert revision.json()["comment"] == "Верни срок оплаты в 10 дней"
    assert revision.json()["events"][-1]["text"] == "Верни срок оплаты в 10 дней"

    # После доработки исполнитель возвращает результат на приёмку.
    assert set_status(client, headers, task["id"], status="pending_acceptance").status_code == 200

    clarified = set_status(client, headers, task["id"], comment="Во сколько подтвердят цены?")
    assert clarified.status_code == 200
    assert clarified.json()["status"] == "review"
    assert clarified.json()["events"][-1]["text"] == "Во сколько подтвердят цены?"

    stored = db.get(Task, uuid.UUID(task["id"]))
    assert stored.revision_comment == "Верни срок оплаты в 10 дней"
    assert stored.status == TaskStatus.pending_acceptance


def test_blocked_flow(client, auth_headers, seed_org):
    headers = auth_headers()
    task = create_task(client, headers, seed_org)

    blocked = set_status(client, headers, task["id"], status="blocked")
    assert blocked.status_code == 200
    assert blocked.json()["status"] == "block"
    assert len(blocked.json()["events"]) == 2

    approved = set_status(client, headers, task["id"], status="in_progress")
    assert approved.status_code == 200
    assert approved.json()["status"] == "work"


def test_status_needs_status_or_comment(client, auth_headers, seed_org):
    headers = auth_headers()
    task = create_task(client, headers, seed_org)
    assert set_status(client, headers, task["id"]).status_code == 409


def test_status_unknown_task(client, auth_headers):
    headers = auth_headers()
    response = set_status(
        client,
        headers,
        "00000000-0000-0000-0000-000000000000",
        status="done",
    )
    assert response.status_code == 404


def test_overdue_is_derived_from_deadline(client, auth_headers, seed_org):
    headers = auth_headers()
    task = create_task(
        client,
        headers,
        seed_org,
        deadline=(datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
    )
    assert task["status"] == "late"

    # У блокера свой сигнал: дедлайн его не перекрывает.
    blocked = set_status(client, headers, task["id"], status="blocked")
    assert blocked.json()["status"] == "block"


def test_bootstrap_returns_everything_for_ui(client, auth_headers, seed_org):
    headers = auth_headers(login="boss", first_name="Иван", last_name="Петров")
    create_task(client, headers, seed_org)

    response = client.get("/api/bootstrap", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["user"]["login"] == "boss"
    assert data["user"]["full_name"] == "Иван Петров"
    assert [project["name"] for project in data["projects"]] == ["Север"]
    assert any(member["full_name"] == "Мария Орлова" for member in data["team"])
    assert len(data["tasks"]) == 1
    assert data["tasks"][0]["owner"] == "Мария Орлова"
    assert data["tasks"][0]["project"] == "Север"
    assert data["updated_at"]

    assert client.get("/api/bootstrap").status_code == 401
