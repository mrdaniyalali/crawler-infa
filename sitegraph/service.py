from __future__ import annotations

import threading
from pathlib import Path

from .config import Settings
from .crawler import Scanner
from .database import Database
from .exporter import export_scan
from .scope import Scope


class SiteGraphService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = Database(settings.database_path)
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()

    def start_scan(self, domain: str, allowed_subdomains: list[str] | None = None,
                   max_pages: int | None = None, max_depth: int | None = None,
                   render_javascript: bool | None = None) -> str:
        scope = Scope(domain, set(allowed_subdomains or []))
        effective = Settings(**self.settings.__dict__)
        if max_pages is not None:
            effective.max_pages = max(1, min(int(max_pages), 10000))
        if max_depth is not None:
            effective.max_depth = max(0, min(int(max_depth), 30))
        if render_javascript is not None:
            effective.browser_rendering = bool(render_javascript)
        effective.validate()
        scan_id = self.db.create_scan(
            scope.seed_url, scope.root_host,
            {**effective.__dict__, "allowed_subdomains": sorted(scope.allowed_hosts - {scope.root_host})},
        )
        self._launch(scan_id, scope.seed_url, sorted(scope.allowed_hosts - {scope.root_host}), effective)
        return scan_id

    def resume_scan(self, scan_id: str) -> bool:
        scan = self.db.get_scan(scan_id)
        if not scan or scan["status"] not in {"paused", "queued", "limit_reached"}:
            return False
        settings_data = __import__("json").loads(scan["settings_json"])
        subdomains = settings_data.pop("allowed_subdomains", [])
        settings = Settings(**{key: value for key, value in settings_data.items()
                               if key in Settings.__dataclass_fields__})
        self.db.requeue_interrupted(scan_id)
        self.db.control(scan_id, "queued")
        previous = self._threads.get(scan_id)
        if previous and previous.is_alive():
            previous.join(timeout=10)
            if previous.is_alive():
                return False
        self._launch(scan_id, scan["seed_url"], subdomains, settings)
        return True

    def _launch(self, scan_id: str, seed_url: str, subdomains: list[str], settings: Settings) -> None:
        with self._lock:
            running = self._threads.get(scan_id)
            if running and running.is_alive():
                return
            thread = threading.Thread(
                target=Scanner(self.db, settings).run,
                args=(scan_id, seed_url, set(subdomains)),
                daemon=True,
                name=f"sitegraph-{scan_id[:8]}",
            )
            self._threads[scan_id] = thread
            thread.start()

    def control_scan(self, scan_id: str, action: str) -> bool:
        mapping = {"pause": "paused", "cancel": "cancelled"}
        if action not in mapping:
            return False
        return self.db.control(scan_id, mapping[action])

    def export(self, scan_id: str, fmt: str) -> Path:
        if not self.db.get_scan(scan_id):
            raise FileNotFoundError(scan_id)
        return export_scan(self.db, scan_id, self.settings.exports_dir, fmt)
