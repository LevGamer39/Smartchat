"""FastAPI: JSON API и раздача многостраничного frontend."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import config
from app.database import create_tables
from app.routers import auth, data, personal, tasks

FRONTEND_DIR = os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../frontend")
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_tables()
    yield


app = FastAPI(title="SynQ API", lifespan=lifespan)

# CORS нужен только при отдельном origin фронта (Vite и т.п.); продовый
# домен берётся из APP_URL, локальные адреса нужны для разработки.
CORS_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:8000",
    "http://localhost:8080",
    "http://localhost:5173",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:8000",
    "http://127.0.0.1:8080",
    "http://127.0.0.1:5173",
]
if config.APP_URL:
    CORS_ORIGINS.append(config.APP_URL.rstrip("/"))

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


# ES-модули без версионирования в URL: браузер кэширует их жёстко и не видит
# обновление после деплоя. no-cache заставляет перепроверить файл.
@app.middleware("http")
async def no_cache_assets(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith(("/js/", "/css/", "/html/")) or path.endswith(".html"):
        response.headers["Cache-Control"] = "no-cache"
    return response


for folder in ("css", "js", "assets"):
    directory = os.path.join(FRONTEND_DIR, folder)
    if os.path.isdir(directory):
        app.mount(f"/{folder}", StaticFiles(directory=directory), name=folder)

app.include_router(auth.router)
app.include_router(tasks.router)
app.include_router(personal.router)
app.include_router(data.router)

# Маршруты страниц повторяют frontend_raw/vercel.json: чистые адреса
# раздают соответствующий html из frontend/.
PAGES = {
    name: f"html/{name}.html"
    for name in (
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
    )
}
PAGES.update(
    {
        "login": "html/auth/login.html",
        "register": "html/auth/register.html",
        "confirm-email": "html/auth/confirm-email.html",
        "reset-password": "html/auth/reset-password.html",
        "reset": "html/auth/reset.html",
    }
)
DETAIL_PAGES = {
    "team": "html/team/detail.html",
    "projects": "html/projects/detail.html",
    "task": "html/task/detail.html",
}
BOT_PAGES = {
    name: f"html/bot/{name}.html"
    for name in ("request", "voice", "ok", "remind", "delay", "submit")
}

ROOT_FILES = {
    "favicon.ico": "image/x-icon",
    "favicon.svg": "image/svg+xml",
    "favicon-96x96.png": "image/png",
    "apple-touch-icon.png": "image/png",
    "web-app-manifest-192x192.png": "image/png",
    "web-app-manifest-512x512.png": "image/png",
    "site.webmanifest": "application/manifest+json",
}


def serve_page(relative_path: str, status_code: int = status.HTTP_200_OK) -> FileResponse:
    target = os.path.join(FRONTEND_DIR, relative_path)
    if not os.path.isfile(target):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return FileResponse(target, status_code=status_code)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/")
def index() -> RedirectResponse:
    return RedirectResponse("/home", status_code=status.HTTP_302_FOUND)


@app.get("/bot/{name}")
def bot_page(name: str) -> FileResponse:
    target = BOT_PAGES.get(name)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return serve_page(target)


@app.get("/team/{team_id}")
def team_detail(team_id: str) -> FileResponse:
    return serve_page(DETAIL_PAGES["team"])


@app.get("/projects/{project_id}")
def project_detail(project_id: str) -> FileResponse:
    return serve_page(DETAIL_PAGES["projects"])


@app.get("/task/{task_id}")
def task_detail(task_id: str) -> FileResponse:
    return serve_page(DETAIL_PAGES["task"])


@app.get("/{page}")
def page(page: str) -> FileResponse:
    if page in ROOT_FILES:
        target = os.path.join(FRONTEND_DIR, page)
        if not os.path.isfile(target):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
        return FileResponse(target, media_type=ROOT_FILES[page])
    target = PAGES.get(page)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return serve_page(target)


@app.exception_handler(StarletteHTTPException)
async def http_exception(request: Request, exc: StarletteHTTPException):
    # API всегда отвечает JSON: SPA и тесты не разбирают HTML-страницу ошибки.
    if request.url.path.startswith("/api/"):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    if exc.status_code == status.HTTP_404_NOT_FOUND:
        not_found = os.path.join(FRONTEND_DIR, "html/404.html")
        if os.path.isfile(not_found):
            return FileResponse(not_found, status_code=status.HTTP_404_NOT_FOUND)
    return HTMLResponse(str(exc.detail), status_code=exc.status_code)
