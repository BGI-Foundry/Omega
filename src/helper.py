import json
import os
import re
import subprocess
from collections import deque
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

try:
    from src.logger import get_logger
except ModuleNotFoundError:  # running this file directly as a script
    from logger import get_logger

logger = get_logger(__name__)

TS_RE = re.compile(r'^\("(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})"')

_HISTORY_LINE_ESCAPES = str.maketrans({
    "\r": "\\r",
    "\n": "\\n",
    "\x0b": "\\u000b",
    "\x0c": "\\f",
    "\x1c": "\\u001c",
    "\x1d": "\\u001d",
    "\x1e": "\\u001e",
    "\x85": "\\u0085",
    "\u2028": "\\u2028",
    "\u2029": "\\u2029",
})


def _escape_history_line(text) -> str:
    """Keep a pre-serialized history field on a single line without altering quotes."""
    return normalize_string(text).translate(_HISTORY_LINE_ESCAPES)


def format_history_string(text) -> str:
    """Serialize a plain string field as a single-line double-quoted literal."""
    return json.dumps(normalize_string(text), ensure_ascii=False).translate(_HISTORY_LINE_ESCAPES)


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return bool(value)


def format_history_record(
    timestamp,
    last_message,
    response_sexpr,
    has_new_message,
    error_sexpr="",
) -> str:
    """Format one timestamped history.metta S-expression record.

    Plain string fields (`timestamp`, `last_message`) are JSON-quoted with
    `ensure_ascii=False` so quotes, backslashes, and line breaks remain inside
    a single-line string literal. Pre-serialized S-expression fields
    (`response_sexpr`, `error_sexpr`, formatted by `format_history_sexpr`)
    keep their string escaping and still escape any raw line breaks as a
    safeguard.
    """
    lines = [f"({format_history_string(timestamp)}"]
    if _as_bool(has_new_message):
        lines.append(f' "HUMAN_MESSAGE: " {format_history_string(last_message)}')
    lines.append(f" {_escape_history_line(response_sexpr)}")
    if error_sexpr:
        err = _escape_history_line(error_sexpr)
        if err:
            lines.append(f" ERROR_FEEDBACK: {err}")
    lines.append(")")
    return "\n".join(lines)


def format_history_note(timestamp, text) -> str:
    """Format one timestamped history.metta S-expression carrying a plain text note."""
    return "\n".join([
        f"({format_history_string(timestamp)}",
        f" {format_history_string(text)}",
        ")",
    ])

def extract_timestamp(line):
    m = TS_RE.search(line)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
    except ValueError as e:
        logger.error(f"Line does not carry a parsable timestamp: {e}")
        return None

def around_time(needle_time_str, k):
    needle_time_str = needle_time_str.replace(r'\"', '').replace('"', '').strip()
    filename = "repos/Omega/memory/history.metta"
    target = datetime.strptime(needle_time_str, "%Y-%m-%d %H:%M:%S")
    best_lineno = None
    best_line = None
    best_diff = None
    buffer = []
    best_idx = None
    with open(filename, "r", encoding="utf-8", errors="replace") as f:
        for lineno, line in enumerate(f, 1):
            buffer.append((lineno, line))
            ts = extract_timestamp(line)
            if ts is None:
                continue
            diff = abs((ts - target).total_seconds())
            if best_diff is None or diff < best_diff:
                best_diff = diff
                best_lineno = lineno
                best_line = line
                best_idx = len(buffer) - 1
    if best_lineno is None:
        return
    start = max(0, best_idx - k)
    end = min(len(buffer), best_idx + k + 1)
    ret = ""
    for lineno, line in buffer[start:end]:
        ret += f"{lineno}:{line}"
    return ret

def normalize_string(x):
    try:
        if isinstance(x, bytes):
            return x.decode("utf-8", errors="ignore")
        return str(x).encode("utf-8", errors="ignore").decode("utf-8", errors="ignore")
    except Exception as e:
        logger.debug(f"Could not normalize value, using its plain string form: {e}")
        return str(x)

def joinPath(parts):
    return os.path.join(*parts)

def projectRootDirectory():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def omega_version(repo_root: str | os.PathLike | None = None) -> str:
    """Return the bare checkout version, or "unknown" when it cannot be determined."""
    root = Path(repo_root) if repo_root is not None else Path(projectRootDirectory())

    try:
        # Prevent `git -C` from walking up to a parent repository such as /PeTTa.
        if not (root / ".git").exists():
            raise FileNotFoundError
        result = subprocess.run(
            ["git", "-C", str(root), "describe", "--tags", "--dirty", "--always"],
            check=False,
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
        )
        if result.returncode == 0:
            version = result.stdout.strip()
            if version:
                return version
    except (OSError, subprocess.TimeoutExpired):
        pass

    try:
        version = (root / "version").read_text(encoding="utf-8").strip()
        if version:
            return version
    except OSError:
        pass

    return "unknown"


def test_omega_version():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        assert omega_version(root) == "unknown"

        (root / "version").write_text("v1.2.3-4-g1234567\n", encoding="utf-8")
        assert omega_version(root) == "v1.2.3-4-g1234567"

if __name__ == "__main__":
    test_omega_version()
