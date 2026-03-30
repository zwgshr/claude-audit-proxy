from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class BodyRecord:
    kind: str
    size: int
    content_type: str | None = None
    text: str | None = None
    encoding: str | None = None
    file_path: str | None = None


@dataclass(slots=True)
class AuditEvent:
    request_id: str
    started_at: str
    finished_at: str
    duration_ms: float
    method: str
    path: str
    query_string: str
    upstream_url: str
    client_ip: str | None
    request_headers: dict[str, str]
    response_headers: dict[str, str]
    request_body: BodyRecord | None
    response_body: BodyRecord | None
    status_code: int | None
    is_stream: bool
    error: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)
