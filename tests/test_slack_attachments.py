import importlib.util
import os
import re
import stat
import time
from pathlib import Path
from unittest.mock import Mock

import pytest

import channels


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
    module._download_file = Mock(return_value=b"contents")
    yield module
    module.stop_slack()


def poll(slack, name):
    file = {"name": name, "url_private": "https://files.slack.com/file", "size": 8}
    message = {"subtype": "file_share", "user": "U1", "files": [file]}
    slack._api_call = Mock(return_value={"messages": [message]})
    slack._poll_channel("C1")
    return channels.commChannelReceive()


def test_same_name_attachments_are_private_and_readable(slack, tmp_path):
    assert not list(tmp_path.iterdir())
    slack._download_file.side_effect = [b"first", b"second"]
    paths = []
    for _ in range(2):
        message = poll(slack, "../report.txt")
        assert "[ATTACHMENT: ../report.txt |" in message
        path = Path(re.search(r"\[SAVED: ([^\]]+)\]", message)[1])
        assert path.resolve().parent.parent == tmp_path.resolve()
        assert path.suffix == ".txt"
        assert "report" not in path.name
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        paths.append(path)

    first, second = paths
    assert first != second
    assert first.parent == second.parent
    assert stat.S_IMODE(first.parent.stat().st_mode) == 0o700
    assert [first.read_bytes(), second.read_bytes()] == [b"first", b"second"]
    slack.stop_slack()
    assert not first.parent.exists()


def test_next_save_removes_only_expired_attachments(slack):
    expired = Path(slack._save_attachment("old.txt", b"old"))
    recent = Path(slack._save_attachment("recent.txt", b"recent"))
    old_time = time.time() - slack._ATTACHMENT_TTL_SECONDS - 1
    os.utime(expired, (old_time, old_time))

    new = Path(slack._save_attachment("new.txt", b"new"))
    assert not expired.exists()
    assert recent.read_bytes() == b"recent"
    assert new.read_bytes() == b"new"


def test_cleanup_error_does_not_block_new_attachment(slack, monkeypatch):
    expired = Path(slack._save_attachment("old.txt", b"old"))
    old_time = time.time() - slack._ATTACHMENT_TTL_SECONDS - 1
    os.utime(expired, (old_time, old_time))
    with monkeypatch.context() as patch:
        unlink = Mock(side_effect=PermissionError("busy"))
        patch.setattr(slack.os, "unlink", unlink)
        new = Path(slack._save_attachment("new.txt", b"new"))
        unlink.assert_called_once_with(str(expired))
    assert new.read_bytes() == b"new"


def test_failed_write_removes_partial_file(slack, tmp_path, monkeypatch):
    create_file = slack.tempfile.NamedTemporaryFile

    def failing_file(**kwargs):
        assert not slack._msg_lock.locked()
        fh = create_file(**kwargs)
        fh.write(b"partial")
        fh.write = Mock(side_effect=OSError("disk full"))
        return fh

    monkeypatch.setattr(slack.tempfile, "NamedTemporaryFile", failing_file)
    message = poll(slack, "broken.txt")
    assert "[ATTACHMENT DOWNLOAD FAILED: broken.txt disk full]" in message
    assert "[SAVED:" not in message
    assert not any(path.is_file() for path in tmp_path.rglob("*"))


def test_download_finishing_after_stop_does_not_recreate_directory(slack, tmp_path):
    def download(url, timeout):
        slack.stop_slack()
        return b"late"

    slack._download_file = download
    assert "[SAVED:" not in poll(slack, "late.txt")
    assert not list(tmp_path.iterdir())


def test_download_error_still_advances_offset(slack):
    slack._download_file.side_effect = TimeoutError("timed out")
    file = {"name": "a.txt", "url_private": "https://files.slack.com/file", "size": 8}
    message = {"subtype": "file_share", "user": "U1", "ts": "2.0", "files": [file]}
    slack._api_call = Mock(return_value={"messages": [message]})

    slack._poll_channel("C1")

    assert "[ATTACHMENT DOWNLOAD FAILED, NO DATA: a.txt]" in channels.commChannelReceive()
    assert slack._channel_offsets["C1"] == "2.0"
