from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tomllib


@dataclass(slots=True)
class Settings:
    listen_host: str = "127.0.0.1"
    listen_port: int = 8787
    upstream_base_url: str = "http://127.0.0.1:9000"
    audit_file_path: Path = Path("var/audit/audit.jsonl")
    audit_body_dir: Path = Path("var/audit/bodies")
    request_timeout: float = 600.0
    connect_timeout: float = 10.0
    log_request_body: bool = True
    log_response_body: bool = True
    inline_body_max_bytes: int = 32_768

    def resolved_audit_file_path(self, root: Path) -> Path:
        return (root / self.audit_file_path).resolve() if not self.audit_file_path.is_absolute() else self.audit_file_path

    def resolved_audit_body_dir(self, root: Path) -> Path:
        return (root / self.audit_body_dir).resolve() if not self.audit_body_dir.is_absolute() else self.audit_body_dir


def get_settings(config_path: Path | None = None) -> Settings:
    path = config_path or Path("config.toml")
    if not path.exists():
        example_path = Path("config.toml.example")
        if example_path.exists():
            with example_path.open("rb") as handle:
                data = tomllib.load(handle)
            return _settings_from_dict(data)
        return Settings()
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    return _settings_from_dict(data)


def _settings_from_dict(data: dict) -> Settings:
    return Settings(
        listen_host=str(data.get("listen_host", "127.0.0.1")),
        listen_port=int(data.get("listen_port", 8787)),
        upstream_base_url=str(data.get("upstream_base_url", "http://127.0.0.1:9000")),
        audit_file_path=Path(data.get("audit_file_path", "var/audit/audit.jsonl")),
        audit_body_dir=Path(data.get("audit_body_dir", "var/audit/bodies")),
        request_timeout=float(data.get("request_timeout", 600.0)),
        connect_timeout=float(data.get("connect_timeout", 10.0)),
        log_request_body=bool(data.get("log_request_body", True)),
        log_response_body=bool(data.get("log_response_body", True)),
        inline_body_max_bytes=int(data.get("inline_body_max_bytes", 32_768)),
    )
