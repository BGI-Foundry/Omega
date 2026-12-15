import http.client
import json
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

import auth
from src.logger import get_logger
from delivery_queue import PendingMessages
import channels
from config import config_get_by_key

logger = get_logger(__name__)

_running = False
_inbox = []
_msg_lock = threading.Lock()
_state_lock = threading.Lock()
_attachments = set()
_ATTACHMENT_TTL_SECONDS = 3600
# Leave room for other users of the launcher's 64 MiB temporary filesystem.
_ATTACHMENT_BUDGET_BYTES = 48 * 1024 * 1024
_MIN_TEMP_FREE_BYTES = 8 * 1024 * 1024

_bot_token = ""
_channel_id = ""
_poll_interval = 10
_bot_user_id = ""
_connected = False
_user_cache = {}
_channel_offsets = {}
# Only the message currently blocking a channel needs retry state.
_download_failures = {}
_MAX_DOWNLOAD_FAILURES = 3
_channel_name_cache = {}
_auto_bind_channels = []
_auto_bind_index = 0
_auto_bind_last_refresh = 0.0

_authenticated_user_id = None
_rate_limit_until = 0.0
_AUTO_BIND_REFRESH_INTERVAL = 300
_outbox = PendingMessages()

_SL_URL = "https://slack.com"

SL_MAX_FILE_SIZE_MB = int(config_get_by_key("SL_MAX_FILE_SIZE_MB", 5))
SL_MAX_FILE_SIZE_BYTES = SL_MAX_FILE_SIZE_MB * 1024 * 1024

class _SlackRateLimitError(Exception):
    def __init__(self, retry_after):
        super().__init__(f"Slack rate limited (retry after {retry_after}s)")
        self.retry_after = retry_after


_URL_DISPLAY_RE = re.compile(r"<[^|>\s]+\|([^>]*)>")
_URL_BARE_RE = re.compile(r"<([^>\s]+)>")


def _slack_unwrap(text):
    """Reverse Slack's outgoing auto-formatting so downstream layers see the original text."""
    if not text:
        return text
    text = _URL_DISPLAY_RE.sub(r"\1", text)
    text = _URL_BARE_RE.sub(r"\1", text)
    text = text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    return text

def _download_file(url, timeout=30):
    global _bot_token
    # Only use genuine Slack file URLs.
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "https" and parsed.netloc in {"files.slack.com", "slack-files.com"}:
        pass
    else:
        logger.warning(f"Refusing unexpected Slack file URL: {url}")
        return None
    proxy = auth.get_proxy_url()
    if proxy:
        # Route private Slack file downloads through the local nginx credential proxy.
        # Preserve the original Slack path while switching to the local proxy endpoint.
        download_url = f"{proxy}/slack-files{parsed.path}"
        if parsed.query:
            download_url += f"?{parsed.query}"
        logger.info(f"Downloading Slack attachment using proxy: {download_url}")
        req = urllib.request.Request(download_url, method="GET")
    else:
        # Direct mode requires the real Slack bot token.
        if not _bot_token:
            logger.warning("Slack bot token is not available")
            return None
        logger.info(f"Downloading Slack attachment directly: {url}")
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {_bot_token}"}, method="GET")
    # Fetch the attachment and reject login/error HTML returned in place of file data.
    with urllib.request.urlopen(req, timeout=timeout) as response:
        content_type = response.headers.get("Content-Type", "").lower()
        if "text/html" in content_type:
            logger.warning(f"Slack file download returned HTML instead of file data: {url}")
            return None
        data = response.read(SL_MAX_FILE_SIZE_BYTES + 1)
        length = response.headers.get("Content-Length", "")
        if len(data) <= SL_MAX_FILE_SIZE_BYTES and length.isdecimal() and len(data) < int(length):
            raise OSError("Incomplete Slack attachment download")
        return data


@dataclass(eq=False)
class _Attachment:
    directory: tempfile.TemporaryDirectory
    size: int
    expires_at: float | None = None  # Set when the agent receives the message.


def _cleanup_attachment(attachment):
    # Called under _msg_lock. Failed removals still consume the storage budget.
    try:
        attachment.directory.cleanup()
    except OSError:
        attachment.expires_at = 0
        logger.exception("Failed to clean up Slack attachment")
    else:
        _attachments.discard(attachment)


def _cleanup_expired(now):
    for attachment in list(_attachments):
        if attachment.expires_at is not None and attachment.expires_at <= now:
            _cleanup_attachment(attachment)


