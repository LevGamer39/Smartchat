from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app import config
from app.models import TelegramLinkCode, User


def make_task(client, headers, project_id, employee_id=None, **overrides):
    payload = {
        "name": "Подготовить смету",
        "project_id": project_id,
        "employee_id": employee_id,
        "deadline": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        "expected_result": "PDF с итоговой суммой",
        **overrides,
    }
    response = client.post("/api/tasks", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_employee_scope_and_role_permissions(client, register, seed_org):
    manager = register(login="boss", role="manager")
    employee = register(
        login="emp", role="employee", first_name="Пётр", last_name="Иванов"
    )
    other = register(
        login="other", role="employee", first_name="Олег", last_name="Петров"
    )
    manager_headers = {"Authorization": f"Bearer {manager['access_token']}"}
    employee_headers = {"Authorization": f"Bearer {employee['access_token']}"}
    other_headers = {"Authorization": f"Bearer {other['access_token']}"}

    own = make_task(
        client,
        manager_headers,
        seed_org["project_id"],
        employee_id=employee["user"]["id"],
    )
    foreign = make_task(
        client,
        manager_headers,
        seed_org["project_id"],
        employee_id=seed_org["employee_id"],
    )

    bootstrap = client.get("/api/bootstrap", headers=employee_headers)
    assert bootstrap.status_code == 200
    data = bootstrap.json()
    assert [task["id"] for task in data["tasks"]] == [own["id"]]
    assert data["user"]["login"] == "emp"
    assert [member["full_name"] for member in data["team"]] == ["Пётр Иванов"]
    assert [project["id"] for project in data["projects"]] == [seed_org["project_id"]]

    manager_data = client.get("/api/bootstrap", headers=manager_headers).json()
    assert {own["id"], foreign["id"]} <= {task["id"] for task in manager_data["tasks"]}

    denied_create = client.post(
        "/api/tasks",
        headers=employee_headers,
        json={"name": "Нельзя", "project_id": seed_org["project_id"]},
    )
    assert denied_create.status_code == 403

    denied_other = client.post(
        f"/api/tasks/{foreign['id']}/status",
        headers=employee_headers,
        json={"status": "blocked"},
    )
    assert denied_other.status_code == 403

    blocked = client.post(
        f"/api/tasks/{own['id']}/status",
        headers=employee_headers,
        json={"status": "blocked", "comment": "Жду цены"},
    )
    assert blocked.status_code == 200
    assert blocked.json()["status"] == "block"
    assert blocked.json()["reason"] == "Жду цены"

    assert (
        client.post(
            f"/api/tasks/{own['id']}/status",
            headers=employee_headers,
            json={"status": "done"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/tasks/{own['id']}/status",
            headers=employee_headers,
            json={"status": "revision", "comment": "Нельзя"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/tasks/{foreign['id']}/status",
            headers=other_headers,
            json={"status": "blocked"},
        ).status_code
        == 403
    )


def test_result_submission_upload_and_download(
    client, register, seed_org, tmp_path, monkeypatch
):
    monkeypatch.setattr(config, "UPLOAD_DIR", str(tmp_path))
    manager = register(login="boss", role="manager")
    employee = register(login="emp", role="employee")
    other = register(login="other", role="employee")
    manager_headers = {"Authorization": f"Bearer {manager['access_token']}"}
    employee_headers = {"Authorization": f"Bearer {employee['access_token']}"}
    other_headers = {"Authorization": f"Bearer {other['access_token']}"}
    task = make_task(
        client,
        manager_headers,
        seed_org["project_id"],
        employee_id=employee["user"]["id"],
    )

    submitted = client.post(
        f"/api/tasks/{task['id']}/result",
        headers=employee_headers,
        data={"comment": "Готово", "link": "https://example.com/report"},
        files={"file": ("report.txt", b"hello", "text/plain")},
    )
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["status"] == "review"
    assert body["submitted_file"] == "report.txt"
    assert len(body["submissions"]) == 1
    submission = body["submissions"][0]
    assert submission["file_name"] == "report.txt"
    assert submission["comment"] == "Готово"
    assert submission["link"] == "https://example.com/report"
    assert submission["download_url"]

    downloaded = client.get(submission["download_url"], headers=employee_headers)
    assert downloaded.status_code == 200
    assert downloaded.content == b"hello"
    assert client.get(submission["download_url"], headers=manager_headers).status_code == 200
    assert client.get(submission["download_url"], headers=other_headers).status_code == 403

    after_review = client.post(
        f"/api/tasks/{task['id']}/result",
        headers=employee_headers,
        data={"comment": "Ещё раз"},
    )
    assert after_review.status_code == 409

    second_task = make_task(
        client,
        manager_headers,
        seed_org["project_id"],
        employee_id=employee["user"]["id"],
    )
    monkeypatch.setattr(config, "MAX_UPLOAD_BYTES", 4)
    too_large = client.post(
        f"/api/tasks/{second_task['id']}/result",
        headers=employee_headers,
        files={"file": ("big.txt", b"12345", "text/plain")},
    )
    assert too_large.status_code == 413
    assert not list(tmp_path.glob("*big*"))


def test_deadline_request_and_decision(client, register, seed_org):
    manager = register(login="boss", role="manager")
    employee = register(login="emp", role="employee")
    manager_headers = {"Authorization": f"Bearer {manager['access_token']}"}
    employee_headers = {"Authorization": f"Bearer {employee['access_token']}"}
    now = datetime.now(timezone.utc)
    task = make_task(
        client,
        manager_headers,
        seed_org["project_id"],
        employee_id=employee["user"]["id"],
        deadline=(now + timedelta(days=1)).isoformat(),
    )
    later = (now + timedelta(days=3)).isoformat()
    even_later = (now + timedelta(days=5)).isoformat()

    manager_request = client.post(
        f"/api/tasks/{task['id']}/deadline-request",
        headers=manager_headers,
        json={"deadline": later, "reason": "Нужно больше времени"},
    )
    assert manager_request.status_code == 403

    past = client.post(
        f"/api/tasks/{task['id']}/deadline-request",
        headers=employee_headers,
        json={"deadline": (now - timedelta(hours=1)).isoformat(), "reason": "Поздно"},
    )
    assert past.status_code == 409

    requested = client.post(
        f"/api/tasks/{task['id']}/deadline-request",
        headers=employee_headers,
        json={"deadline": later, "reason": "Ждём данные"},
    )
    assert requested.status_code == 200
    assert requested.json()["request_reason"] == "Ждём данные"
    assert requested.json()["requested_deadline"].startswith(later[:10])

    duplicate = client.post(
        f"/api/tasks/{task['id']}/deadline-request",
        headers=employee_headers,
        json={"deadline": even_later, "reason": "Ещё раз"},
    )
    assert duplicate.status_code == 409

    employee_decision = client.post(
        f"/api/tasks/{task['id']}/deadline-decision",
        headers=employee_headers,
        json={"approve": True},
    )
    assert employee_decision.status_code == 403

    rejected = client.post(
        f"/api/tasks/{task['id']}/deadline-decision",
        headers=manager_headers,
        json={"approve": False, "comment": "Успеем в срок"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["requested_deadline"] is None
    assert rejected.json()["deadline"].startswith(task["deadline"][:10])
    assert any("Перенос отклонён" in event["text"] for event in rejected.json()["events"])

    again = client.post(
        f"/api/tasks/{task['id']}/deadline-request",
        headers=employee_headers,
        json={"deadline": even_later, "reason": "Согласовали с клиентом"},
    )
    assert again.status_code == 200
    approved = client.post(
        f"/api/tasks/{task['id']}/deadline-decision",
        headers=manager_headers,
        json={"approve": True},
    )
    assert approved.status_code == 200
    assert approved.json()["requested_deadline"] is None
    assert approved.json()["deadline"].startswith(even_later[:10])
    assert any("Перенос согласован" in event["text"] for event in approved.json()["events"])


def test_personal_notes_are_private(client, register):
    first = register(login="first", role="employee")
    second = register(login="second", role="employee")
    first_headers = {"Authorization": f"Bearer {first['access_token']}"}
    second_headers = {"Authorization": f"Bearer {second['access_token']}"}
    remind_at = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

    created = client.post(
        "/api/personal",
        headers=first_headers,
        json={"title": "Проверить остатки", "remind_at": remind_at},
    )
    assert created.status_code == 201, created.text
    note = created.json()
    assert note["title"] == "Проверить остатки"
    assert note["done"] is False
    assert note["remind_at"]

    assert [item["id"] for item in client.get("/api/personal", headers=first_headers).json()] == [note["id"]]
    assert client.get("/api/personal", headers=second_headers).json() == []
    assert client.get("/api/bootstrap", headers=first_headers).json()["notes"][0]["id"] == note["id"]
    assert client.get("/api/bootstrap", headers=second_headers).json()["notes"] == []

    updated = client.patch(
        f"/api/personal/{note['id']}",
        headers=first_headers,
        json={"title": "Проверить остатки и цены", "done": True, "remind_at": None},
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "Проверить остатки и цены"
    assert updated.json()["done"] is True
    assert updated.json()["remind_at"] is None

    assert (
        client.patch(
            f"/api/personal/{note['id']}",
            headers=second_headers,
            json={"done": False},
        ).status_code
        == 404
    )
    assert client.delete(f"/api/personal/{note['id']}", headers=second_headers).status_code == 404
    assert client.delete(f"/api/personal/{note['id']}", headers=first_headers).status_code == 200
    assert client.get("/api/personal", headers=first_headers).json() == []
    assert (
        client.post(
            "/api/personal", headers=first_headers, json={"title": "   "}
        ).status_code
        == 422
    )


def test_email_registration_login_and_profile(client, register):
    created = client.post(
        "/api/auth/register",
        json={
            "email": " User@Example.com ",
            "password": "password123",
            "first_name": "Анна",
            "last_name": "Белова",
            "role": "employee",
        },
    )
    assert created.status_code == 201, created.text
    user = created.json()["user"]
    assert user["login"] == "user"
    assert user["email"] == "user@example.com"
    assert user["role_description"] == "Сотрудник"
    assert user["work_start"] == "09:00"
    assert user["work_end"] == "18:00"
    assert user["aliases"] == []

    duplicate = client.post(
        "/api/auth/register",
        json={
            "email": "user@example.com",
            "password": "password123",
            "first_name": "Другая",
            "last_name": "Анна",
        },
    )
    assert duplicate.status_code == 409

    by_email = client.post(
        "/api/auth/login",
        json={"email": "USER@example.com", "password": "password123"},
    )
    assert by_email.status_code == 200
    headers = {"Authorization": f"Bearer {by_email.json()['access_token']}"}

    updated = client.patch(
        "/api/auth/me",
        headers=headers,
        json={
            "first_name": "Анна",
            "last_name": "Белова",
            "role_description": "Дизайнер",
            "work_start": "10:00",
            "work_end": "19:00",
            "aliases": ["Аня", "Аня", " А. "],
        },
    )
    assert updated.status_code == 200, updated.text
    profile = updated.json()
    assert profile["role_description"] == "Дизайнер"
    assert profile["work_start"] == "10:00"
    assert profile["work_end"] == "19:00"
    assert profile["aliases"] == ["Аня", "А."]

    bootstrap_user = client.get("/api/bootstrap", headers=headers).json()["user"]
    assert bootstrap_user["aliases"] == ["Аня", "А."]
    assert bootstrap_user["work_start"] == "10:00"

    equal_hours = client.patch(
        "/api/auth/me",
        headers=headers,
        json={"work_start": "12:00", "work_end": "12:00"},
    )
    assert equal_hours.status_code == 422

    # Регистрация по логину без почты остаётся доступной.
    login_only = register(login="legacy", role="manager")
    assert login_only["user"]["email"] is None
    assert login_only["user"]["login"] == "legacy"


def test_forgot_password_and_telegram_unlink(client, register, db, monkeypatch):
    sent = []
    monkeypatch.setattr(
        "app.mail.send_email",
        lambda to, subject, body: sent.append({"to": to, "subject": subject, "body": body}),
    )
    user = register(login="boss", role="manager")
    headers = {"Authorization": f"Bearer {user['access_token']}"}

    email_request = client.post(
        "/api/auth/email/request", headers=headers, json={"email": "boss@example.com"}
    )
    assert email_request.status_code == 202
    token = sent[-1]["body"].split("/confirm-email?token=")[1].split()[0]
    assert client.post(
        "/api/auth/email/confirm", headers=headers, json={"token": token}
    ).status_code == 200

    unknown = client.post("/api/auth/password/forgot", json={"email": "none@example.com"})
    assert unknown.status_code == 202
    assert len(sent) == 1

    forgot = client.post(
        "/api/auth/password/forgot", json={"email": " BOSS@example.com "}
    )
    assert forgot.status_code == 202
    assert sent[-1]["to"] == "boss@example.com"
    reset_token = sent[-1]["body"].split("/reset-password?token=")[1].split()[0]
    confirm = client.post(
        "/api/auth/password/confirm",
        json={"token": reset_token, "new_password": "new-password-123"},
    )
    assert confirm.status_code == 200
    assert client.post(
        "/api/auth/login",
        json={"login": "boss", "password": "new-password-123"},
    ).status_code == 200

    now = datetime.now(timezone.utc)
    db.add(
        TelegramLinkCode(
            code="444444", telegram_id=44444, expires_at=now + timedelta(hours=1)
        )
    )
    db.commit()
    linked = client.post(
        "/api/auth/telegram/link", headers=headers, json={"code": "444444"}
    )
    assert linked.status_code == 200
    assert linked.json()["telegram_id"] == 44444
    unlinked = client.delete("/api/auth/telegram", headers=headers)
    assert unlinked.status_code == 200
    assert unlinked.json()["telegram_id"] is None
    assert client.delete("/api/auth/telegram", headers=headers).status_code == 400
    db.expire_all()
    assert db.scalar(select(User).where(User.login == "boss")).telegram_id is None
