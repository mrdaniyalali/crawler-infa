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
    browser_rendering: bool = False
    browser_timeout_ms: int = 15_000
    browser_wait_ms: int = 1_200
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
        allowed = set(cls.__dataclass_fields__)
        values = {key: value for key, value in values.items() if key in allowed}
        defaults = cls()
        for key in allowed:
            env_key = f"SITEGRAPH_{key.upper()}"
            if env_key not in os.environ:
                continue
            raw = os.environ[env_key]
            default = getattr(defaults, key)
            if isinstance(default, bool):
                values[key] = raw.lower() in {"1", "true", "yes"}
            elif isinstance(default, int):
                values[key] = int(raw)
            elif isinstance(default, float):
                values[key] = float(raw)
            else:
                values[key] = raw
        result = cls(**values)
        result.validate()
        return result

    def validate(self) -> None:
        if self.max_pages < 1:
            raise ValueError("max_pages must be at least 1")
        if self.max_depth < 0:
            raise ValueError("max_depth cannot be negative")
        if self.request_timeout_seconds <= 0:
            raise ValueError("request_timeout_seconds must be positive")
        if self.request_delay_seconds < 0:
            raise ValueError("request_delay_seconds cannot be negative")
        if self.max_response_bytes < 1024:
            raise ValueError("max_response_bytes must be at least 1024 bytes")
        if self.max_asset_metadata_bytes < 1024:
            raise ValueError("max_asset_metadata_bytes must be at least 1024 bytes")
        if self.max_retries < 0 or self.browser_timeout_ms < 1000 or self.browser_wait_ms < 0:
            raise ValueError("Retry and browser timing values are out of range")