def _save_attachment(name, data):
    # Keep only a simple extension for tools that infer the file type from it.
    suffix = os.path.splitext(name)[1]
    if not re.fullmatch(r"\.[a-zA-Z0-9]{1,16}", suffix):
        suffix = ""
    with _msg_lock:
        if not _running:
            raise OSError("Slack adapter stopped during download")
        _cleanup_expired(time.monotonic())
        used = sum(item.size for item in _attachments)
        if used + len(data) > _ATTACHMENT_BUDGET_BYTES:
            raise OSError("Slack attachment storage limit reached")
        if shutil.disk_usage(tempfile.gettempdir()).free < len(data) + _MIN_TEMP_FREE_BYTES:
            raise OSError("Insufficient temporary storage")
        directory = tempfile.TemporaryDirectory(prefix="omega-slack-")
        attachment = _Attachment(directory, len(data))
        _attachments.add(attachment)
        try:
            with tempfile.NamedTemporaryFile(dir=directory.name, suffix=suffix, delete=False) as fh:
                fh.write(data)
            return attachment, fh.name
        except Exception:
            _cleanup_attachment(attachment)
            raise


def _set_last(msg, attachments=(), text_only=None):
    with _msg_lock:
        if text_only is None:
            text_only = msg
        if not _running:
            # A download may have finished after stop_slack().
            for attachment in attachments:
                _cleanup_attachment(attachment)
            msg, attachments = text_only, ()
        if msg:
            _inbox.append((msg, text_only, attachments))


def getLastMessage():
    with _msg_lock:
        # The agent may use a file over several iterations, including empty polls.
        now = time.monotonic()
        _cleanup_expired(now)
        messages = []
        for msg, _, attachments in _inbox:
            messages.append(msg)
            for attachment in attachments:
                attachment.expires_at = now + _ATTACHMENT_TTL_SECONDS
        _inbox.clear()
        return " | ".join(messages)


def _parse_auth_candidate(msg):
    text = msg.strip()
    lower = text.lower()
    if lower.startswith("auth "):
        return text[5:].strip()
    if lower.startswith("/auth "):
        return text[6:].strip()
    return text

def _is_auth_command(msg):
    lower = msg.strip().lower()
    return lower.startswith("auth ") or lower.startswith("/auth ")

def _channel_label(channel_id):
    with _state_lock:
        label = _channel_name_cache.get(channel_id)
    return label or channel_id


def _is_allowed_message(channel_id, user_id, msg):
    global _channel_id, _authenticated_user_id
    with _state_lock:
        if _channel_id and channel_id != _channel_id:
            return "ignore"
        if not auth.is_auth_enabled():
            if not _channel_id:
                _bind_label = _channel_name_cache.get(channel_id, channel_id)
                logger.info(f"Auto-bound to channel {_bind_label}")
                _channel_id = channel_id
            return "allow"
        if _authenticated_user_id is not None:
            return "allow" if user_id == _authenticated_user_id else "ignore"
        auth_candidate = _parse_auth_candidate(msg) if _is_auth_command(msg) else None
        user_id_check = auth.authenticate_channel_user('SLACK', user_id, auth_candidate)
        if user_id_check in ["auth_bound", "allow"]:
            _authenticated_user_id = user_id
            _channel_id = channel_id
            return user_id_check
        else:
            return "ignore"


def _parse_retry_after(value):
    try:
        seconds = int(str(value).strip())
        return max(1, seconds)
    except Exception as e:
        logger.warning(f"Malformed Retry-After value {value!r}, backing off 60s: {e}")
        return 60


def _set_rate_limit_backoff(seconds):
    global _rate_limit_until
    until = time.time() + max(1, int(seconds))
    with _state_lock:
        if until > _rate_limit_until:
            _rate_limit_until = until


def _wait_for_rate_limit_window():
    with _state_lock:
        wait = _rate_limit_until - time.time()
    if wait > 0:
        time.sleep(wait)


