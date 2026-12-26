from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

API_PATTERNS = [
    re.compile(r"""["'\x60]((?:https?://[^"'\x60/\s]+)?/(?:api(?:/[^"'\x60\s]*)?|graphql(?:/[^"'\x60\s]*)?))["'\x60]""", re.I),
    re.compile(r"""["'\x60]((?:https?://[^"'\x60\s]+)?[^"'\x60\s]*graphql[^"'\x60\s]*)["'\x60]""", re.I),
]
WS_PATTERN = re.compile(r"""["'\x60]((?:wss?|https?)://[^"'\x60\s]+)["'\x60]""", re.I)
CSS_URL_PATTERN = re.compile(r"""url\(\s*['"]?([^'")]+)""", re.I)
CSS_IMPORT_PATTERN = re.compile(r"""@import\s+(?:url\()?\s*['"]([^'"]+)""", re.I)


@dataclass
class Extraction:
    links: list[tuple[str, str]] = field(default_factory=list)
    assets: list[tuple[str, str]] = field(default_factory=list)
    forms: list[dict] = field(default_factory=list)
    endpoints: list[tuple[str, str]] = field(default_factory=list)
    title: str | None = None
    canonical: str | None = None
    metadata: dict = field(default_factory=dict)
    technologies: list[tuple[str, str]] = field(default_factory=list)


def _add_unique(items: list, item: tuple[str, str]) -> None:
    if item not in items:
        items.append(item)


def extract_html(html: str, base_url: str) -> Extraction:
    soup = BeautifulSoup(html, "html.parser")
    out = Extraction()
    out.title = soup.title.get_text(" ", strip=True) if soup.title else None

    canonical = soup.find("link", rel=lambda value: value and "canonical" in value)
    if canonical and canonical.get("href"):
        out.canonical = urljoin(base_url, canonical["href"])

    for tag in soup.find_all(["a", "area"]):
        href = tag.get("href")
        if href:
            _add_unique(out.links, (urljoin(base_url, href), "links_to"))

    asset_map = {
        "script": ("src", "javascript", "loads"),
        "img": ("src", "image", "loads"),
        "source": ("src", "media", "loads"),
        "video": ("src", "media", "loads"),
        "audio": ("src", "media", "loads"),
        "iframe": ("src", "iframe", "embeds"),
        "embed": ("src", "document", "embeds"),
        "object": ("data", "document", "embeds"),
    }
    for tag_name, (attribute, kind, relation) in asset_map.items():
        for tag in soup.find_all(tag_name):
            value = tag.get(attribute) or tag.get("data-src") or tag.get("data-original")
            if value:
                _add_unique(out.assets, (urljoin(base_url, value), relation))
            if tag_name == "img" and tag.get("srcset"):
                for candidate in tag["srcset"].split(","):
                    candidate_url = candidate.strip().split(" ", 1)[0]
                    if candidate_url:
                        _add_unique(out.assets, (urljoin(base_url, candidate_url), relation))
            if tag_name == "video" and tag.get("poster"):
                _add_unique(out.assets, (urljoin(base_url, tag["poster"]), "loads"))

    for tag in soup.find_all("link"):
        href = tag.get("href")
        if not href:
            continue
        rel = " ".join(tag.get("rel", [])).lower()
        as_value = (tag.get("as") or "").lower()
        if "stylesheet" in rel:
            kind = "css"
        elif "icon" in rel:
            kind = "image"
        elif "preload" in rel and as_value == "font":
            kind = "font"
        elif "preload" in rel and as_value == "script":
            kind = "javascript"
        else:
            kind = "resource"
        _add_unique(out.assets, (urljoin(base_url, href), "loads"))

    for form in soup.find_all("form"):
        action = urljoin(base_url, form.get("action") or base_url)
        method = (form.get("method") or "get").upper()
        fields = []
        for field in form.find_all(["input", "select", "textarea", "button"]):
            name = field.get("name")
            if name:
                fields.append({"name": name, "type": field.get("type") or field.name})
        out.forms.append({"action": action, "method": method, "fields": fields})

    for script in soup.find_all("script"):
        script_text = script.get_text()
        if script_text:
            out.endpoints.extend(find_endpoints(script_text, base_url, "inline_javascript"))

    for meta in soup.find_all("meta"):
        key = meta.get("name") or meta.get("property")
        value = meta.get("content")
        if key and value:
            out.metadata[key] = value
    generator = out.metadata.get("generator")
    if generator:
        out.technologies.append((generator.split()[0], f"meta generator: {generator}"))
    for asset_url, _ in out.assets:
        if "wp-content" in asset_url:
            out.technologies.append(("WordPress", f"resource path: {asset_url}"))
    return out


def find_endpoints(text: str, base_url: str, source: str = "javascript") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for pattern in API_PATTERNS:
        for match in pattern.findall(text):
            value = match.strip()
            if not value or value.startswith(("data:", "javascript:")):
                continue
            resolved = urljoin(base_url, value)
            path = urlsplit(resolved).path.lower()
            if "/api/" in path or path.rstrip("/").endswith("/api") or "graphql" in path:
                _add_unique(found, (resolved, "graphql" if "graphql" in path else "api"))
    for match in WS_PATTERN.findall(text):
        if match.lower().startswith(("ws://", "wss://")):
            _add_unique(found, (match, "websocket"))
    return found


def extract_css(text: str, base_url: str) -> list[str]:
    refs = []
    for pattern in (CSS_URL_PATTERN, CSS_IMPORT_PATTERN):
        for value in pattern.findall(text):
            value = value.strip()
            if not value or value.startswith(("data:", "#")):
                continue
            resolved = urljoin(base_url, value)
            if resolved not in refs:
                refs.append(resolved)
    return refs
