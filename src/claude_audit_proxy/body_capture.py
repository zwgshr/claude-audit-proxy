from __future__ import annotations

import base64
from pathlib import Path

from .models import BodyRecord


TEXTUAL_CONTENT_TYPES = (
    "application/json",
    "application/xml",
    "application/x-www-form-urlencoded",
    "text/",
)


def is_textual_content_type(content_type: str | None) -> bool:
    if not content_type:
        return True
    lowered = content_type.lower()
    return lowered.startswith(TEXTUAL_CONTENT_TYPES) or "+json" in lowered or "+xml" in lowered


def _safe_name(request_id: str, suffix: str) -> str:
    normalized = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in request_id)
    return f"{normalized}-{suffix}"


def capture_body(
    *,
    body: bytes,
    content_type: str | None,
    inline_limit: int,
    body_dir: Path,
    request_id: str,
    suffix: str,
) -> BodyRecord:
    size = len(body)
    if size == 0:
        return BodyRecord(kind="empty", size=0, content_type=content_type)

    if size <= inline_limit:
        if is_textual_content_type(content_type):
            return BodyRecord(kind="inline", size=size, content_type=content_type, text=body.decode("utf-8", errors="replace"))
        return BodyRecord(
            kind="inline",
            size=size,
            content_type=content_type,
            text=base64.b64encode(body).decode("ascii"),
            encoding="base64",
        )

    body_dir.mkdir(parents=True, exist_ok=True)
    file_path = body_dir / _safe_name(request_id, suffix)
    if is_textual_content_type(content_type):
        file_path = file_path.with_suffix(".txt")
        file_path.write_text(body.decode("utf-8", errors="replace"), encoding="utf-8")
        return BodyRecord(kind="file", size=size, content_type=content_type, file_path=str(file_path))

    file_path = file_path.with_suffix(".bin")
    file_path.write_bytes(body)
    return BodyRecord(kind="file", size=size, content_type=content_type, file_path=str(file_path))


class StreamBodyWriter:
    def __init__(self, *, body_dir: Path, request_id: str, suffix: str, content_type: str | None) -> None:
        self.body_dir = body_dir
        self.request_id = request_id
        self.suffix = suffix
        self.content_type = content_type
        self.file_path: Path | None = None
        self.size = 0

    def _ensure_file(self) -> Path:
        self.body_dir.mkdir(parents=True, exist_ok=True)
        if self.file_path is None:
            extension = ".txt" if is_textual_content_type(self.content_type) else ".bin"
            self.file_path = (self.body_dir / _safe_name(self.request_id, self.suffix)).with_suffix(extension)
        return self.file_path

    def append(self, chunk: bytes) -> None:
        if not chunk:
            return
        file_path = self._ensure_file()
        mode = "ab"
        with file_path.open(mode) as handle:
            handle.write(chunk)
        self.size += len(chunk)

    def finalize(self) -> BodyRecord:
        if self.file_path is None:
            return BodyRecord(kind="empty", size=0, content_type=self.content_type)
        return BodyRecord(kind="file", size=self.size, content_type=self.content_type, file_path=str(self.file_path))
