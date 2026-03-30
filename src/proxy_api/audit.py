from __future__ import annotations

from dataclasses import asdict
from typing import Any

import orjson

from .models import AuditEvent


class AuditLogger:
    def __init__(self, *, audit_file_path: Path) -> None:
        self.audit_file_path = audit_file_path
        self.audit_file_path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, event: AuditEvent) -> None:
        payload = self._to_payload(event)
        line = orjson.dumps(payload).decode("utf-8")
        print(line, flush=True)
        with self.audit_file_path.open("ab") as handle:
            handle.write(line.encode("utf-8"))
            handle.write(b"\n")

    def _to_payload(self, event: AuditEvent) -> dict[str, Any]:
        payload = asdict(event)
        payload["event"] = "proxy_audit"
        return payload
