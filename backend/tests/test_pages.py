"""Маршруты страниц и раздача frontend."""
from pathlib import Path

import pytest

HTML_DIR = Path(__file__).resolve().parents[2] / "frontend" / "html"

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
    "personal",
    "profile",
    "login",
    "register",
    "confirm-email",
    "reset-password",
    "reset",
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


def test_favicon_files_served(client):
    for path, content_type in (
        ("/favicon.ico", "image/x-icon"),
        ("/favicon.svg", "image/svg+xml"),
        ("/favicon-96x96.png", "image/png"),
        ("/apple-touch-icon.png", "image/png"),
        ("/web-app-manifest-192x192.png", "image/png"),
        ("/web-app-manifest-512x512.png", "image/png"),
        ("/site.webmanifest", "application/manifest+json"),
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["content-type"].startswith(content_type), path


def test_web_manifest_icons_exist(client):
    manifest = client.get("/site.webmanifest").json()
    for icon in manifest["icons"]:
        assert client.get(icon["src"]).status_code == 200, icon["src"]


def test_all_pages_include_favicon_links():
    html_files = sorted(HTML_DIR.rglob("*.html"))
    assert len(html_files) == 34
    for html_file in html_files:
        body = html_file.read_text(encoding="utf-8")
        for link in (
            'rel="icon" type="image/svg+xml" href="/favicon.svg"',
            'rel="shortcut icon" href="/favicon.ico"',
            'rel="apple-touch-icon"',
            'rel="manifest" href="/site.webmanifest"',
        ):
            assert link in body, html_file


def test_pages_include_theme_and_account_scripts(client):
    home = client.get("/home").text
    for needle in (
        "/js/theme.js",
        "/css/account.css",
        "/js/data.js",
        "/js/components.js",
        "/js/inbox.js",
        "/js/account.js",
        "/js/app.js",
        'id="app"',
        'id="popup"',
    ):
        assert needle in home, needle
    assert "/assets/settings.svg" not in home
    account = client.get("/js/account.js").text
    for needle in ('data-panel="alerts"', 'data-panel="account"'):
        assert needle in account, needle
    assert 'id="flyout"' in client.get("/js/components.js").text

    login = client.get("/login").text
    assert "/js/theme.js" in login
    assert "/css/account.css" in login
    assert "/js/account.js" not in login
    assert "/js/pages/auth.js" in login

    for page, script in (
        ("personal", "/js/pages/personal.js"),
        ("profile", "/js/pages/profile.js"),
        ("reset", "/js/pages/reset.js"),
    ):
        body = client.get(f"/{page}").text
        assert "/js/data.js" in body
        assert script in body


def test_unknown_page_serves_404_html(client):
    response = client.get("/nope")
    assert response.status_code == 404
    assert "text/html" in response.headers["content-type"]
    assert "Страница не найдена" in response.text


def test_unknown_api_returns_json_404(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}
