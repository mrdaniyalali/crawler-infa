from __future__ import annotations

import logging

from .scope import Scope

logger = logging.getLogger("sitegraph.browser")


class BrowserRenderer:
    """Optional Playwright renderer. Only in-scope GET/HEAD resources are allowed."""

    def __init__(self, scope: Scope, user_agent: str, verify_tls: bool,
                 timeout_ms: int = 15_000, wait_ms: int = 1_200):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed. Install requirements and run 'playwright install chromium'."
            ) from exc
        self.scope = scope
        self.timeout_ms = timeout_ms
        self.wait_ms = wait_ms
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch(headless=True)
        self.context = self.browser.new_context(
            user_agent=user_agent,
            ignore_https_errors=not verify_tls,
            accept_downloads=False,
            service_workers="block",
        )
        self.context.route("**/*", self._guard_request)

    def _guard_request(self, route) -> None:
        request = route.request
        if request.method not in {"GET", "HEAD"}:
            route.abort()
            return
        if request.resource_type in {"xhr", "fetch", "websocket", "eventsource"}:
            route.abort()
            return
        try:
            self.scope.require(request.url)
        except Exception:
            route.abort()
            return
        route.continue_()

    def render(self, url: str) -> str | None:
        page = self.context.new_page()
        page.set_default_navigation_timeout(self.timeout_ms)
        try:
            page.goto(url, wait_until="domcontentloaded")
            if self.wait_ms:
                page.wait_for_timeout(self.wait_ms)
            return page.content()
        except Exception as exc:
            logger.warning("Browser rendering failed for %s: %s", url, exc)
            return None
        finally:
            page.close()

    def close(self) -> None:
        self.context.close()
        self.browser.close()
        self.playwright.stop()
