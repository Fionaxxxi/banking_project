from __future__ import annotations
from enum import StrEnum
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import ipaddress, socket


def canonicalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower() or "https"
    host = (parts.hostname or "").lower()
    port = parts.port
    netloc = host if not port or port in {80, 443} else f"{host}:{port}"
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if not key.lower().startswith(("utm_", "ref", "fbclid"))]
    path = parts.path or "/"
    return urlunsplit((scheme, netloc, path, urlencode(sorted(query)), ""))


class SourceQuality(StrEnum): HIGH="high"; MEDIUM="medium"; LOW="low"; UNKNOWN="unknown"


def assess_source_quality(url: str, *, published_at=None) -> SourceQuality:
    host = (urlsplit(url).hostname or "").lower()
    if host.endswith((".gov", ".gov.cn", ".edu", ".edu.cn")): return SourceQuality.HIGH
    if host in {"reuters.com", "www.reuters.com", "who.int", "www.who.int"}: return SourceQuality.HIGH
    if published_at: return SourceQuality.MEDIUM
    return SourceQuality.UNKNOWN


def assert_safe_fetch_target(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}: raise ValueError("unsupported URL scheme")
    host = parts.hostname or ""
    if host.lower() in {"localhost", "localhost.localdomain"}: raise ValueError("private fetch target blocked")
    try: addresses = {ipaddress.ip_address(host)}
    except ValueError:
        try: addresses = {ipaddress.ip_address(item[4][0]) for item in socket.getaddrinfo(host, None)}
        except OSError: addresses = set()
    if any(address.is_private or address.is_loopback or address.is_link_local or address.is_reserved for address in addresses):
        raise ValueError("private fetch target blocked")
