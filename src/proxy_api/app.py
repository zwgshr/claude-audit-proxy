from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .audit import AuditLogger
from .config import get_settings
from .proxy import ProxyService


def create_app(project_root: Path | None = None) -> Starlette:
    root = (project_root or Path.cwd()).resolve()
    settings = get_settings(root / "config.toml")
    audit_logger = AuditLogger(audit_file_path=settings.resolved_audit_file_path(root))
    proxy_service = ProxyService(settings=settings, audit_logger=audit_logger, project_root=str(root))

    @asynccontextmanager
    async def lifespan(app: Starlette):
        app.state.settings = settings
        app.state.proxy_service = proxy_service
        yield
        await proxy_service.close()

    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"ok": True})

    async def proxy_endpoint(request: Request) -> Response:
        return await request.app.state.proxy_service.handle(request)

    return Starlette(
        debug=False,
        lifespan=lifespan,
        routes=[
            Route("/healthz", healthz, methods=["GET"]),
            Route("/{path:path}", proxy_endpoint, methods=["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"]),
        ],
    )


app = create_app()
