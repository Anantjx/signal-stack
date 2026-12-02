"""URL validation and conservative duplicate identity for public sources."""

import re
from urllib.parse import unquote_plus, urlsplit, urlunsplit

TRACKERS = {"fbclid", "gclid", "msclkid"}


def normalize_url(value: str) -> str:
    """Keep meaningful query parameters and drop common tracking identifiers."""
    value = value.strip()
    if len(value) > 2048 or re.search(r"[\s\x00-\x1f\x7f\\]", value):
        raise ValueError("Enter a valid HTTP(S) URL.")
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
        raise ValueError("Enter an HTTP(S) URL without credentials.")
    host = parts.hostname.encode("idna").decode("ascii").lower()
    if ":" in host:
        host = f"[{host}]"
    port = parts.port
    default_port = 443 if parts.scheme == "https" else 80
    netloc = host if port is None or port == default_port else f"{host}:{port}"
    query_parts: list[str] = []
    for chunk in parts.query.split("&"):
        key = unquote_plus(chunk.partition("=")[0]).casefold()
        if key not in TRACKERS and not key.startswith("utm_"):
            query_parts.append(chunk)
    return urlunsplit((parts.scheme, netloc, parts.path or "/", "&".join(query_parts), ""))
