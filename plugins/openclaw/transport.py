"""OpenClaw URL policy shared by direct requests and the Docker entrypoint."""

from ipaddress import ip_address
import os
import sys
from urllib.parse import urlsplit


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def gateway_base_url(value: str, *, legacy_ws: bool = False) -> str:
    """Validate an OpenClaw base URL and return it without a trailing slash."""
    value = value.strip()
    # The Docker entrypoint substitutes this value into a proxy_pass directive.
    if not value.isprintable() or any(c in value for c in " \\\"'$;{}?#"):
        raise ValueError("Invalid characters in OpenClaw gateway URL")
    try:
        url = urlsplit(value)
        host, port = url.hostname, url.port
    except ValueError:
        raise ValueError("Invalid OpenClaw gateway host or port") from None
    scheme = url.scheme
    if legacy_ws:
        scheme = {"ws": "http", "wss": "https"}.get(scheme, scheme)
    if scheme not in ("http", "https") or not host or url.username is not None or port == 0:
        raise ValueError("Expected an HTTP(S) OpenClaw gateway URL without credentials")
    if (scheme == "http" and not _is_loopback(host)
            and os.getenv("OMEGA_OPENCLAW_ALLOW_INSECURE_HTTP") != "1"):
        raise ValueError(
            "OpenClaw requires HTTPS outside loopback. Only on a trusted network, "
            "set OMEGA_OPENCLAW_ALLOW_INSECURE_HTTP=1 to allow plaintext HTTP."
        )
    return url._replace(scheme=scheme).geturl().rstrip("/")


if __name__ == "__main__":
    try:
        print(gateway_base_url(sys.argv[1]) + "/")
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
