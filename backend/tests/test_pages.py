"""Маршруты страниц и раздача frontend."""
import pytest

PAGES = [
    "home",
    "tasks",
    "empty",
    "error",
    "search",
    "mine",
    "review",
    "team",
    "projects",
    "choose",
    "settings",
    "new",
    "clarify",
    "revision",
    "document",
    "demo",
    "morning",
    "login",
    "register",
    "confirm-email",
    "reset-password",
]


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_root_redirects_to_home(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/home"


@pytest.mark.parametrize("page", PAGES)
def test_page_routes_serve_html(client, page):
    response = client.get(f"/{page}")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


@pytest.mark.parametrize("path", ["/task/abc", "/team/abc", "/projects/abc", "/bot/voice"])
def test_detail_and_bot_pages(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


def test_static_assets(client):
    for path in (
        "/css/style.css",
        "/css/account.css",
        "/js/theme.js",
        "/js/data.js",
        "/js/inbox.js",
        "/js/account.js",
        "/assets/settings.svg",
    ):
        assert client.get(path).status_code == 200, path


def test_pages_include_theme_and_account_scripts(client):
    home = client.get("/home").text
    for needle in (
        "/js/theme.js",
        "/css/account.css",
        "/js/inbox.js",
        "/js/account.js",
        "/js/app.js",
        'data-panel="alerts"',
        'data-panel="account"',
        'id="flyout"',
    ):
        assert needle in home, needle
    assert "/assets/settings.svg" not in home

    login = client.get("/login").text
    assert "/js/theme.js" in login
    assert "/css/account.css" in login
    assert "/js/account.js" not in login


def test_unknown_page_serves_404_html(client):
    response = client.get("/nope")
    assert response.status_code == 404
    assert "text/html" in response.headers["content-type"]
    assert "Страница не найдена" in response.text


def test_unknown_api_returns_json_404(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}
