"""Aplicação FastAPI: API REST + front-end estático, servidos apenas localmente."""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import TOOL_NAME, __version__
from .api import routes_cases, routes_events, routes_export, routes_links
from .config import FRONTEND_DIR, Settings, get_settings
from .core.jobs import JobManager
from .database import Database, NotFound

log = logging.getLogger("chronoforense")

# Leaflet (opcional, carregado só quando o perito pede o mapa online) e tiles do OpenStreetMap.
CSP = (
    "default-src 'self'; script-src 'self' https://unpkg.com; style-src 'self' https://unpkg.com; "
    "img-src 'self' data: blob: https://tile.openstreetmap.org; connect-src 'self'; font-src 'self'; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)
LOCAL_HOSTS = ["127.0.0.1", "localhost", "[::1]"]


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def create_app(settings: Settings | None = None, allowed_hosts: Sequence[str] | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.ensure_dirs()
    jobs = JobManager()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        jobs.shutdown()

    app = FastAPI(
        title=TOOL_NAME,
        version=__version__,
        description="Linha do tempo forense unificada de múltiplos dispositivos.",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = Database(settings.db_path)
    app.state.jobs = jobs

    # Protege contra DNS rebinding: só atende requisições endereçadas ao próprio computador.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts or LOCAL_HOSTS))

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        if not request.url.path.startswith("/api/docs"):
            response.headers.setdefault("Content-Security-Policy", CSP)
        return response

    @app.exception_handler(NotFound)
    async def not_found(_: Request, exc: NotFound) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(ValueError)
    async def bad_value(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.get("/api/health", tags=["sistema"])
    def health() -> dict[str, str]:
        return {"status": "ok", "tool": TOOL_NAME, "version": __version__}

    for module in (routes_cases, routes_events, routes_links, routes_export):
        app.include_router(module.router)

    if FRONTEND_DIR.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
    return app


def run(host: str | None = None, port: int | None = None, open_browser: bool = False) -> None:
    import uvicorn

    settings = get_settings()
    host = host or settings.host
    port = port or settings.port
    if not is_loopback(host):
        log.warning("Servidor exposto em %s: o ChronoForense foi projetado para uso local (127.0.0.1).", host)
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}/"
    print(f"{TOOL_NAME} {__version__} em {url}  (Ctrl+C para encerrar)")
    if open_browser:
        import threading
        import webbrowser

        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    hosts = LOCAL_HOSTS if is_loopback(host) else ["*"]
    uvicorn.run(create_app(settings, hosts), host=host, port=port, log_level="info")
