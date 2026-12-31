"""Read one JavaScript-rendered public page at a time through the filtering proxy."""

import re
import socket
from functools import wraps
from urllib.parse import urljoin, urlsplit

from src.logger import get_logger
from plugins.playwright.browser_proxy import BrowserProxy, public_endpoints


logger = get_logger("playwright_bridge")

# Browser settings
_browser_name = "chromium"
_headless = True
_timeout_ms = 15_000
_max_text_chars = 20_000
_settle_ms = 750

_playwright = None
_proxy = None
_browser = None
_context = None
_page = None
_reading = None


def _browser_command(command):
    """Return skill-visible errors for validation and browser exceptions."""
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            tag = f"[browser-{command.lower()}]"
            http_status = ""
            location = ""
            try:
                result = function(*args, **kwargs)
                if command == "OPEN":
                    result, response = result
                    if response is not None:
                        http_status = f" http_status={response.status}"
                    url = urlsplit(_page.url)
                    if url.scheme in {"http", "https"}:
                        host = url.netloc.rsplit("@", 1)[-1]
                        location = f" url={url.scheme}://{host}{url.path}"
            except Exception as exc:
                # Playwright exception messages can contain URLs and page data.
                result = f"BROWSER-{command}-FAILED: {type(exc).__name__}: {exc}"
                logger.error(f"{tag} status=failed{http_status} "
                             f"result_chars={len(result)} error={type(exc).__name__}")
                return result
            logger.info(f"{tag} status=ok{http_status} "
                        f"result_chars={len(result)}{location}")
            return result
        return wrapped
    return decorate


def configure(browser_name="chromium", headless=True, timeout_ms=15000,
              max_text_chars=20000, settle_ms=750):
    global _browser_name, _headless, _timeout_ms, _max_text_chars, _settle_ms
    name = str(browser_name).strip().lower()
    if name not in {"chromium", "firefox", "webkit"}:
        raise ValueError("playwrightBrowser must be chromium, firefox, or webkit")
    _browser_name = name
    _headless = str(headless).strip().lower() in {"1", "true", "yes", "on"}
    _timeout_ms = max(1000, int(timeout_ms))
    _max_text_chars = max(1000, int(max_text_chars))
    _settle_ms = min(10_000, max(0, int(settle_ms)))
    return True


# Validate an HTTP or HTTPS URL and reject credentials and non-public addresses.
def _validate_public_url(url):
    value = str(url).strip().strip('"')
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("only http:// and https:// URLs are allowed")
    if not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("URL must have a hostname and must not contain credentials")
    if parsed.hostname.lower() == "localhost":
        raise ValueError("local and private network URLs are not allowed")

    # Early feedback only. The proxy checks the actual destination at connect time.
    try:
        public_endpoints(parsed.hostname, parsed.port)
    except socket.gaierror as exc:
        raise ValueError(f"hostname could not be resolved: {parsed.hostname}") from exc
    return value


def _route_request(route):
    if route.request.method not in {"GET", "HEAD"}:
        route.abort("blockedbyclient")
        return
    try:
        _validate_public_url(route.request.url)
    except (ValueError, OSError):
        logger.warning("[PLAYWRIGHT] blocked non-public request")
        route.abort("blockedbyclient")
        return
    route.continue_()


def _ensure_context():
    global _playwright, _proxy, _browser, _context
    if _context is not None:
        return _context

    try:
        if _browser is None:
            from playwright.sync_api import sync_playwright

            _proxy = BrowserProxy()
            _playwright = sync_playwright().start()
            browser_type = getattr(_playwright, _browser_name)
            options = {"headless": _headless, "proxy": {"server": _proxy.url}}
            if _browser_name == "chromium":
                # Playwright's SOCKS5 launch also sets Chromium's resolver rules.
                # Subtract implicit local exclusions so even local URLs go to the filter.
                #options["chromium_sandbox"] = True
                options["args"] = [
                    "--proxy-bypass-list=<-loopback>",
                    "--disable-quic",
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                ]
            _browser = browser_type.launch(**options)
        _context = _browser.new_context(
            java_script_enabled=True,
            accept_downloads=False,
            service_workers="block",
        )
        _context.set_default_timeout(_timeout_ms)
        _context.set_default_navigation_timeout(_timeout_ms)
        _context.route("**/*", _route_request)
        _context.route_web_socket("**/*", lambda ws: ws.close())
        return _context
    except Exception:
        try:
            _close_session()
        except Exception as exc:
            logger.error("[PLAYWRIGHT] cleanup failed error=%s", type(exc).__name__)
        raise


def _discard_page():
    global _page, _reading, _context
    _page = None
    _reading = None
    if _context is not None:
        _context.close()
        _context = None


def _require_page():
    if _page is None or _page.is_closed():
        raise RuntimeError("no open page; call browser-open first")
    return _page


def _clean(value):
    return " ".join((value or "").split())


def _page_text(page):
    body = page.locator("body")
    return body.inner_text(timeout=_timeout_ms) if body.count() else ""


