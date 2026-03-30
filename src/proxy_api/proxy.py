from __future__ import annotations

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


class ProxyService:
    def __init__(self, *, settings: Settings, audit_logger: AuditLogger, project_root: str) -> None:
        self.settings = settings
        self.audit_logger = audit_logger
        self.project_root = project_root
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(settings.request_timeout, connect=settings.connect_timeout))

    async def close(self) -> None:
        await self.client.aclose()

    async def handle(self, request: Request) -> Response:
        request_id = request.headers.get("x-request-id") or str(uuid4())
        started_at = time.time()
        started_iso = _iso_timestamp(started_at)
        upstream_url = _build_upstream_url(self.settings.upstream_base_url, request)
        request_body_bytes = await request.body()
        request_body = self._capture_request_body(request_id, request_body_bytes, request.headers.get("content-type"))
        forwarded_headers = _filter_request_headers(request.headers)

        try:
            upstream_request = self.client.build_request(
                request.method,
                upstream_url,
                headers=forwarded_headers,
                content=request_body_bytes,
            )
            upstream_response = await self.client.send(upstream_request, stream=True)
        except Exception as exc:
            finished_at = time.time()
            event = AuditEvent(
                request_id=request_id,
                started_at=started_iso,
                finished_at=_iso_timestamp(finished_at),
                duration_ms=(finished_at - started_at) * 1000,
                method=request.method,
                path=request.url.path,
                query_string=request.url.query,
                upstream_url=upstream_url,
                client_ip=_client_ip(request),
                request_headers=dict(request.headers.items()),
                response_headers={},
                request_body=request_body,
                response_body=None,
                status_code=None,
                is_stream=False,
                error=repr(exc),
            )
            self.audit_logger.write(event)
            return Response(content=f"upstream request failed: {exc}".encode("utf-8"), status_code=502)

        response_headers = _filter_response_headers(upstream_response.headers)
        content_type = upstream_response.headers.get("content-type")
        is_stream = _is_stream_response(content_type)

        if is_stream:
            writer = StreamBodyWriter(
                body_dir=self.settings.resolved_audit_body_dir(_root_path(self.project_root)),
                request_id=request_id,
                suffix="response-stream",
                content_type=content_type,
            )
            return StreamingResponse(
                self._stream_response(
                    upstream_response=upstream_response,
                    writer=writer,
                    request=request,
                    request_id=request_id,
                    request_body=request_body,
                    response_headers=response_headers,
                    upstream_url=upstream_url,
                    started_at=started_at,
                    started_iso=started_iso,
                ),
                status_code=upstream_response.status_code,
                headers=response_headers,
                media_type=content_type,
                background=None,
            )

        response_bytes = await upstream_response.aread()
        await upstream_response.aclose()
        response_body = self._capture_response_body(request_id, response_bytes, content_type)
        finished_at = time.time()
        event = AuditEvent(
            request_id=request_id,
            started_at=started_iso,
            finished_at=_iso_timestamp(finished_at),
            duration_ms=(finished_at - started_at) * 1000,
            method=request.method,
            path=request.url.path,
            query_string=request.url.query,
            upstream_url=upstream_url,
            client_ip=_client_ip(request),
            request_headers=dict(request.headers.items()),
            response_headers=response_headers,
            request_body=request_body,
            response_body=response_body,
            status_code=upstream_response.status_code,
            is_stream=False,
        )
        self.audit_logger.write(event)
        return Response(content=response_bytes, status_code=upstream_response.status_code, headers=response_headers, media_type=content_type)

    async def _stream_response(
        self,
        *,
        upstream_response: httpx.Response,
        writer: StreamBodyWriter,
        request: Request,
        request_id: str,
        request_body: BodyRecord | None,
        response_headers: dict[str, str],
        upstream_url: str,
        started_at: float,
        started_iso: str,
    ):
        error: str | None = None
        try:
            async for chunk in upstream_response.aiter_bytes():
                writer.append(chunk)
                yield chunk
        except Exception as exc:
            error = repr(exc)
            raise
        finally:
            await upstream_response.aclose()
            finished_at = time.time()
            event = AuditEvent(
                request_id=request_id,
                started_at=started_iso,
                finished_at=_iso_timestamp(finished_at),
                duration_ms=(finished_at - started_at) * 1000,
                method=request.method,
                path=request.url.path,
                query_string=request.url.query,
                upstream_url=upstream_url,
                client_ip=_client_ip(request),
                request_headers=dict(request.headers.items()),
                response_headers=response_headers,
                request_body=request_body,
                response_body=writer.finalize(),
                status_code=upstream_response.status_code,
                is_stream=True,
                error=error,
            )
            self.audit_logger.write(event)

    def _capture_request_body(self, request_id: str, body: bytes, content_type: str | None) -> BodyRecord | None:
        if not self.settings.log_request_body:
            return None
        return capture_body(
            body=body,
            content_type=content_type,
            inline_limit=self.settings.inline_body_max_bytes,
            body_dir=self.settings.resolved_audit_body_dir(_root_path(self.project_root)),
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
            body_dir=self.settings.resolved_audit_body_dir(_root_path(self.project_root)),
            request_id=request_id,
            suffix="response",
        )


def _build_upstream_url(base_url: str, request: Request) -> str:
    base = base_url.rstrip("/")
    path = request.url.path if request.url.path.startswith("/") else f"/{request.url.path}"
    query = f"?{request.url.query}" if request.url.query else ""
    return f"{base}{path}{query}"


def _filter_request_headers(headers) -> dict[str, str]:
    filtered: dict[str, str] = {}
    for key, value in headers.items():
        lowered = key.lower()
        if lowered in HOP_BY_HOP_HEADERS:
            continue
        if lowered == "host":
            continue
        filtered[key] = value
    return filtered


def _filter_response_headers(headers: httpx.Headers) -> dict[str, str]:
    filtered: dict[str, str] = {}
    for key, value in headers.items():
        if key.lower() in {"content-length", *HOP_BY_HOP_HEADERS}:
            continue
        filtered[key] = value
    return filtered


def _client_ip(request: Request) -> str | None:
    if request.client is None:
        return None
    return request.client.host


def _iso_timestamp(value: float) -> str:
    from datetime import UTC, datetime

    return datetime.fromtimestamp(value, tz=UTC).isoformat()


def _is_stream_response(content_type: str | None) -> bool:
    if not content_type:
        return False
    lowered = content_type.lower()
    return "text/event-stream" in lowered or "stream" in lowered


def _root_path(project_root: str):
    from pathlib import Path

    return Path(project_root)
