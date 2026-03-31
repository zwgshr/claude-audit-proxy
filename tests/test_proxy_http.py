import json
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from claude_audit_proxy.app import create_app


@pytest.mark.asyncio
async def test_proxy_http_roundtrip(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(
        '\n'.join([
            'listen_host = "127.0.0.1"',
            'listen_port = 8787',
            'upstream_base_url = "http://upstream.test"',
            'audit_file_path = "var/audit/audit.jsonl"',
            'audit_body_dir = "var/audit/bodies"',
            'inline_body_max_bytes = 1024',
        ]),
        encoding="utf-8",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/messages"
        assert request.url.query == b"foo=1&bar=two"
        assert request.headers["authorization"] == "Bearer secret"
        assert request.headers["x-api-key"] == "abc"
        return httpx.Response(
            200,
            headers={"content-type": "application/json", "set-cookie": "secret=value", "content-length": "999"},
            json={"ok": True, "echo": json.loads(request.content.decode("utf-8"))},
        )

    transport = httpx.MockTransport(handler)
    app = create_app(tmp_path)
    async with app.router.lifespan_context(app):
        app.state.proxy_service.client = httpx.AsyncClient(transport=transport)
        with TestClient(app) as client:
            response = client.post(
                "/v1/messages?foo=1&bar=two",
                json={"hello": "world"},
                headers={"authorization": "Bearer secret", "x-api-key": "abc", "connection": "keep-alive"},
            )
    assert response.status_code == 200
    assert response.json()["echo"] == {"hello": "world"}
    audit_path = tmp_path / "var/audit/audit.jsonl"
    payload = json.loads(audit_path.read_text(encoding="utf-8").strip())
    assert payload["path"] == "/v1/messages"
    assert payload["query_string"] == "foo=1&bar=two"
    assert payload["upstream_url"] == "http://upstream.test/v1/messages?foo=1&bar=two"
    assert payload["request_body"]["text"] == '{"hello":"world"}'
    assert payload["request_headers"]["authorization"] == "[REDACTED]"
    assert payload["request_headers"]["x-api-key"] == "[REDACTED]"
    assert payload["response_headers"]["set-cookie"] == "[REDACTED]"
    assert "content-length" not in payload["response_headers"]


@pytest.mark.asyncio
async def test_proxy_http_upstream_failure_records_audit(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(
        '\n'.join([
            'listen_host = "127.0.0.1"',
            'listen_port = 8787',
            'upstream_base_url = "http://upstream.test"',
            'audit_file_path = "var/audit/audit.jsonl"',
            'audit_body_dir = "var/audit/bodies"',
        ]),
        encoding="utf-8",
    )

    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    transport = httpx.MockTransport(handler)
    app = create_app(tmp_path)
    async with app.router.lifespan_context(app):
        app.state.proxy_service.client = httpx.AsyncClient(transport=transport)
        with TestClient(app) as client:
            response = client.post("/v1/messages?debug=1", json={"hello": "world"})
    assert response.status_code == 502
    payload = json.loads((tmp_path / "var/audit/audit.jsonl").read_text(encoding="utf-8").strip())
    assert payload["status_code"] is None
    assert payload["response_body"] is None
    assert payload["query_string"] == "debug=1"
    assert "ConnectError" in payload["error"]


@pytest.mark.asyncio
async def test_proxy_http_skips_request_body_when_disabled(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(
        '\n'.join([
            'listen_host = "127.0.0.1"',
            'listen_port = 8787',
            'upstream_base_url = "http://upstream.test"',
            'audit_file_path = "var/audit/audit.jsonl"',
            'audit_body_dir = "var/audit/bodies"',
            'log_request_body = false',
        ]),
        encoding="utf-8",
    )

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    app = create_app(tmp_path)
    async with app.router.lifespan_context(app):
        app.state.proxy_service.client = httpx.AsyncClient(transport=transport)
        with TestClient(app) as client:
            response = client.post("/v1/messages", json={"hello": "world"})
    assert response.status_code == 200
    payload = json.loads((tmp_path / "var/audit/audit.jsonl").read_text(encoding="utf-8").strip())
    assert payload["request_body"] is None
