"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from .backends import BackendError, DhcpBackend, create_backend
from .bootstrap import ensure_default_admin
from .config import AppSettings
from .database import Base, ensure_schema_upgrades, make_engine, make_session_factory
from .i18n import tr
from .models import User  # noqa: F401 - imported for table metadata
from .routers import auth, changes, home, networks, records, users
from .routers import settings as settings_routes
from .services.pending import PendingStore
from .services.status import StatusCache
from .services.throttle import LoginThrottle
from .templating import render

logger = logging.getLogger(__name__)


def create_app(
    app_settings: AppSettings | None = None,
    *,
    backend: DhcpBackend | None = None,
) -> FastAPI:
    settings = app_settings or AppSettings.from_env()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.pending_dir.mkdir(parents=True, exist_ok=True)

    engine = make_engine(settings.database_path)
    session_factory = make_session_factory(engine)
    if backend is None:
        backend = create_backend(settings.backend_id)
    status_cache = StatusCache(backend)
    pending_store = PendingStore(settings.pending_dir)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        Base.metadata.create_all(bind=engine)
        ensure_schema_upgrades(engine)
        temporary_password = ensure_default_admin(session_factory, settings)
        if temporary_password:
            logger.warning(
                "Первый запуск: создан администратор Admin. "
                "Временный пароль находится в %s",
                settings.initial_password_file,
            )
        await_ = status_cache.get(force=True)
        if await_ and await_.error:
            logger.warning("Проверка DHCP backend: %s", await_.error)
        elif await_ and await_.probe is not None:
            logger.info("DHCP backend: %s", await_.probe.detail)
        yield

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.backend = backend
    app.state.status_cache = status_cache
    app.state.pending_store = pending_store
    app.state.login_throttle = LoginThrottle()

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        session_cookie=settings.session_cookie,
        same_site="lax",
        https_only=settings.cookie_secure,
        max_age=settings.session_timeout_seconds,
    )

    static_dir = Path(__file__).resolve().parent / "static"
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    app.include_router(auth.router)
    app.include_router(home.router)
    app.include_router(users.router)
    app.include_router(records.router)
    app.include_router(settings_routes.router)
    app.include_router(networks.router)
    app.include_router(changes.router)

    @app.exception_handler(BackendError)
    async def backend_error_handler(request: Request, exc: BackendError):
        user = getattr(request.state, "current_user", None)
        return render(
            request,
            "error.html",
            user=user,
            title=tr(request, "Ошибка DHCP-сервера"),
            message=tr(request, str(exc)),
            status_code=503,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException):
        # Authentication and forced-password-change dependencies raise 303
        # exceptions with a Location header. Preserve those redirects.
        headers = exc.headers or {}
        if "Location" in headers:
            return RedirectResponse(headers["Location"], status_code=exc.status_code)
        titles = {
            400: "Некорректный запрос",
            403: "Доступ запрещён",
            404: "Страница не найдена",
            405: "Действие не поддерживается",
            413: "Слишком большой запрос",
        }
        message = str(exc.detail)
        if exc.status_code == 404 and message == "Not Found":
            message = "Запрошенная страница или объект не найдены."
        elif exc.status_code == 405 and message == "Method Not Allowed":
            message = "Этот адрес не принимает такой тип запроса."
        message = tr(request, message)
        user = getattr(request.state, "current_user", None)
        return render(
            request,
            "error.html",
            user=user,
            title=tr(request, titles.get(exc.status_code, "Ошибка запроса")),
            message=message,
            status_code=exc.status_code,
        )

    return app
