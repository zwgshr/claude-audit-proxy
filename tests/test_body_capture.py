import base64
from pathlib import Path

from claude_audit_proxy.body_capture import StreamBodyWriter, capture_body


def test_capture_empty_body() -> None:
    record = capture_body(
        body=b"",
        content_type="application/json",
        inline_limit=1024,
        body_dir=Path("unused"),
        request_id="req-0",
        suffix="request",
    )
    assert record.kind == "empty"
    assert record.size == 0


def test_capture_inline_text(tmp_path: Path) -> None:
    record = capture_body(
        body=b'{"ok":true}',
        content_type="application/json",
        inline_limit=1024,
        body_dir=tmp_path,
        request_id="req-1",
        suffix="request",
    )
    assert record.kind == "inline"
    assert record.text == '{"ok":true}'


def test_capture_inline_binary_as_base64(tmp_path: Path) -> None:
    payload = b"\x00\x01\x02"
    record = capture_body(
        body=payload,
        content_type="application/octet-stream",
        inline_limit=1024,
        body_dir=tmp_path,
        request_id="req-inline-binary",
        suffix="response",
    )
    assert record.kind == "inline"
    assert record.encoding == "base64"
    assert record.text == base64.b64encode(payload).decode("ascii")


def test_capture_large_text_to_file(tmp_path: Path) -> None:
    payload = ("hello world\n" * 100).encode("utf-8")
    record = capture_body(
        body=payload,
        content_type="text/plain",
        inline_limit=16,
        body_dir=tmp_path,
        request_id="req-large-text",
        suffix="response",
    )
    assert record.kind == "file"
    assert record.file_path is not None
    path = Path(record.file_path)
    assert path.suffix == ".txt"
    assert path.read_text(encoding="utf-8") == payload.decode("utf-8")


def test_capture_large_binary_to_file(tmp_path: Path) -> None:
    payload = b"\x00" * 2048
    record = capture_body(
        body=payload,
        content_type="application/octet-stream",
        inline_limit=16,
        body_dir=tmp_path,
        request_id="req-2",
        suffix="response",
    )
    assert record.kind == "file"
    assert record.file_path is not None
    assert Path(record.file_path).read_bytes() == payload


def test_stream_writer_persists_chunks(tmp_path: Path) -> None:
    writer = StreamBodyWriter(body_dir=tmp_path, request_id="req-3", suffix="stream", content_type="text/event-stream")
    writer.append(b"data: one\n\n")
    writer.append(b"data: two\n\n")
    record = writer.finalize()
    assert record.kind == "file"
    assert record.file_path is not None
    assert Path(record.file_path).read_text(encoding="utf-8") == "data: one\n\ndata: two\n\n"
