"""Check that a message above Mattermost's post limit is delivered in parts."""
import importlib.util
import sys
import types
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
CHANNELS_DIRECTORY = REPO_ROOT / "channels"
SERVER_LIMIT = 16383


@pytest.fixture
def mattermost(monkeypatch):
    """The adapter, connected to a server that refuses posts above its limit."""
    posts = []

    def post(url, headers, json, timeout):
        def raise_for_status():
            if len(json["message"]) > SERVER_LIMIT:
                raise RuntimeError("400 Client Error: Bad Request")
            posts.append(json["message"])

        return types.SimpleNamespace(raise_for_status=raise_for_status)

    requests = types.ModuleType("requests")
    requests.post = post
    config = types.ModuleType("config")
    config.config_get_by_key = lambda key, default=None: default
    monkeypatch.setitem(sys.modules, "requests", requests)
    monkeypatch.setitem(sys.modules, "websocket", types.ModuleType("websocket"))
    monkeypatch.setitem(sys.modules, "auth", types.ModuleType("auth"))
    monkeypatch.setitem(sys.modules, "config", config)
    monkeypatch.syspath_prepend(str(REPO_ROOT))
    monkeypatch.syspath_prepend(str(CHANNELS_DIRECTORY))

    path = CHANNELS_DIRECTORY / "mattermost.py"
    spec = importlib.util.spec_from_file_location("mattermost_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module._headers = {}
    module._connected = True
    module.posts = posts
    return module


@pytest.mark.parametrize(
    ("length", "parts"),
    [
        (1, 1),
        (SERVER_LIMIT, 1),
        (SERVER_LIMIT + 1, 2),
        (3 * SERVER_LIMIT, 3),
    ],
)
def test_long_message_is_split_without_loss(mattermost, length, parts):
    # The limit counts characters, not bytes.
    text = ("0123456789🌍" * (length // 11 + 1))[:length]

    mattermost.send_message(text)

    assert "".join(mattermost.posts) == text
    assert len(mattermost.posts) == parts


def test_long_message_does_not_block_the_next_one(mattermost):
    mattermost.send_message("x" * (SERVER_LIMIT + 1))
    mattermost.send_message("next")

    assert mattermost.posts[-1] == "next"
    assert len(mattermost._outbox) == 0


def test_empty_message_is_not_sent(mattermost):
    mattermost.send_message("")

    assert mattermost.posts == []
