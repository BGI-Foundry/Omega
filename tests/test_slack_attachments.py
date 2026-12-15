import importlib.util
import io
import re
import stat
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import channels


def response(data=b"contents", length=None):
    stream = io.BytesIO(data)
    stream.headers = {"Content-Length": str(len(data) if length is None else length)}
    return stream


@pytest.fixture
def slack(monkeypatch, tmp_path):
    adapters = Path(__file__).resolve().parents[1] / "channels"
    monkeypatch.syspath_prepend(str(adapters))
    spec = importlib.util.spec_from_file_location("slack_under_test", adapters / "slack.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(channels, "_commchannel", module.SlackChannel())
    module._running = True
    module._is_allowed_message = Mock(return_value="allow")
    module._get_display_name = Mock(return_value="Alice")
    module._bot_token = "test"
    monkeypatch.setattr(module.auth, "get_proxy_url", lambda: "")
    monkeypatch.setattr(module.urllib.request, "urlopen", Mock(side_effect=lambda *a, **kw: response()))
    yield module
    module.stop_slack()


def poll(slack, *names, text="", ts="1"):
    files = [{"name": name, "url_private": "https://files.slack.com/file", "size": 8} for name in names]
    message = {"subtype": "file_share", "user": "U1", "files": files, "text": text, "ts": ts}
    slack._api_call = Mock(return_value={"messages": [message]})
    slack._poll_channel("C1")


def saved_paths(message):
    return [Path(path) for path in re.findall(r"\[SAVED: ([^\]]+)\]", message)]


def test_agent_can_read_distinct_private_files_with_same_name(slack, tmp_path):
    slack.urllib.request.urlopen.side_effect = [response(b"first"), response(b"second")]
    poll(slack, "../report.txt", "../report.txt")
    message = channels.commChannelReceive()
    assert "[ATTACHMENT: ../report.txt |" in message
    first, second = saved_paths(message)
    assert first != second
    assert [first.read_bytes(), second.read_bytes()] == [b"first", b"second"]
    for path in (first, second):
        assert path.resolve().is_relative_to(tmp_path.resolve())
        assert path.suffix == ".txt"
        assert "report" not in path.name
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_attachment_lifetime_starts_at_delivery(slack):
    now = 0
    slack.time = SimpleNamespace(monotonic=lambda: now)
    poll(slack, "file.txt")
    now += slack._ATTACHMENT_TTL_SECONDS
    path, = saved_paths(channels.commChannelReceive())
    now += slack._ATTACHMENT_TTL_SECONDS - 1
    assert channels.commChannelReceive() == ""
    assert path.read_bytes() == b"contents"
    now += 1
    poll(slack, "file.txt")
    new_path, = saved_paths(channels.commChannelReceive())
    assert not path.parent.exists()
    assert new_path.read_bytes() == b"contents"


def test_timeout_retries_whole_message_without_duplicate_delivery(slack, tmp_path):
    slack._channel_offsets["C1"] = "1"
    earlier = {"user": "U1", "ts": "2", "text": "earlier"}
    files = [{"name": name, "url_private": "https://files.slack.com/file"} for name in ("a", "b")]
    later = {"user": "U1", "ts": "3", "files": files}
    slack._api_call = Mock(side_effect=[{"messages": [later, earlier]}, {"messages": [later]}])
    slack.urllib.request.urlopen.side_effect = [
        response(b"first"), TimeoutError(), response(b"first"), response(b"second")
    ]
    with pytest.raises(TimeoutError):
        slack._poll_channel("C1")
    assert slack._channel_offsets["C1"] == "2"
    assert not list(tmp_path.iterdir())
    slack._poll_channel("C1")
    assert slack._api_call.call_args.kwargs["params"]["oldest"] == "2"
    assert slack._channel_offsets["C1"] == "3"
    message = channels.commChannelReceive()
    assert message.count("earlier") == 1
    assert [path.read_bytes() for path in saved_paths(message)] == [b"first", b"second"]


def test_truncated_download_is_retried(slack, tmp_path):
    slack.urllib.request.urlopen.side_effect = [response(b"part", length=8)]
    with pytest.raises(OSError, match="Incomplete"):
        poll(slack, "one")
    assert "C1" not in slack._channel_offsets
    assert not list(tmp_path.iterdir())


def test_persistent_read_timeout_releases_following_messages(slack, tmp_path):
    slack._channel_offsets["C1"] = "1"
    file = {"id": "F1", "name": "broken", "url_private": "https://files.slack.com/file"}
    blocked = {"user": "U1", "ts": "2", "text": "caption", "files": [file]}
    later = {"user": "U1", "ts": "3", "text": "next message"}
    slack._api_call = Mock(return_value={"messages": [later, blocked]})

    def timeout(*args, **kwargs):
        stream = response()
        stream.read = Mock(side_effect=TimeoutError())
        return stream

    slack.urllib.request.urlopen.side_effect = timeout
    for _ in range(2):
        with pytest.raises(TimeoutError):
            slack._poll_channel("C1")
        assert slack._channel_offsets["C1"] == "1"
        assert channels.commChannelReceive() == ""
    slack._poll_channel("C1")
    message = channels.commChannelReceive()
    assert message.count("caption") == message.count("next message") == 1
    assert "ATTACHMENT DOWNLOAD FAILED: broken" in message
    assert slack.urllib.request.urlopen.call_count == 3
    assert slack._channel_offsets["C1"] == "3"
    assert not list(tmp_path.iterdir())


def test_failure_limit_is_per_file_and_message(slack):
    slack.urllib.request.urlopen.side_effect = [
        TimeoutError(), TimeoutError(), TimeoutError(),
        TimeoutError(), response(b"second"), TimeoutError(), response(b"new"),
    ]
    for _ in range(3):
        with pytest.raises(TimeoutError):
            poll(slack, "same", "same")
    poll(slack, "same", "same")
    message = channels.commChannelReceive()
    assert message.count("ATTACHMENT DOWNLOAD FAILED: same") == 1
    path, = saved_paths(message)
    assert path.read_bytes() == b"second"
    with pytest.raises(TimeoutError):
        poll(slack, "same", ts="2")
    poll(slack, "same", ts="2")
    path, = saved_paths(channels.commChannelReceive())
    assert path.read_bytes() == b"new"


def test_final_attempt_can_still_succeed(slack):
    slack.urllib.request.urlopen.side_effect = [
        urllib.error.HTTPError("https://files.slack.com/file", 503, "unavailable", {}, None),
        response(b"part", length=8),
        response(b"complete"),
    ]
    for _ in range(2):
        with pytest.raises(OSError):
            poll(slack, "one")
    poll(slack, "one")
    message = channels.commChannelReceive()
    assert "FAILED" not in message
    path, = saved_paths(message)
    assert path.read_bytes() == b"complete"


def test_actual_download_size_is_bounded(slack, tmp_path):
    slack.SL_MAX_FILE_SIZE_BYTES = 8
    stream = response(b"x" * 100)
    stream.read = Mock(wraps=stream.read)
    slack.urllib.request.urlopen.side_effect = [stream]
    poll(slack, "one")
    stream.read.assert_called_once_with(9)
    assert "SIZE TOO LARGE" in channels.commChannelReceive()
    assert not list(tmp_path.iterdir())


def test_missing_remote_file_does_not_block_other_attachments(slack):
    missing = urllib.error.HTTPError("https://files.slack.com/file", 404, "missing", {}, None)
    slack.urllib.request.urlopen.side_effect = [missing, response()]
    poll(slack, "gone", "available", ts="2")
    message = channels.commChannelReceive()
    assert "ATTACHMENT DOWNLOAD FAILED: gone" in message
    path, = saved_paths(message)
    assert path.read_bytes() == b"contents"
    assert slack._channel_offsets["C1"] == "2"


def test_budget_covers_pending_and_delivered_files_until_expiry(slack):
    now = 0
    slack.time = SimpleNamespace(monotonic=lambda: now)
    slack._ATTACHMENT_BUDGET_BYTES = 16
    poll(slack, "one")
    first, = saved_paths(channels.commChannelReceive())
    poll(slack, "two")
    poll(slack, "three")
    message = channels.commChannelReceive()
    second, = saved_paths(message)
    assert "ATTACHMENT DOWNLOAD FAILED: three" in message
    assert first.read_bytes() == second.read_bytes() == b"contents"
    now += slack._ATTACHMENT_TTL_SECONDS
    poll(slack, "four")
    fourth, = saved_paths(channels.commChannelReceive())
    assert fourth.read_bytes() == b"contents"
    assert not first.exists() and not second.exists()


def test_low_disk_space_rejects_file_but_preserves_text(slack, tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.disk_usage", lambda path: SimpleNamespace(free=1024))
    poll(slack, "one", text="hello")
    message = channels.commChannelReceive()
    assert "hello" in message and "ATTACHMENT DOWNLOAD FAILED: one" in message
    assert not saved_paths(message)
    assert not list(tmp_path.iterdir())


def test_cleanup_failure_is_retried_without_releasing_quota(slack, monkeypatch):
    now = 0
    slack.time = SimpleNamespace(monotonic=lambda: now)
    slack._ATTACHMENT_BUDGET_BYTES = 8
    poll(slack, "one")
    path, = saved_paths(channels.commChannelReceive())
    now += slack._ATTACHMENT_TTL_SECONDS
    with monkeypatch.context() as patch:
        patch.setattr(slack.tempfile.TemporaryDirectory, "cleanup", Mock(side_effect=PermissionError()))
        channels.commChannelReceive()
        assert path.exists()
        poll(slack, "two")
        assert not saved_paths(channels.commChannelReceive())
    channels.commChannelReceive()
    assert not path.parent.exists()
    poll(slack, "three")
    assert saved_paths(channels.commChannelReceive())


def test_stop_preserves_plain_text_and_captions_without_stale_paths(slack):
    poll(slack, text="before")
    poll(slack, "one", text="caption")
    poll(slack, text="after")
    slack.stop_slack()
    assert channels.commChannelReceive() == " | ".join(
        f"<@U1> (Alice): {text}" for text in ("before", "caption", "after")
    )
    assert channels.commChannelReceive() == ""


def test_stop_removes_delivered_and_pending_files(slack, tmp_path):
    poll(slack, "one")
    assert saved_paths(channels.commChannelReceive())
    poll(slack, "two")
    slack.stop_slack()
    assert channels.commChannelReceive() == ""
    assert not list(tmp_path.iterdir())


def test_stop_during_download_does_not_leave_files(slack, tmp_path, monkeypatch):
    def download(url, timeout):
        slack.stop_slack()
        return b"late"

    create_file = Mock(side_effect=AssertionError("unexpected write after stop"))
    monkeypatch.setattr(slack.tempfile, "NamedTemporaryFile", create_file)
    slack._download_file = Mock(side_effect=download)
    poll(slack, "late.txt", "later.txt", text="caption")
    slack._download_file.assert_called_once()
    create_file.assert_not_called()
    assert channels.commChannelReceive() == "<@U1> (Alice): caption"
    assert not list(tmp_path.iterdir())


def test_stop_retries_transient_cleanup_error(slack, tmp_path, monkeypatch):
    poll(slack, "one")
    cleanup = slack.tempfile.TemporaryDirectory.cleanup
    attempts = []

    def fail_once(directory):
        attempts.append(directory.name)
        if len(attempts) == 1:
            raise PermissionError()
        cleanup(directory)

    monkeypatch.setattr(slack.tempfile.TemporaryDirectory, "cleanup", fail_once)
    slack.stop_slack()
    assert len(attempts) == 2
    assert not list(tmp_path.iterdir())


def test_failed_write_removes_partial_file(slack, tmp_path, monkeypatch):
    create_file = slack.tempfile.NamedTemporaryFile

    def failing_file(**kwargs):
        fh = create_file(**kwargs)
        fh.write(b"partial")
        fh.write = Mock(side_effect=OSError("disk full"))
        return fh

    monkeypatch.setattr(slack.tempfile, "NamedTemporaryFile", failing_file)
    poll(slack, "broken.txt")
    message = channels.commChannelReceive()
    assert "[ATTACHMENT DOWNLOAD FAILED:" in message
    assert "[SAVED:" not in message
    assert not list(tmp_path.iterdir())
