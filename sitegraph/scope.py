from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit, urlunsplit


class ScopeError(ValueError):
    """Raised when a URL is not safe or not in the configured crawl scope."""


def normalize_url(url: str, base: str | None = None) -> str | None:
    if not url:
        return None
    try:
        candidate = urljoin(base, url) if base else url
        parts = urlsplit(candidate.strip())
        scheme = parts.scheme.lower()
        if scheme not in {"http", "https"}:
            return None
        if not parts.hostname or parts.username or parts.password:
            return None
        host = parts.hostname.rstrip(".").encode("idna").decode("ascii").lower()
        port = parts.port
        # Do not turn a website crawler into a scanner for arbitrary ports.
        if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
            return None
        path = parts.path or "/"
        netloc = f"[{host}]" if ":" in host else host
        return urlunsplit((scheme, netloc, path, parts.query, ""))
    except (ValueError, UnicodeError):
        return None


def host_of(url: str) -> str:
    host = urlsplit(url).hostname
    if not host:
        raise ScopeError("URL has no hostname")
    return host.rstrip(".").encode("idna").decode("ascii").lower()


def is_public_host(host: str) -> bool:
    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            records = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
            addresses = {ipaddress.ip_address(record[4][0]) for record in records}
        except (OSError, socket.gaierror):
            return False
    return bool(addresses) and all(
        address.is_global and not (
            address.is_private or address.is_loopback or address.is_link_local or
            address.is_multicast or address.is_reserved or address.is_unspecified
        )
        for address in addresses
    )


class Scope:
    def __init__(self, seed_url: str, allowed_subdomains: set[str] | None = None):
        normalized = normalize_url(seed_url)
        if not normalized:
            raise ScopeError("Enter a valid public http:// or https:// domain on the default port")
        self.seed_url = normalized
        self.root_host = host_of(normalized)
        self.allowed_hosts = {self.root_host}
        try:
            self.allowed_hosts.update(
                item.strip().rstrip(".").encode("idna").decode("ascii").lower()
                for item in (allowed_subdomains or set()) if item.strip()
            )
        except UnicodeError as exc:
            raise ScopeError("A supplied subdomain is not a valid hostname") from exc
        for host in self.allowed_hosts:
            if host != self.root_host and not host.endswith("." + self.root_host):
                raise ScopeError(f"Subdomain {host} is not below {self.root_host}")
        if not is_public_host(self.root_host):
            raise ScopeError("The target must resolve only to public IP addresses")

    def allows(self, url: str) -> bool:
        normalized = normalize_url(url)
        if not normalized:
            return False
        host = host_of(normalized)
        if host not in self.allowed_hosts:
            return False
        return is_public_host(host)

    def require(self, url: str) -> str:
        normalized = normalize_url(url)
        if not normalized or not self.allows(normalized):
            raise ScopeError(f"URL is outside the authorized public scope: {url}")
        return normalized
