import json
from pathlib import Path

import httpx
from starlette.testclient import TestClient

from proxy_api.app import create_app


def test_proxy_stream_roundtrip(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(
        '\n'.join([
            'listen_host = "127.0.0.1"',
            'listen_port = 8787',
            'upstream_base_url = "http://upstream.test"',
            'audit_file_path = "var/audit/audit.jsonl"',
            'audit_body_dir = "var/audit/bodies"',
            'inline_body_max_bytes = 8',
        ]),
        encoding="utf-8",
    )

    async def stream_response():
        for chunk in [b"data: one\n\n", b"data: two\n\n"]:
            yield chunk

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=stream_response())

    transport = httpx.MockTransport(handler)
    app = create_app(tmp_path)
    with TestClient(app) as client:
        app.state.proxy_service.client = httpx.AsyncClient(transport=transport)
        with client.stream("POST", "/v1/messages", json={"stream": True}) as response:
            body = b"".join(response.iter_bytes())

    assert response.status_code == 200
    assert body == b"data: one\n\ndata: two\n\n"
    payload = json.loads((tmp_path / "var/audit/audit.jsonl").read_text(encoding="utf-8").strip())
    assert payload["is_stream"] is True
    response_body_path = payload["response_body"]["file_path"]
    assert Path(response_body_path).read_text(encoding="utf-8") == "data: one\n\ndata: two\n\n"