def _snapshot(page):
    global _reading
    full_text = _page_text(page)
    text = full_text[:_max_text_chars]
    status = "MORE_TEXT: call browser-read-more" if len(text) < len(full_text) else "END_OF_TEXT"
    _reading = (page, page.url, full_text, len(text))
    return (
        f"BROWSER-PAGE\nURL: {page.url}\nTITLE: {_clean(page.title())}\n"
        f"TEXT:\n{text}\nTEXT_CHARS: {len(text)}/{len(full_text)}\n{status}"
    )


def _settled_snapshot(page):
    if _settle_ms:
        page.wait_for_timeout(_settle_ms)
    return _snapshot(page)


@_browser_command("OPEN")
def open_page(url):
    global _page
    safe_url = _validate_public_url(url)
    _discard_page()
    context = _ensure_context()
    try:
        _page = context.new_page()
        # Only the first page belongs to this session. Close any site-created pages.
        context.on("page", lambda popup: popup.close())
        response = _page.goto(safe_url, wait_until="domcontentloaded")
        return _settled_snapshot(_page), response
    except Exception:
        _discard_page()
        raise


@_browser_command("READ")
def read_page():
    return _snapshot(_require_page())


# Return the next portion of text from the saved page snapshot.
@_browser_command("READ-MORE")
def read_more():
    global _reading
    page = _require_page()
    if _reading is None or _reading[0] is not page or _reading[1] != page.url:
        raise RuntimeError("no text snapshot for this page; call browser-read first")
    _, url, text, start = _reading
    end = min(start + _max_text_chars, len(text))
    _reading = (page, url, text, end)
    status = "MORE_TEXT: call browser-read-more" if end < len(text) else "END_OF_TEXT"
    return (
        f"BROWSER-READ-MORE\nURL: {url}\nTEXT_RANGE: {start}:{end}/{len(text)}\n"
        f"TEXT:\n{text[start:end]}\n{status}"
    )


# Search the current page's text and return matching excerpts.
@_browser_command("FIND")
def find_text(query):
    page = _require_page()
    query = str(query).strip().strip('"')
    if not query:
        raise ValueError("search text must not be empty")
    text = _page_text(page)
    lines = []
    used = 0
    truncated = False
    for match in re.finditer(re.escape(query), text, flags=re.IGNORECASE):
        excerpt = _clean(text[max(0, match.start() - 160):match.end() + 160])
        line = f"[{match.start()}] {excerpt}"
        remaining = _max_text_chars - used
        if len(lines) >= 50 or remaining <= 0:
            truncated = True
            break
        lines.append(line[:remaining])
        used += len(line) + 1
        if len(line) > remaining:
            truncated = True
            break
    result = "\n".join(lines) if lines else "NO_MATCHES"
    if truncated:
        result += "\nRESULTS_TRUNCATED: use a more specific search"
    return f"BROWSER-FIND\nURL: {page.url}\n{result}"


# List visible links and their destinations on the selected page.
@_browser_command("LINKS")
def list_links():
    page = _require_page()
    base = page.url
    bases = page.locator("base[href]")
    if bases.count():
        base = urljoin(base, bases.nth(0).get_attribute("href") or "")
    links = page.locator("a[href]:visible, area[href]:visible")
    count = links.count()
    lines = []
    for index in range(min(count, 200)):
        link = links.nth(index)
        label = _clean(
            link.inner_text(timeout=_timeout_ms)
            or link.get_attribute("aria-label")
            or link.get_attribute("title")
            or link.get_attribute("alt")
            or "unlabelled link"
        )
        destination = urljoin(base, link.get_attribute("href") or "")
        try:
            parsed = urlsplit(destination)
        except ValueError:
            continue
        if parsed.scheme in {"http", "https"} and parsed.hostname and parsed.username is None:
            lines.append(f"- {label[:240]} -> {destination}")
    result = "\n".join(lines) if lines else "(none)"
    if count > 200:
        result += f"\nLINKS_TRUNCATED: inspected 200 of {count}"
    return f"BROWSER-LINKS\nURL: {page.url}\n{result}"


@_browser_command("SCROLL")
def scroll_page(pixels):
    page = _require_page()
    try:
        amount = int(str(pixels).strip())
    except ValueError:
        raise ValueError("pixel amount must be an integer") from None
    page.mouse.wheel(0, min(5000, max(-5000, amount)))
    return _settled_snapshot(page)


@_browser_command("CLOSE")
def close_browser():
    _close_session()
    return "BROWSER-CLOSED: session cookies and storage discarded"


def _close_session():
    global _playwright, _proxy, _browser, _context, _page, _reading
    failures = []
    try:
        for name, resource, method in (
            ("context", _context, "close"),
            ("browser", _browser, "close"),
            ("playwright", _playwright, "stop"),
            ("proxy", _proxy, "close"),
        ):
            if resource is not None:
                try:
                    getattr(resource, method)()
                except Exception as exc:
                    failures.append(f"{name}: {type(exc).__name__}: {exc}")
    finally:
        _playwright = None
        _proxy = None
        _browser = None
        _context = None
        _page = None
        _reading = None
    if failures:
        raise RuntimeError("; ".join(failures))
