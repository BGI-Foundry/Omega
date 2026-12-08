"""In-process unit tests for the parsing helpers in src/helper.py.
No container, no network, no token — same pattern as
test_fileio_verified_writes.py: the module is loaded by file path.
"""
import datetime
import importlib.util
import json
import os
import sys

import pytest

_REPO_ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", ".."))
_HELPER_PATH = os.path.join(_REPO_ROOT, "src", "helper.py")

# helper.py does `from src.logger import get_logger` (repo-root package) at import time.
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)


def _load_helper():
    spec = importlib.util.spec_from_file_location("helper_under_test", _HELPER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def helper():
    return _load_helper()


# --- normalize_string -----------------------------------------------------

def test_normalize_string_decodes_bytes(helper):
    assert helper.normalize_string(b"abc") == "abc"


def test_normalize_string_passes_through_str(helper):
    assert helper.normalize_string("abc") == "abc"


def test_normalize_string_drops_invalid_utf8_instead_of_raising(helper):
    assert helper.normalize_string(b"a\xffb") == "ab"


def test_normalize_string_stringifies_non_text(helper):
    assert helper.normalize_string(123) == "123"


def test_normalize_string_preserves_multiline_quotes_and_literal_tokens(helper):
    text = 'Line 1 "double" \'single\'\nLine 2: _newline_ _quote_ _apostrophe_'
    assert helper.normalize_string(text) == text


# --- extract_timestamp ----------------------------------------------------

def test_extract_timestamp_parses_leading_history_stamp(helper):
    assert helper.extract_timestamp('("2026-07-30 12:00:00" foo)') == datetime.datetime(
        2026, 7, 30, 12, 0, 0
    )


def test_extract_timestamp_returns_none_when_absent(helper):
    assert helper.extract_timestamp("no timestamp here") is None


# --- around_time ----------------------------------------------------------

def test_around_time_reads_multiline_entry_with_quotes_and_literal_tokens(helper, tmp_path, monkeypatch):
    history_dir = tmp_path / "repos" / "Omega" / "memory"
    history_dir.mkdir(parents=True)
    history_file = history_dir / "history.metta"
    history_file.write_text(
        '("2026-07-30 12:00:00" \n'
        ' "HUMAN_MESSAGE: " "alpha_newline_beta _quote_ _apostrophe_\n'
        'line 2 with \\"quotes\\" and \'apostrophes\'" \n'
        ' (("send" "ok")) \n)\n',
        encoding="utf-8",
    )

    monkeypatch.chdir(tmp_path)
    result = helper.around_time("2026-07-30 12:00:00", 5)

    assert result is not None
    assert "alpha_newline_beta _quote_ _apostrophe_" in result
    assert 'line 2 with \\"quotes\\" and \'apostrophes\'' in result
