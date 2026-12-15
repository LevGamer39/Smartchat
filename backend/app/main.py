import asyncio
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import config
from app.database import create_tables


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_tables()

app = FastAPI(title="SmartChat API", lifespan=lifespan)

current_dir = os.path.dirname(os.path.abspath(__file__))
frontend_path = os.path.abspath(os.path.join(current_dir, "../../frontend"))

if os.path.exists(frontend_path):
    app.mount("/static", StaticFiles(directory=frontend_path), name="static")

# Явный белый список: "*" вместе с allow_credentials=True браузеры не
# принимают, а прежний список литералов собирался, но никуда не передавался.
# Продовый адрес берётся из APP_URL в .env, поэтому смена домена не требует
# правки кода; локальные адреса нужны для разработки без домена.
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
# обновление после деплоя, пока не снесёт кэш вручную. no-cache заставляет
# перепроверить файл, ETag Starlette всё равно отвечает 304 на неизменный.
@app.middleware("http")
async def no_cache_js(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path.startswith(("/js/", "/css/", "/html/", "/static/")) or path.endswith(".html") or path == "/":
        response.headers["Cache-Control"] = "no-cache"
    return response

def serve(relative_path: str) -> FileResponse:
    """Отдаёт страницу из frontend/.

    Приложение — одна оболочка `index.html`, остальные экраны живут в хеше
    (`#/home`, `#/diary`). Поэтому старые адреса (`/login`, `/dashboard`,
    `/teacher/*` и т.п.) отдают оболочку: она сама решает, куда перейти.
    Прямой 404 остался бы только для отсутствующего `index.html`.
    """
    target = os.path.join(frontend_path, relative_path)
    if not os.path.isfile(target):
        target = os.path.join(frontend_path, "index.html")
    if not os.path.isfile(target):
        raise HTTPException(status_code=404, detail="Frontend is not built")
    return FileResponse(target)


# Публичные страницы
@app.get("/")
async def index():
    return serve("index.html")

@app.get("/health")
def health():
    return {"status": "ok"}

# SPA fallback: чистые URL экранов (/diary, /grades/...) отдают оболочку,
# а не 404. API и статика обрабатываются раньше (роутеры и Mount ниже).
@app.get("/{full_path:path}")
async def spa_fallback(full_path: str, request: Request):
    if full_path.startswith(("api/", "static/", "js/", "css/", "html/")):
        # Статика до Mount не доходит (Mount ниже по порядку) — отдаём файл сами.
        target = os.path.join(frontend_path, full_path)
        if os.path.isfile(target):
            return FileResponse(target)
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    # Файлы в корне frontend (favicon, manifest, robots) — тоже статика.
    target = os.path.join(frontend_path, full_path)
    if os.path.isfile(target):
        return FileResponse(target)
    return serve("index.html")

@app.exception_handler(404)
async def page_not_found(request: Request, exc: Exception):
    # API всегда отвечает JSON: бот и SPA не умеют разбирать HTML-страницу
    # ошибки, а глобальный 404-хендлер раньше подменял detail на HTML.
    if request.url.path.startswith("/api/"):
        detail = getattr(exc, "detail", "Not found")
        return JSONResponse(status_code=404, content={"detail": detail})

    path_404 = os.path.join(frontend_path, "404.html")
    if os.path.exists(path_404):
        return FileResponse(path_404, status_code=404)
    return HTMLResponse("<h1>404</h1>", status_code=404)


# SPA: css/, js/, html/ лежат рядом с index.html и запрашиваются с корня.
# Монтируется последним: иначе Mount("/") перехватил бы страницы и /health.
if os.path.exists(frontend_path):
    app.mount(
        "/",
        StaticFiles(directory=frontend_path, html=True),
        name="frontend",
    )
