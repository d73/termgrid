"""Validate layout-authored web destinations without contacting them."""

import ipaddress
import re
from urllib.parse import urlsplit

CHAT_URL = "termgrid://aichat"
BUILDER_URL = "termgrid://team-builder"


def web_url(value, port=None):
    """Return a canonical HTTP(S) URL with an unambiguous CSP-safe authority."""
    if value in (BUILDER_URL, CHAT_URL) and port is None:
        return value
    if not isinstance(value, str) or "\\" in value or any(c.isspace() or ord(c) < 32 for c in value):
        raise ValueError("expected a web URL without whitespace or backslashes")
    parts = urlsplit(value)
    host = parts.hostname
    if parts.scheme not in ("http", "https") or not host or parts.username is not None:
        raise ValueError("expected an absolute HTTP or HTTPS URL without credentials")
    original_host = f"[{host}]" if ":" in host else host
    if ":" in host:
        if "%" in host:
            raise ValueError("scoped addresses are unsupported")
        host = f"[{ipaddress.IPv6Address(host)}]"
    elif not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split(".")):
        raise ValueError("invalid web hostname")
    elif re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]+)", host.split(".")[-1]):
        host = str(ipaddress.IPv4Address(host))
    embedded = parts.port
    authority = original_host if embedded is None else f"{original_host}:{embedded}"
    if parts.netloc.lower() != authority:
        raise ValueError("invalid web address or port")
    if port is not None and embedded is not None:
        raise ValueError("specify the port either in url or in port, not both")
    if port is None:
        port = embedded
    if port is not None:
        if not re.fullmatch(r"[0-9]{1,5}", str(port)) or not 1 <= int(port) <= 65535:
            raise ValueError("port must be an integer from 1 to 65535")
        host += f":{int(port)}"
    return parts._replace(netloc=host).geturl()


def frame_sources(runtime, own_port):
    sources = set()
    for space in runtime.config.workspaces if runtime else ():
        if space.get("type") != "web" or space["url"] in (BUILDER_URL, CHAT_URL):
            continue
        parts = urlsplit(space["url"])
        if parts.hostname in ("localhost", "127.0.0.1", "::1") and parts.port == own_port:
            continue
        sources.add(f"{parts.scheme}://{parts.netloc}")
    return " ".join(sorted(sources)) or "'none'"
