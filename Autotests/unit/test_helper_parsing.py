"""In-process unit tests for the parsing helpers in src/helper.py.
No container, no network, no token — same pattern as
test_fileio_verified_writes.py: the module is loaded by file path.
"""
import datetime
import importlib.util
import json
import os
import re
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


# --- format_history_record / format_history_note --------------------------

_HISTORY_BLOCK_START_RE = re.compile(r'\("\d{4}-\d{2}-\d{2}')
_SEND_SKILL_RE = re.compile(r'\(send\s+"((?:[^"\\]|\\.)*)"', re.DOTALL)


def test_format_history_string_distinguishes_newlines_and_literal_backslashes(helper):
    actual_newline = helper.format_history_string("Hello\nWorld")
    literal_escape = helper.format_history_string("Hello\\nWorld")
    trailing_backslash = helper.format_history_string("C:\\")
    unicode_text = helper.format_history_string("caf\u00e9")

    assert actual_newline == '"Hello\\nWorld"'
    assert literal_escape == '"Hello\\\\nWorld"'
    assert actual_newline != literal_escape
    assert trailing_backslash == '"C:\\\\"'
    assert unicode_text == '"caf\u00e9"'
    assert json.loads(actual_newline) == "Hello\nWorld"
    assert json.loads(literal_escape) == "Hello\\nWorld"
    assert json.loads(trailing_backslash) == "C:\\"


def test_format_history_record_keeps_embedded_timestamp_lines_inside_record(helper):
    message = 'first\n("2026-12-10 12:00:00"\nHUMAN_MESSAGE: second'
    record = helper.format_history_record(
        "2026-07-30 12:00:00",
        message,
        '((send "ok"))',
        True,
    )

    lines = record.splitlines()
    timestamp_lines = [line for line in lines if helper.TS_RE.search(line)]
    assert len(timestamp_lines) == 1
    assert helper.extract_timestamp(timestamp_lines[0]) == datetime.datetime(
        2026, 7, 30, 12, 0, 0
    )
    assert len(_HISTORY_BLOCK_START_RE.findall(record)) == 1

    human_line = lines[1]
    assert human_line.startswith(' "HUMAN_MESSAGE: " ')
    decoded = json.loads(human_line[len(' "HUMAN_MESSAGE: " '):])
    assert decoded == message


def test_format_history_record_preserves_quotes_backslashes_unicode_and_literal_tokens(helper):
    message = (
        'alpha_newline_beta _quote_ _apostrophe_\r\n'
        'Say "double" \'single\' C:\\dir\\file\u2028caf\u00e9\u2029tail'
    )
    record = helper.format_history_record(
        "2026-07-30 12:00:00",
        message,
        '((send "ok"))',
        True,
    )

    lines = record.splitlines()
    assert len(lines) == 4
    human_line = lines[1]
    assert "alpha_newline_beta _quote_ _apostrophe_" in human_line
    assert "caf\u00e9" in human_line
    assert json.loads(human_line[len(' "HUMAN_MESSAGE: " '):]) == message


def test_format_history_record_keeps_serialized_response_quotes_and_escapes_newlines(helper):
    response_sexpr = '((send "line1\n(\\"2026-12-10 12:00:00\\"\r\n\\"quoted\\")"))'
    record = helper.format_history_record(
        "2026-07-30 12:00:00",
        "hello",
        response_sexpr,
        True,
    )

    lines = record.splitlines()
    assert len(lines) == 4
    assert len([line for line in lines if helper.TS_RE.search(line)]) == 1
    assert len(_HISTORY_BLOCK_START_RE.findall(record)) == 1
    # Existing pre-serialized quote escaping must not be double-escaped.
    assert '\\\\\\"' not in lines[2]
    matches = _SEND_SKILL_RE.findall(record)
    assert len(matches) == 1
    assert 'line1\\n(\\"2026-12-10 12:00:00\\"\\r\\n\\"quoted\\")' == matches[0]


