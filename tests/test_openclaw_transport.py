"""Check the OpenClaw URL used by the Docker entrypoint and Nginx."""

import os
from pathlib import Path
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]


def _upstream(url, allow_http="0"):
    # Exercise the argument parser without starting the other container services.
    source = (ROOT / "entrypoint.sh").read_text()
    parser = source.split("export EMBEDDING_PROVIDER", 1)[0].replace("cd /PeTTa", "")
    return subprocess.run(
        ["bash", "-c", parser + 'echo "$OPENCLAW_URL"', "entrypoint.sh", f"openclaw_url={url}"],
        env={"PATH": os.environ["PATH"], "OMEGA_DIR": str(ROOT),
             "OMEGA_OPENCLAW_ALLOW_INSECURE_HTTP": allow_http},
        text=True, capture_output=True, check=False,
    )


def test_docker_http_upstream_requires_opt_in():
    gateway = "http://host.docker.internal:18789"
    blocked = _upstream(gateway)
    assert blocked.returncode != 0
    assert "OMEGA_OPENCLAW_ALLOW_INSECURE_HTTP" in blocked.stderr
    allowed = _upstream(gateway, "1")
    assert allowed.returncode == 0, allowed.stderr
    assert allowed.stdout.strip() == gateway + "/"


@pytest.mark.parametrize("url", ["https://gateway.example/api", "http://127.0.0.1:18789"])
def test_docker_accepts_secure_and_loopback_upstreams(url):
    result = _upstream(url)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == url + "/"


def test_openclaw_proxy_verifies_the_upstream_certificate():
    template = (ROOT / "proxy/nginx.conf.template").read_text()
    location = template.split("location = /openclaw/v1/responses {", 1)[1].split("\n        }", 1)[0]
    assert "proxy_ssl_server_name on;" in location
    assert "proxy_ssl_verify on;" in location
    assert "proxy_ssl_trusted_certificate /etc/ssl/certs/ca-certificates.crt;" in location
