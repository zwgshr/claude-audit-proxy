import json
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from proxy_api.app import create_app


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
        return httpx.Response(200, json={"ok": True, "echo": json.loads(request.content.decode("utf-8"))})

    transport = httpx.MockTransport(handler)
    app = create_app(tmp_path)
    async with app.router.lifespan_context(app):
        app.state.proxy_service.client = httpx.AsyncClient(transport=transport)
        with TestClient(app) as client:
            response = client.post("/v1/messages", json={"hello": "world"})
    assert response.status_code == 200
    assert response.json()["echo"] == {"hello": "world"}
    audit_path = tmp_path / "var/audit/audit.jsonl"
    payload = json.loads(audit_path.read_text(encoding="utf-8").strip())
    assert payload["path"] == "/v1/messages"
    assert payload["request_body"]["text"] == '{"hello":"world"}'