def _api_call(method, params=None, timeout=30):
    global _SL_URL, _bot_token

    if not _bot_token:
        raise RuntimeError("Slack adapter not initialized")

    params = params or {}
    body = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(
        f"{_SL_URL}/api/{method}",
        data=body,
        headers={
            "Authorization": f"Bearer {_bot_token}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )

    _wait_for_rate_limit_window()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", errors="ignore"))
            response_headers = response.headers
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            retry_after = _parse_retry_after(exc.headers.get("Retry-After"))
            _set_rate_limit_backoff(retry_after)
            raise _SlackRateLimitError(retry_after) from exc
        raise

    if not payload.get("ok"):
        err = payload.get("error", f"{method} failed")
        if err == "ratelimited":
            retry_after = _parse_retry_after(response_headers.get("Retry-After"))
            _set_rate_limit_backoff(retry_after)
            raise _SlackRateLimitError(retry_after)
        raise RuntimeError(err)

    return payload


def _get_display_name(user_id):
    with _state_lock:
        cached = _user_cache.get(user_id)
    if cached:
        return cached

    name = user_id
    try:
        payload = _api_call("users.info", {"user": user_id}, timeout=15)
        user = payload.get("user") or {}
        profile = user.get("profile") or {}

        display_name = str(profile.get("display_name", "")).strip()
        real_name = str(profile.get("real_name", "")).strip()
        username = str(user.get("name", "")).strip()

        if display_name:
            name = display_name
        elif real_name:
            name = real_name
        elif username:
            name = username
    except Exception as exc:
        logger.warning(f"Could not resolve user {user_id}: {exc}")

    with _state_lock:
        _user_cache[user_id] = name
    return name


def _cache_channel(channel):
    channel_id = str(channel.get("id", "")).strip()
    if not channel_id:
        return
    channel_name = str(channel.get("name", "")).strip()
    label = f"#{channel_name}" if channel_name else channel_id
    with _state_lock:
        _channel_name_cache[channel_id] = label


def _initialize_identity():
    global _bot_user_id
    payload = _api_call("auth.test", timeout=15)
    bot_user_id = str(payload.get("user_id", "")).strip()
    with _state_lock:
        _bot_user_id = bot_user_id


def _validate_channel():
    payload = _api_call("conversations.info", {"channel": _channel_id}, timeout=15)
    channel = payload.get("channel") or {}
    _cache_channel(channel)
    channel_name = str(channel.get("name", "")).strip()
    if channel_name:
        logger.info(f"Channel ready: #{channel_name}")
    else:
        logger.info(f"Channel ready: {_channel_id}")


def _list_joined_channels():
    channels = []
    cursor = ""
    while True:
        params = {
            "types": "public_channel,private_channel",
            "exclude_archived": "true",
            "limit": 200,
        }
        if cursor:
            params["cursor"] = cursor

        payload = _api_call("conversations.list", params=params, timeout=20)
        for channel in payload.get("channels") or []:
            if not channel.get("is_member"):
                continue
            channel_id = str(channel.get("id", "")).strip()
            if not channel_id:
                continue
            _cache_channel(channel)
            channels.append(channel_id)

        metadata = payload.get("response_metadata") or {}
        cursor = str(metadata.get("next_cursor", "")).strip()
        if not cursor:
            break
    return channels


def _initialize_cursor_for_channel(channel_id):
    try:
        payload = _api_call(
            "conversations.history",
            {"channel": channel_id, "limit": 1},
            timeout=15,
        )
        messages = payload.get("messages") or []
        ts = ""
        if messages:
            ts = str(messages[0].get("ts", "")).strip()
        with _state_lock:
            _channel_offsets[channel_id] = ts
    except Exception as exc:
        logger.warning(f"Could not initialize cursor for {_channel_label(channel_id)}: {exc}")


def _initialize_auto_bind_cursors():
    channels = _refresh_auto_bind_channels(force=True)
    if not channels:
        logger.warning("Auto-bind waiting: no joined channels visible yet.")
    else:
        logger.info(f"Auto-bind watching {len(channels)} joined channel(s).")


def _refresh_auto_bind_channels(force=False):
    global _auto_bind_channels, _auto_bind_last_refresh, _auto_bind_index
    now = time.time()
    with _state_lock:
        cached = list(_auto_bind_channels)
        last_refresh = _auto_bind_last_refresh

    if (not force) and cached and (now - last_refresh) < _AUTO_BIND_REFRESH_INTERVAL:
        return cached

    channels = _list_joined_channels()
    with _state_lock:
        _auto_bind_channels = channels
        _auto_bind_last_refresh = now
        if _auto_bind_index >= len(channels):
            _auto_bind_index = 0
    return channels


def _next_auto_bind_channel():
    global _auto_bind_index
    with _state_lock:
        if not _auto_bind_channels:
            return ""
        channel_id = _auto_bind_channels[_auto_bind_index]
        _auto_bind_index = (_auto_bind_index + 1) % len(_auto_bind_channels)
    return channel_id


def _poll_channel(channel_id):
    params = {"channel": channel_id, "limit": 15}
    with _state_lock:
        oldest = _channel_offsets.get(channel_id, "")
    if oldest:
        params["oldest"] = oldest
        params["inclusive"] = "false"

    payload = _api_call("conversations.history", params=params, timeout=30)
    messages = payload.get("messages") or []
    if not messages:
        return

    for message in sorted(messages, key=lambda m: float(m.get("ts", 0.0))):
        if not _running:
            break
        # Commit each completed message so a network retry won't replay earlier ones.
        _process_message(channel_id, message)
        ts = str(message.get("ts", "")).strip()
        if ts:
            with _state_lock:
                _channel_offsets[channel_id] = ts


def _process_message(channel_id, message):
    if message.get("subtype") and message.get("subtype") != "file_share":
        return
    text = _slack_unwrap(str(message.get("text", "")).strip())
    files = message.get("files") or []
    user_id = str(message.get("user", "")).strip()
    if not user_id or (not text.strip() and not files):
        return
    with _state_lock:
        if _bot_user_id and user_id == _bot_user_id:
            return

    state = _is_allowed_message(channel_id, user_id, text)
    display_name = _get_display_name(user_id)
    if state == "auth_bound":
        send_message(f"Authentication successful for {display_name}.")
    if state != "allow":
        return

    prefix = f"<@{user_id}> ({display_name}): "
    attachments = []
    ts = message.get("ts")
    with _state_lock:
        failed_ts, failures = _download_failures.pop(channel_id, (None, {}))
    if ts != failed_ts:
        failures = {}
    try:
        lines = [text] if text else []
        for index, file in enumerate(files):
            if not _running:
                break
            file_key = file.get("id") or index
            lines.extend(_attachment_info(file, attachments, failures, file_key))
        _set_last(prefix + "\n".join(lines), attachments, prefix + text if text else "")
    except Exception:
        # A later download failed. Discard this message's partial work before retry.
        if failures:
            with _state_lock:
                _download_failures[channel_id] = (ts, failures)
        with _msg_lock:
            for attachment in attachments:
                _cleanup_attachment(attachment)
        raise


def _attachment_info(file, attachments, failures, file_key):
    name = file.get("name") or "unknown"
    url = file.get("url_private_download") or file.get("url_private", "")
    mime = file.get("mimetype", "")
    size = file.get("size") or 0
    yield f"[ATTACHMENT: {name} | {mime} | {size} bytes | {url}]"
    if not url:
        yield f"[ATTACHMENT DOWNLOAD BAD URL, FAILED: {name} url: {url}]"
        return
    if size > SL_MAX_FILE_SIZE_BYTES:
        yield f"[ATTACHMENT DOWNLOAD SIZE TOO LARGE, FAILED: {name} Size: {size}]"
        return

    # A retry for another attachment must not restart an exhausted download.
    count = failures.get(file_key, 0)
    exhausted = f"[ATTACHMENT DOWNLOAD FAILED: {name} after {_MAX_DOWNLOAD_FAILURES} failures]"
    if count >= _MAX_DOWNLOAD_FAILURES:
        yield exhausted
        return
    try:
        data = _download_file(url, timeout=30)
    except (OSError, http.client.HTTPException) as exc:
        if isinstance(exc, urllib.error.HTTPError):
            exc.close()
            if 400 <= exc.code < 500 and exc.code not in (408, 429):
                yield f"[ATTACHMENT DOWNLOAD FAILED: {name} HTTP {exc.code}]"
                return
        failures[file_key] = count + 1
        if failures[file_key] < _MAX_DOWNLOAD_FAILURES:
            raise
        logger.warning("Slack attachment download retry limit reached: %s", exc)
        yield exhausted
        return
    if not data:
        yield f"[ATTACHMENT DOWNLOAD FAILED, NO DATA: {name}]"
        return
    if len(data) > SL_MAX_FILE_SIZE_BYTES:
        yield f"[ATTACHMENT DOWNLOAD SIZE TOO LARGE, FAILED: {name}]"
        return
    try:
        attachment, tmp_path = _save_attachment(name, data)
    except OSError as exc:
        logger.warning("Failed to save Slack attachment: %s", exc)
        yield f"[ATTACHMENT DOWNLOAD FAILED: {name} {exc}]"
        return
    attachments.append(attachment)
    yield f"[SAVED: {tmp_path}]"


def _ready_to_send():
    with _state_lock:
        return bool(_bot_token and _channel_id)


def _deliver_outbound(chunk):
    with _state_lock:
        target_channel = _channel_id
    if not target_channel:
        raise RuntimeError("Slack channel is not bound")
    _api_call(
        "chat.postMessage",
        {"channel": target_channel, "text": chunk},
        timeout=15,
    )


def _flush_outbox():
    try:
        _outbox.flush(_deliver_outbound, _ready_to_send)
    except Exception as exc:
        logger.warning(f"Slack send failed; retaining queued message: {exc}")


def _poll_loop():
    global _connected
    logger.info("Polling started")

    while _running:
        try:
            with _state_lock:
                bound_channel = _channel_id

            if bound_channel:
                with _state_lock:
                    known = bound_channel in _channel_offsets
                if not known:
                    _initialize_cursor_for_channel(bound_channel)
                    _connected = True
                else:
                    _poll_channel(bound_channel)
            else:
                channels = _refresh_auto_bind_channels()
                if not channels:
                    channels = _refresh_auto_bind_channels(force=True)
                channel_id = _next_auto_bind_channel()
                if channel_id:
                    with _state_lock:
                        known = channel_id in _channel_offsets
                    if not known:
                        _initialize_cursor_for_channel(channel_id)
                        _connected = True
                    else:
                        _poll_channel(channel_id)

            _connected = True
            _flush_outbox()
        except _SlackRateLimitError as exc:
            _connected = False
            logger.warning(f"Rate limited. Backing off for {exc.retry_after}s.")
        except Exception as exc:
            _connected = False
            logger.warning(f"Poll error: {exc}")

        time.sleep(max(1, int(_poll_interval)))

    _connected = False
    logger.info("Polling stopped")


def start_slack(channel_id, poll_interval=60):
    global _running, _bot_token, _channel_id, _poll_interval, _connected
    global _rate_limit_until, _auto_bind_channels, _auto_bind_index, _auto_bind_last_refresh
    global _SL_URL

    proxy = auth.get_proxy_url()
    if proxy:
        _SL_URL = f"{proxy}/slack"
        _bot_token = "proxy"
    else:
        _bot_token = os.environ.get("SL_BOT_TOKEN", "").strip()
        if not _bot_token:
            raise ValueError("SL_BOT_TOKEN is required")

    _channel_id = str(channel_id).strip()

    try:
        _poll_interval = min(60, int(poll_interval))
    except Exception as e:
        logger.warning(f"Invalid poll_interval {poll_interval!r}, falling back to 60: {e}")
        _poll_interval = 60

    with _state_lock:
        _user_cache.clear()
        _channel_offsets.clear()
        _download_failures.clear()
        _channel_name_cache.clear()
    _auto_bind_channels = []
    _auto_bind_index = 0
    _auto_bind_last_refresh = 0.0
    _rate_limit_until = 0.0
    _connected = False
    _initialize_identity()
    if _channel_id:
        _validate_channel()
        _initialize_cursor_for_channel(_channel_id)
    else:
        logger.info("Starting adapter in auto-bind mode (channel not configured).")
        _initialize_auto_bind_cursors()

    _running = True
    logger.info(f"Starting adapter with channel target: {_channel_id or 'auto-bind'}")
    t = threading.Thread(target=_poll_loop, daemon=True)
    t.start()
    return t


def stop_slack():
    global _running
    with _msg_lock:
        _running = False
        _inbox[:] = [(text, text, ()) for _, text, _ in _inbox if text]
        for attachment in list(_attachments):
            _cleanup_attachment(attachment)
        # There may be no further polls after shutdown. Retry any failed removals once.
        _cleanup_expired(time.monotonic())


def send_message(text):
    text = str(text).replace("\\n", "\n").replace("\r", "")
    if not text:
        return

    max_len = 3900
    chunks = []
    for i in range(0, len(text), max_len):
        chunk = text[i:i + max_len]
        if chunk:
            chunks.append(chunk)
    _outbox.extend(chunks)
    _flush_outbox()

class SlackChannel(channels.CommChannel):

    def __init__(self):
        super().__init__()

    def start(self) -> None:
        channel = config_get_by_key("SL_CHANNEL_ID", "")
        poll_interval = int(config_get_by_key("SL_POLL_INTERVAL", 60))
        start_slack(channel, poll_interval)

    def stop(self) -> None:
        stop_slack()

    def receive(self) -> str:
        return getLastMessage()

    def send(self, message: str) -> None:
        send_message(message)

def loadOmegaPlugin():
    channels.registerCommChannel("slack", SlackChannel())
