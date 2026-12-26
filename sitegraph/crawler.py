from __future__ import annotations

import hashlib
import logging
import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from .classifier import classify_resource, directory_for
from .config import Settings
from .database import Database
from .extractor import extract_css, extract_html, find_endpoints
from .scope import Scope, ScopeError, host_of, normalize_url

logger = logging.getLogger("sitegraph.crawler")


class FetchError(RuntimeError):
    pass


class Scanner:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings
        self.robots: dict[str, RobotFileParser | None] = {}
        self.sitemaps_seen: set[str] = set()
        self.inspected_resources: set[str] = set()
        self.browser_renderer = None
        self.last_request = 0.0
        self.client = httpx.Client(
            timeout=httpx.Timeout(settings.request_timeout_seconds),
            verify=settings.verify_tls,
            follow_redirects=False,
            headers={"User-Agent": settings.user_agent, "Accept": "*/*"},
        )

    def close(self) -> None:
        self.client.close()

    def _add_hierarchy(self, scan_id: str, url: str) -> None:
        host = host_of(url)
        domain_url = f"domain://{self.scope.root_host}"
        self.db.save_node(scan_id, {
            "url": domain_url, "node_type": "domain", "hostname": self.scope.root_host,
            "metadata": {"scope": "root"},
        })
        if host != self.scope.root_host:
            subdomain_url = f"subdomain://{host}"
            self.db.save_node(scan_id, {
                "url": subdomain_url, "node_type": "subdomain", "hostname": host,
                "metadata": {"scope": "explicitly_authorized"},
            })
            self.db.save_edge(scan_id, subdomain_url, domain_url, "belongs_to", "domain_mapping")
            hosted_node = subdomain_url
        else:
            hosted_node = domain_url
        self.db.save_edge(scan_id, url, hosted_node, "hosted_on", "domain_mapping")
        path = directory_for(url)
        directory_url = f"directory://{host}{path}"
        self.db.save_node(scan_id, {
            "url": directory_url, "node_type": "directory", "hostname": host,
            "metadata": {"path": path},
        })
        self.db.save_edge(scan_id, url, directory_url, "belongs_to", "directory_mapping")

    def _polite_wait(self) -> None:
        delay = max(0.0, self.settings.request_delay_seconds - (time.monotonic() - self.last_request))
        if delay:
            time.sleep(delay)
        self.last_request = time.monotonic()

    def _request(self, url: str, method: str = "GET", max_bytes: int | None = None) -> tuple[httpx.Response, bytes]:
        current = url
        for _ in range(6):
            self.scope.require(current)
            self._polite_wait()
            try:
                with self.client.stream(method, current) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            raise FetchError("Redirect response has no Location header")
                        current = urljoin(current, location)
                        continue
                    if method == "HEAD" or response.status_code in {204, 304}:
                        return response, b""
                    limit = max_bytes or self.settings.max_asset_metadata_bytes
                    declared_size = response.headers.get("content-length")
                    if declared_size and declared_size.isdigit() and int(declared_size) > limit:
                        raise FetchError(f"Response declares {declared_size} bytes; limit is {limit}")
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > limit:
                            raise FetchError(f"Response exceeded {limit} byte safety limit")
                    return response, bytes(body)
            except (httpx.HTTPError, ScopeError) as exc:
                raise FetchError(str(exc)) from exc
        raise FetchError("Too many redirects")

    def _robots_allowed(self, url: str) -> bool:
        if not self.settings.respect_robots:
            return True
        host = host_of(url)
        if host not in self.robots:
            robots_url = f"{urlsplit(url).scheme}://{host}/robots.txt"
            parser = RobotFileParser()
            try:
                self.scope.require(robots_url)
                response, body = self._request(robots_url, max_bytes=256_000)
                if response.status_code < 400:
                    parser.parse(body.decode("utf-8", errors="replace").splitlines())
                    self.robots[host] = parser
                else:
                    self.robots[host] = None
            except Exception as exc:
                logger.info("Unable to read robots.txt for %s: %s", host, exc)
                self.robots[host] = None
        parser = self.robots[host]
        return parser.can_fetch(self.settings.user_agent, url) if parser else True

    def _queue_url(self, scan_id: str, source: str, raw_url: str, relation: str,
                   source_kind: str, depth: int) -> None:
        normalized = normalize_url(raw_url, source)
        if not normalized:
            return
        host = host_of(normalized)
        if not self.scope.allows(normalized):
            self.db.save_node(scan_id, {
                "url": normalized, "node_type": "external_dependency", "hostname": host,
                "depth": depth, "discovered_from": source,
                "metadata": {"scope": "external", "relation": relation},
            })
            self.db.save_edge(scan_id, source, normalized, relation, source_kind)
            self.db.save_domain(scan_id, host, "external_dependency")
            return

        self.db.save_domain(scan_id, host, "authorized")
        self.db.save_node(scan_id, {
            "url": normalized, "node_type": "page", "hostname": host,
            "depth": depth, "discovered_from": source,
            "metadata": {"discovery_source": source_kind},
        })
        self.db.save_edge(scan_id, source, normalized, relation, source_kind)
        self._add_hierarchy(scan_id, normalized)
        if depth <= self.settings.max_depth:
            with self.db.connect() as conn:
                self.db.enqueue(conn, scan_id, normalized, depth, source_kind)

    def _record_resource(self, scan_id: str, source: str, raw_url: str,
                         relation: str, depth: int) -> None:
        normalized = normalize_url(raw_url, source)
        if not normalized:
            return
        host = host_of(normalized)
        if not self.scope.allows(normalized):
            self.db.save_node(scan_id, {
                "url": normalized, "node_type": "external_dependency", "hostname": host,
                "depth": depth, "discovered_from": source,
                "metadata": {"scope": "external", "relation": relation},
            })
            self.db.save_edge(scan_id, source, normalized, relation, "html")
            self.db.save_domain(scan_id, host, "external_dependency")
            return

        self.db.save_domain(scan_id, host, "authorized")
        if normalized in self.inspected_resources:
            self.db.save_edge(scan_id, source, normalized, relation, "html")
            return
        self.inspected_resources.add(normalized)
        kind = classify_resource(normalized)
        content_type = None
        status_code = None
        size_bytes = None
        if self._robots_allowed(normalized):
            try:
                head, _ = self._request(normalized, method="HEAD")
                content_type = head.headers.get("content-type")
                status_code = head.status_code
                size_header = head.headers.get("content-length")
                size_bytes = int(size_header) if size_header and size_header.isdigit() else None
                detected = classify_resource(normalized, content_type)
                if detected != "unknown":
                    kind = detected
            except Exception as exc:
                self.db.observe(scan_id, normalized, "resource_head_error", str(exc))
        else:
            self.db.observe(scan_id, normalized, "robots.txt", "Resource disallowed by robots.txt")

        self.db.save_node(scan_id, {
            "url": normalized, "node_type": kind, "hostname": host, "status_code": status_code,
            "content_type": content_type, "size_bytes": size_bytes, "depth": depth,
            "discovered_from": source, "metadata": {"relation": relation},
        })
        self.db.save_edge(scan_id, source, normalized, relation, "html")
        self._add_hierarchy(scan_id, normalized)
        if kind in {"javascript", "css"} and self._robots_allowed(normalized):
            self._inspect_text_resource(scan_id, normalized, source, depth)

    def _inspect_text_resource(self, scan_id: str, url: str, source: str, depth: int) -> None:
        try:
            response, body = self._request(url, max_bytes=self.settings.max_response_bytes)
            content_type = response.headers.get("content-type", "")
            kind = classify_resource(url, content_type)
            digest = hashlib.sha256(body).hexdigest() if body else None
            final_url = normalize_url(str(response.url)) or url
            if not self.scope.allows(final_url):
                raise ScopeError("Resource redirect left the configured scope")
            self.db.save_node(scan_id, {
                "url": final_url, "node_type": kind, "hostname": host_of(final_url),
                "status_code": response.status_code, "content_type": content_type,
                "size_bytes": len(body), "content_hash": digest, "depth": depth,
                "discovered_from": source,
            })
            self._add_hierarchy(scan_id, final_url)
            text = body.decode("utf-8", errors="replace")
            if kind == "javascript":
                for endpoint, endpoint_type in find_endpoints(text, url):
                    self.db.save_endpoint(scan_id, endpoint, endpoint_type, url, "javascript")
                    self.db.save_edge(scan_id, url, endpoint, "references", "javascript")
                    if self.scope.allows(endpoint):
                        self.db.save_node(scan_id, {
                            "url": endpoint, "node_type": "api_reference", "hostname": host_of(endpoint),
                            "depth": depth, "discovered_from": url,
                        })
                for value in re.findall(r"""(?:from|import)\s*['"]([^'"]+)['"]""", text):
                    candidate = normalize_url(value, url)
                    if candidate and self.scope.allows(candidate):
                        self._record_resource(scan_id, url, candidate, "imports", depth)
            elif kind == "css":
                for reference in extract_css(text, url):
                    self._record_resource(scan_id, url, reference, "references", depth)
        except Exception as exc:
            self.db.observe(scan_id, url, "resource_error", str(exc))
            self.db.increment_error(scan_id)

    def _discover_sitemaps(self, scan_id: str, base_url: str, depth: int = 0) -> None:
        host = host_of(base_url)
        if host in self.sitemaps_seen:
            return
        self.sitemaps_seen.add(host)
        origin = f"{urlsplit(base_url).scheme}://{host}"
        candidates = {urljoin(origin, "/sitemap.xml")}
        robots = self.robots.get(host)
        if robots:
            candidates.update(url for url in robots.site_maps() or [])
        visited: set[str] = set()
        while candidates and len(visited) < 20:
            sitemap_url = candidates.pop()
            normalized = normalize_url(sitemap_url)
            if not normalized or normalized in visited or not self.scope.allows(normalized):
                continue
            visited.add(normalized)
            if not self._robots_allowed(normalized):
                continue
            try:
                response, body = self._request(normalized, max_bytes=self.settings.max_response_bytes)
                if response.status_code >= 400:
                    continue
                root = ET.fromstring(body)
                is_index = "sitemapindex" in root.tag.lower()
                for element in root.iter():
                    if element.tag.lower().endswith("loc") and element.text:
                        location = normalize_url(element.text.strip(), normalized)
                        if not location or not self.scope.allows(location):
                            continue
                        if is_index and location.lower().endswith(".xml"):
                            candidates.add(location)
                        else:
                            self._queue_url(scan_id, normalized, location, "references", "sitemap", depth)
                self.db.observe(scan_id, normalized, "sitemap", "Parsed sitemap XML")
            except Exception as exc:
                self.db.observe(scan_id, normalized, "sitemap_error", str(exc))

    def _process_page(self, scan_id: str, item: dict) -> None:
        url, depth = item["url"], int(item["depth"])
        if depth > self.settings.max_depth:
            return
        if not self._robots_allowed(url):
            self.db.observe(scan_id, url, "robots.txt", "Disallowed by robots.txt")
            return

        # HEAD first so large PDFs, media, and binary resources are inventoried without downloading.
        try:
            head, _ = self._request(url, method="HEAD")
            content_type = head.headers.get("content-type", "")
            kind = classify_resource(url, content_type)
            if kind not in {"page", "unknown"} and head.status_code < 400:
                size_header = head.headers.get("content-length")
                size_bytes = int(size_header) if size_header and size_header.isdigit() else None
                self.db.save_node(scan_id, {
                    "url": url, "node_type": kind, "hostname": host_of(url),
                    "status_code": head.status_code, "content_type": content_type,
                    "size_bytes": size_bytes, "depth": depth,
                    "discovered_from": item.get("discovered_from"),
                })
                self.db.save_domain(scan_id, host_of(url), "authorized")
                return
            if head.status_code in {405, 501}:
                content_type = ""
        except FetchError:
            head = None
            content_type = ""

        response, body = self._request(url, max_bytes=self.settings.max_response_bytes)
        content_type = response.headers.get("content-type", content_type or "")
        kind = classify_resource(url, content_type)
        if response.status_code >= 400:
            self.db.save_node(scan_id, {
                "url": url, "node_type": kind, "hostname": host_of(url),
                "status_code": response.status_code, "content_type": content_type,
                "depth": depth, "discovered_from": item.get("discovered_from"),
            })
            return
        final_url = normalize_url(str(response.url)) or url
        if not self.scope.allows(final_url):
            raise ScopeError("Final response URL left the configured scope")
        self.db.save_domain(scan_id, host_of(final_url), "authorized")
        if kind != "page":
            self.db.save_node(scan_id, {
                "url": final_url, "node_type": kind, "hostname": host_of(final_url),
                "status_code": response.status_code, "content_type": content_type,
                "size_bytes": len(body), "depth": depth,
                "discovered_from": item.get("discovered_from"),
            })
            return

        digest = hashlib.sha256(body).hexdigest()
        self.db.save_node(scan_id, {
            "url": final_url, "node_type": "page", "hostname": host_of(final_url),
            "status_code": response.status_code, "content_type": content_type,
            "size_bytes": len(body), "content_hash": digest, "depth": depth,
            "discovered_from": item.get("discovered_from"),
        })
        self.db.observe(scan_id, final_url, "http", f"{response.status_code} {content_type}")
        html = body.decode("utf-8", errors="replace")
        if self.browser_renderer:
            rendered_html = self.browser_renderer.render(final_url)
            if rendered_html:
                html = rendered_html
                self.db.observe(scan_id, final_url, "playwright", "Rendered DOM after page scripts initialized")
        extraction = extract_html(html, final_url)
        self.db.save_node(scan_id, {
            "url": final_url, "node_type": "page", "hostname": host_of(final_url),
            "title": extraction.title, "status_code": response.status_code,
            "content_type": content_type, "size_bytes": len(body), "content_hash": digest,
            "depth": depth, "discovered_from": item.get("discovered_from"),
            "metadata": extraction.metadata,
        })
        self._add_hierarchy(scan_id, final_url)
        if extraction.canonical:
            self.db.save_edge(scan_id, final_url, extraction.canonical, "references", "canonical")
        for tech, evidence in extraction.technologies:
            self.db.technology(scan_id, tech, evidence)

        for form in extraction.forms:
            self.db.save_form(scan_id, final_url, form["action"], form["method"], form["fields"])
            self.db.save_endpoint(scan_id, form["action"], "form_action", final_url, "html_form")
            self.db.save_edge(scan_id, final_url, form["action"], "submits_to", "html_form")
        for endpoint, endpoint_type in extraction.endpoints:
            self.db.save_endpoint(scan_id, endpoint, endpoint_type, final_url, "inline_javascript")
        for target, relation in extraction.assets:
            self._record_resource(scan_id, final_url, target, relation, depth + 1)
        for target, relation in extraction.links:
            self._queue_url(scan_id, final_url, target, relation, "html", depth + 1)
        self._discover_sitemaps(scan_id, final_url, depth + 1)

    def run(self, scan_id: str, seed_url: str, allowed_subdomains: set[str] | None = None) -> None:
        self.scope = Scope(seed_url, allowed_subdomains)
        if self.settings.browser_rendering:
            try:
                from .browser import BrowserRenderer
                self.browser_renderer = BrowserRenderer(
                    self.scope, self.settings.user_agent, self.settings.verify_tls,
                    self.settings.browser_timeout_ms, self.settings.browser_wait_ms,
                )
            except Exception as exc:
                logger.warning("JavaScript rendering unavailable; continuing with HTTP discovery: %s", exc)
                self.db.observe(scan_id, seed_url, "playwright_unavailable", str(exc))
        self.db.save_domain(scan_id, self.scope.root_host, "authorized")
        self.db.save_node(scan_id, {
            "url": f"domain://{self.scope.root_host}", "node_type": "domain",
            "hostname": self.scope.root_host, "metadata": {"scope": "root"},
        })
        self.db.set_scan_status(scan_id, "running")
        processed = 0
        try:
            while True:
                scan = self.db.get_scan(scan_id)
                if not scan or scan["status"] in {"paused", "cancelled"}:
                    break
                item = self.db.next_queue_item(scan_id)
                if not item:
                    self.db.mark_finished(scan_id, "completed")
                    break
                if processed >= self.settings.max_pages:
                    self.db.mark_finished(scan_id, "limit_reached")
                    break
                processed += 1
                try:
                    self._process_page(scan_id, item)
                    self.db.queue_status(item["id"], "done")
                except Exception as exc:
                    logger.exception("Failed to process %s", item["url"])
                    attempts = int(item.get("attempts") or 1)
                    if attempts <= self.settings.max_retries:
                        self.db.queue_status(item["id"], "pending", str(exc))
                        self.db.observe(scan_id, item["url"], "retry_scheduled",
                                        f"Attempt {attempts} failed; retry limit is {self.settings.max_retries}: {exc}")
                    else:
                        self.db.queue_status(item["id"], "error", str(exc))
                    self.db.increment_error(scan_id)
        except Exception:
            logger.exception("Scan %s failed", scan_id)
            self.db.mark_finished(scan_id, "failed")
        finally:
            if self.browser_renderer:
                try:
                    self.browser_renderer.close()
                except Exception:
                    logger.exception("Could not close Playwright browser")
            self.close()