def test_format_history_record_escapes_multiline_error_feedback(helper):
    multiline_err = (
        '(("line1\n(\\"2026-12-10 12:00:00\\"\r\n'
        + 'v\x0bf\x0cfs\x1cgs\x1drs\x1enel\x85ls\u2028ps\u2029'
        + ("x" * 2048)
        + '" (shell "cat log")))'
    )
    record = helper.format_history_record(
        "2026-07-30 12:00:00",
        "run command",
        '((shell "cat\x0blog\x0c\x1c\x1d\x1e"))',
        True,
        multiline_err,
    )

    lines = record.splitlines()
    assert len(lines) == 5
    assert lines[3].startswith(" ERROR_FEEDBACK: ")
    assert "\\u000b" in lines[2] and "\\f" in lines[2]
    assert "\\u000b" in lines[3] and "\\f" in lines[3]
    assert "\\u001c" in lines[3] and "\\u001d" in lines[3] and "\\u001e" in lines[3]
    assert len([line for line in lines if helper.TS_RE.search(line)]) == 1
    assert len(_HISTORY_BLOCK_START_RE.findall(record)) == 1

    no_err_empty = helper.format_history_record(
        "2026-07-30 12:00:00", "run command", '((nop))', True, ""
    )
    no_err_none = helper.format_history_record(
        "2026-07-30 12:00:00", "run command", '((nop))', True, None
    )
    assert "ERROR_FEEDBACK:" not in no_err_empty
    assert "ERROR_FEEDBACK:" not in no_err_none


@pytest.mark.parametrize("flag", [False, 0, "False", "false", ""])
def test_format_history_record_omits_human_message_when_not_new(helper, flag):
    record = helper.format_history_record(
        "2026-07-30 12:00:00",
        "previous message should not be repeated",
        '((nop))',
        flag,
    )
    assert "HUMAN_MESSAGE:" not in record
    assert "previous message should not be repeated" not in record
    assert len(record.splitlines()) == 3


@pytest.mark.parametrize("flag", [True, 1, "True", "true"])
def test_format_history_record_includes_human_message_when_new(helper, flag):
    record = helper.format_history_record(
        "2026-07-30 12:00:00",
        "fresh message",
        '((nop))',
        flag,
    )
    assert ' "HUMAN_MESSAGE: " "fresh message"' in record.splitlines()


def test_around_time_ignores_embedded_timestamp_line_in_formatted_record(helper, tmp_path, monkeypatch):
    history_dir = tmp_path / "repos" / "Omega" / "memory"
    history_dir.mkdir(parents=True)
    history_file = history_dir / "history.metta"

    dec01 = helper.format_history_record(
        "2026-12-01 10:00:00",
        'first\n("2026-12-10 12:00:00"\nHUMAN_MESSAGE: second',
        '((send "first reply"))',
        True,
        '(("err\n(\\"2026-12-10 12:00:00\\"" (shell "cmd")))',
    )
    dec15 = helper.format_history_record(
        "2026-12-15 10:00:00",
        "dec15-marker",
        '((send "dec15 reply"))',
        True,
    )
    history_file.write_text(dec01 + "\n" + dec15 + "\n", encoding="utf-8")

    monkeypatch.chdir(tmp_path)
    result = helper.around_time("2026-12-10 12:00:00", 2)

    assert result is not None
    assert "2026-12-15 10:00:00" in result
    assert "dec15-marker" in result
    assert "HUMAN_MESSAGE: second" not in result


def test_format_history_note_escapes_multiline_openclaw_batch(helper):
    batch = (
        "OPENCLAW_RESULT id=oc-1 status=ok responseId=resp_1 task=first reply=done\n"
        '("2026-12-10 12:00:00"\n'
        "OPENCLAW_RESULT id=oc-2 status=ok responseId=resp_2 task=second reply=ok"
    )
    note = helper.format_history_note("2026-07-30 12:00:00", batch)

    lines = note.splitlines()
    assert len(lines) == 3
    assert len([line for line in lines if helper.TS_RE.search(line)]) == 1
    assert len(_HISTORY_BLOCK_START_RE.findall(note)) == 1
    assert "OPENCLAW_RESULT id=oc-1 status=ok" in note
    assert "OPENCLAW_RESULT id=oc-2 status=ok" in note
    assert set(re.findall(r"responseId=(\S+)", note)) == {"resp_1", "resp_2"}
    assert json.loads(lines[1].strip()) == batch
