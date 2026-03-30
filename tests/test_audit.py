import json
from pathlib import Path

from proxy_api.audit import AuditLogger
from proxy_api.models import AuditEvent, BodyRecord


def test_audit_logger_writes_jsonl(tmp_path: Path, capsys) -> None:
    logger = AuditLogger(audit_file_path=tmp_path / "audit.jsonl")
    event = AuditEvent(
        request_id="req-1",
        started_at="2026-03-30T00:00:00+00:00",
        finished_at="2026-03-30T00:00:01+00:00",
        duration_ms=1000.0,
        method="POST",
        path="/v1/messages",
        query_string="",
        upstream_url="http://upstream/v1/messages",
        client_ip="127.0.0.1",
        request_headers={"authorization": "Bearer test"},
        response_headers={"content-type": "application/json"},
        request_body=BodyRecord(kind="inline", size=2, text="{}"),
        response_body=BodyRecord(kind="inline", size=2, text="{}"),
        status_code=200,
        is_stream=False,
    )
    logger.write(event)
    stdout = capsys.readouterr().out.strip()
    assert json.loads(stdout)["request_id"] == "req-1"
    lines = (tmp_path / "audit.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["status_code"] == 200
