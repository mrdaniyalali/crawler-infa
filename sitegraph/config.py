from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class Settings:
    user_agent: str = "SiteGraphIntelligence/1.0 (+authorized website inventory)"
    request_timeout_seconds: float = 15.0
    request_delay_seconds: float = 0.6
    max_pages: int = 500
    max_depth: int = 8
    max_response_bytes: int = 2_000_000
    max_asset_metadata_bytes: int = 262_144
    max_retries: int = 2
    verify_tls: bool = True
    respect_robots: bool = True
    database_path: str = "data/sitegraph.sqlite3"
    exports_dir: str = "exports"
    dashboard_host: str = "127.0.0.1"
    dashboard_port: int = 8000

    @classmethod
    def load(cls, path: str | Path = "config.json") -> "Settings":
        values: dict[str, Any] = {}
        config_path = Path(path)
        if config_path.exists():
            values = json.loads(config_path.read_text(encoding="utf-8"))
        allowed = {field for field in cls.__dataclass_fields__}
        values = {key: value for key, value in values.items() if key in allowed}
        for key in list(values):
            env_key = f"SITEGRAPH_{key.upper()}"
            if env_key in os.environ:
                raw = os.environ[env_key]
                default = getattr(cls(), key)
                if isinstance(default, bool):
                    values[key] = raw.lower() in {"1", "true", "yes"}
                elif isinstance(default, int):
                    values[key] = int(raw)
                elif isinstance(default, float):
                    values[key] = float(raw)
                else:
                    values[key] = raw
        return cls(**values)

    def validate(self) -> None:
        if self.max_pages < 1:
            raise ValueError("max_pages must be at least 1")
        if self.max_depth < 0:
            raise ValueError("max_depth cannot be negative")
        if self.request_timeout_seconds <= 0:
            raise ValueError("request_timeout_seconds must be positive")
        if self.max_response_bytes < 1024:
            raise ValueError("max_response_bytes must be at least 1024 bytes")
