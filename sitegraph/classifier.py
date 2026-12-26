from __future__ import annotations

from urllib.parse import urlsplit


def classify_resource(url: str, content_type: str | None = None) -> str:
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    path = urlsplit(url).path.lower()
    if mime in {"text/html", "application/xhtml+xml"}:
        return "page"
    if mime in {"application/javascript", "text/javascript", "application/ecmascript"} or path.endswith((".js", ".mjs")):
        return "javascript"
    if mime == "text/css" or path.endswith(".css"):
        return "css"
    if mime.startswith("image/") or path.endswith((".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".avif")):
        return "image"
    if mime.startswith("font/") or path.endswith((".woff", ".woff2", ".ttf", ".otf", ".eot")):
        return "font"
    if mime == "application/pdf" or path.endswith(".pdf"):
        return "document"
    if mime.startswith(("audio/", "video/")) or path.endswith((".mp3", ".mp4", ".webm", ".ogg", ".wav")):
        return "media"
    if "json" in mime or path.endswith(".json"):
        return "json"
    if mime.startswith("text/"):
        return "text"
    if mime:
        return "binary"
    return "unknown"


def directory_for(url: str) -> str:
    path = urlsplit(url).path or "/"
    if path == "/":
        return "/"
    parent = path.rsplit("/", 1)[0]
    return parent + "/" if parent else "/"
