from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import time
from uuid import uuid4

import httpx
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse

from .audit import AuditLogger
from .body_capture import StreamBodyWriter, capture_body
from .config import Settings
from .models import AuditEvent, BodyRecord

HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}
SENSITIVE_HEADERS = frozenset({"authorization", "cookie", "set-cookie", "x-api-key"})


@dataclass(slots=True)
class AuditContext:
    request_id: str
    started_at: str
    started_perf: float
    method: str
    path: str
    query_string: str
    upstream_url: str
    client_ip: str | None
    request_headers: dict[str, str]
    request_body: BodyRecord | None


class ProxyService:
    def __init__(self, *, settings: Settings, audit_logger: AuditLogger, project_root: Path) -> None:
        self.settings = settings
        self.audit_logger = audit_logger
        self.project_root = project_root
        self.audit_body_dir = settings.resolved_audit_body_dir(project_root)
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(settings.request_timeout, connect=settings.connect_timeout))

    async def close(self) -> None:
        await self.client.aclose()

    async def handle(self, request: Request) -> Response:
        request_id = request.headers.get("x-request-id") or str(uuid4())
        started_at = time.time()
        context = AuditContext(
            request_id=request_id,
            started_at=_iso_timestamp(started_at),
            started_perf=time.perf_counter(),
            method=request.method,
            path=request.url.path,
            query_string=request.url.query,
            upstream_url=_build_upstream_url(self.settings.upstream_base_url, request),
            client_ip=_client_ip(request),
            request_headers=_sanitize_headers(dict(request.headers.items())),
            request_body=None,
        )
        request_body_bytes = await request.body()
        context.request_body = self._capture_request_body(request_id, request_body_bytes, request.headers.get("content-type"))
        forwarded_headers = _filter_request_headers(request.headers)

        try:
            upstream_request = self.client.build_request(
                request.method,
                context.upstream_url,
                headers=forwarded_headers,
                content=request_body_bytes,
            )
            upstream_response = await self.client.send(upstream_request, stream=True)
        except Exception as exc:
            self.audit_logger.write(self._build_event(context, response_headers={}, response_body=None, status_code=None, is_stream=False, error=repr(exc)))
            return Response(content=f"upstream request failed: {exc}".encode("utf-8"), status_code=502)

        response_headers = _filter_response_headers(upstream_response.headers)
        content_type = upstream_response.headers.get("content-type")

        if _is_stream_response(content_type):
            writer = (
                StreamBodyWriter(
                    body_dir=self.audit_body_dir,
                    request_id=request_id,
                    suffix="response-stream",
                    content_type=content_type,
                )
                if self.settings.log_response_body
                else None
            )
            return StreamingResponse(
                self._stream_response(
                    upstream_response=upstream_response,
                    writer=writer,
                    request=request,
                    context=context,
                    response_headers=response_headers,
                ),
                status_code=upstream_response.status_code,
                headers=response_headers,
                media_type=content_type,
            )

        response_bytes = await upstream_response.aread()
        await upstream_response.aclose()
        response_body = self._capture_response_body(request_id, response_bytes, content_type)
        self.audit_logger.write(
            self._build_event(
                context,
                response_headers=_sanitize_headers(response_headers),
                response_body=response_body,
                status_code=upstream_response.status_code,
                is_stream=False,
            )
        )
        return Response(content=response_bytes, status_code=upstream_response.status_code, headers=response_headers, media_type=content_type)

    async def _stream_response(
        self,
        *,
        upstream_response: httpx.Response,
        writer: StreamBodyWriter | None,
        request: Request,
        context: AuditContext,
        response_headers: dict[str, str],
    ):
        error: str | None = None
        try:
            async for chunk in upstream_response.aiter_bytes():
                if writer is not None:
                    writer.append(chunk)
                yield chunk
        except Exception as exc:
            error = repr(exc)
            raise
        finally:
            await upstream_response.aclose()
            self.audit_logger.write(
                self._build_event(
                    context,
                    response_headers=_sanitize_headers(response_headers),
                    response_body=writer.finalize() if writer is not None else None,
                    status_code=upstream_response.status_code,
                    is_stream=True,
                    error=error,
                )
            )

    def _build_event(
        self,
        context: AuditContext,
        *,
        response_headers: dict[str, str],
        response_body: BodyRecord | None,
        status_code: int | None,
        is_stream: bool,
        error: str | None = None,
    ) -> AuditEvent:
        finished_at = time.time()
        return AuditEvent(
            request_id=context.request_id,
            started_at=context.started_at,
            finished_at=_iso_timestamp(finished_at),
            duration_ms=(time.perf_counter() - context.started_perf) * 1000,
            method=context.method,
            path=context.path,
            query_string=context.query_string,
            upstream_url=context.upstream_url,
            client_ip=context.client_ip,
            request_headers=context.request_headers,
            response_headers=response_headers,
            request_body=context.request_body,
            response_body=response_body,
            status_code=status_code,
            is_stream=is_stream,
            error=error,
        )

    def _capture_request_body(self, request_id: str, body: bytes, content_type: str | None) -> BodyRecord | None:
        if not self.settings.log_request_body:
            return None
        return capture_body(
            body=body,
            content_type=content_type,
            inline_limit=self.settings.inline_body_max_bytes,
            body_dir=self.audit_body_dir,
            request_id=request_id,
            suffix="request",
        )

    def _capture_response_body(self, request_id: str, body: bytes, content_type: str | None) -> BodyRecord | None:
        if not self.settings.log_response_body:
            return None
        return capture_body(
            body=body,
            content_type=content_type,
            inline_limit=self.settings.inline_body_max_bytes,
            body_dir=self.audit_body_dir,
            request_id=request_id,
            suffix="response",
        )


def _build_upstream_url(base_url: str, request: Request) -> str:
    base = base_url.rstrip("/")
    path = request.url.path if request.url.path.startswith("/") else f"/{request.url.path}"
    query = f"?{request.url.query}" if request.url.query else ""
    return f"{base}{path}{query}"


def _filter_request_headers(headers) -> dict[str, str]:
    return {key: value for key, value in headers.items() if key.lower() not in HOP_BY_HOP_HEADERS | {"host"}}


def _filter_response_headers(headers: httpx.Headers) -> dict[str, str]:
    return {key: value for key, value in headers.items() if key.lower() not in HOP_BY_HOP_HEADERS | {"content-length"}}


def _sanitize_headers(headers: dict[str, str]) -> dict[str, str]:
    return {key: "[REDACTED]" if key.lower() in SENSITIVE_HEADERS else value for key, value in headers.items()}


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client is not None else None


def _iso_timestamp(value: float) -> str:
    from datetime import UTC, datetime

    return datetime.fromtimestamp(value, tz=UTC).isoformat()


def _is_stream_response(content_type: str | None) -> bool:
    return bool(content_type and "text/event-stream" in content_type.lower())
