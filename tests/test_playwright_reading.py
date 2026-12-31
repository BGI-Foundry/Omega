"""Offline checks for the browser skill interface and single-page lifecycle."""

from pathlib import Path
import re
import sys
import unittest
from unittest.mock import Mock, patch

from plugins.playwright import playwright_bridge as bridge


class ReadingTests(unittest.TestCase):
    def setUp(self):
        api = Mock()
        self.browser = api.sync_playwright.return_value.start.return_value.chromium.launch.return_value
        for mock in (
            patch.dict(sys.modules, {"playwright.sync_api": api}),
            patch.object(bridge, "BrowserProxy"),
            patch.object(bridge, "public_endpoints"),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        self.addCleanup(bridge.close_browser)
        self.context = self.browser.new_context.return_value
        self.page = self.context.new_page.return_value
        self.page.is_closed.return_value = False
        self.page.url = "https://example.org/"
        self.page.goto.return_value.status = 200
        self.page.title.return_value = "Page title"
        self.body = self.page.locator.return_value
        self.body.inner_text.return_value = "Initial text"

    def test_only_seven_commands_registered_and_implemented(self):
        source = Path(bridge.__file__).with_name("playwright.metta").read_text()
        names = {"open", "read", "read-more", "find", "links", "scroll", "close"}
        for pattern in (r"\(add-skill browser-([\w-]+)", r"\(= \(browser-([\w-]+)"):
            self.assertCountEqual(re.findall(pattern, source), names)
        methods = re.findall(r"\(py-call \(playwright_bridge\.(\w+)", source)
        exposed = [name for name, func in vars(bridge).items()
                   if not name.startswith("_") and getattr(func, "__module__", None) == bridge.__name__]
        self.assertCountEqual(methods, exposed)
        self.assertEqual(len(methods), len(names) + 1)  # configure plus the seven commands

    def test_usage_logs_one_summary_per_command_without_content(self):
        with self.assertLogs(bridge.logger, level="INFO") as logs:
            results = [
                bridge.open_page(self.page.url),
                bridge.read_page(),
                bridge.read_more(),
                bridge.find_text("private query"),
                bridge.scroll_page(200),
            ]
            self.page.locator.return_value.count.return_value = 0
            results.extend([bridge.list_links(), bridge.close_browser()])
        names = ["open", "read", "read-more", "find", "scroll", "links", "close"]
        self.assertEqual(len(logs.records), len(names))
        for record, name, result in zip(logs.records, names, results):
            self.assertEqual(record.levelname, "INFO")
            status = " http_status=200" if name == "open" else ""
            location = " url=https://example.org/" if name == "open" else ""
            self.assertEqual(
                record.getMessage(),
                f"[browser-{name}] status=ok{status} "
                f"result_chars={len(result)}{location}",
            )

    def test_open_without_response_omits_http_status(self):
        self.page.goto.return_value = None
        with self.assertLogs(bridge.logger, level="INFO") as logs:
            bridge.open_page(self.page.url)
        self.assertNotIn("http_status", logs.output[0])

    def test_open_logs_final_location_without_credentials_query_or_fragment(self):
        self.page.goto.return_value.status = 404
        self.page.url = "https://user:pass@example.org/missing?token=private#section"
        with self.assertLogs(bridge.logger, level="INFO") as logs:
            result = bridge.open_page("https://example.org/start")
        self.assertEqual(logs.records[0].getMessage(),
                         f"[browser-open] status=ok http_status=404 result_chars={len(result)} "
                         "url=https://example.org/missing")

    def test_launch_failure_logs_only_the_requested_command(self):
        self.browser.new_context.side_effect = RuntimeError("private URL")
        with self.assertLogs(bridge.logger, level="INFO") as logs:
            result = bridge.open_page(self.page.url)
            self.assertIn("BROWSER-OPEN-FAILED", result)
        self.assertEqual(len(logs.records), 1)
        self.assertEqual(logs.records[0].levelname, "ERROR")
        self.assertEqual(logs.records[0].getMessage(),
                         f"[browser-open] status=failed result_chars={len(result)} "
                         "error=RuntimeError")
        self.assertNotIn("private URL", logs.output[0])

    def test_open_and_scroll_render_fresh_snapshots(self):
        result = bridge.open_page(self.page.url)
        self.assertIn("Initial text", result)
        self.assertNotIn("CLICK_TARGETS", result)
        self.page.wait_for_timeout.assert_called_once_with(750)
        self.body.inner_text.return_value = "Loaded on scroll"
        self.assertIn("Loaded on scroll", bridge.scroll_page("900"))
        self.page.mouse.wheel.assert_called_with(0, 900)
        bridge.scroll_page("-8000")
        self.page.mouse.wheel.assert_called_with(0, -5000)
        self.assertEqual(self.page.wait_for_timeout.call_count, 3)
        self.assertIn("[10] Loaded on scroll", bridge.find_text("SCROLL"))

    def test_cursor_uses_snapshot_until_read_or_scroll(self):
        with patch.object(bridge, "_max_text_chars", 5):
            self.assertIn("MORE_TEXT", bridge.open_page(self.page.url))
            self.body.inner_text.return_value = "Newer text"
            self.assertIn("al te", bridge.read_more())
            self.assertIn("Newer", bridge.read_page())
            self.assertIn("END_OF_TEXT", bridge.read_more())
            self.assertIn("Newer", bridge.scroll_page(200))
            self.assertIn(" text", bridge.read_more())

    def test_links_respect_base_and_skip_non_web_urls(self):
        bridge.open_page(self.page.url)
        base, links = Mock(), Mock()
        self.page.locator.side_effect = [base, links]
        base.nth.return_value.get_attribute.return_value = "/docs/"
        links.count.return_value = 3
        items = [Mock(), Mock(), Mock()]
        links.nth.side_effect = items
        for link, href in zip(items, ["guide", "javascript:void(0)", "https://user:pass@example.org"]):
            link.inner_text.return_value = "Guide"
            link.get_attribute.return_value = href
        result = bridge.list_links()
        self.assertIn("Guide -> https://example.org/docs/guide", result)
        self.assertEqual(result.count(" -> "), 1)

    def test_context_isolation_and_cleanup(self):
        bridge.open_page(self.page.url)
        self.browser.new_context.assert_called_once_with(
            java_script_enabled=True, accept_downloads=False, service_workers="block"
        )
        popup, websocket = Mock(), Mock()
        self.context.on.call_args.args[1](popup)
        self.context.route_web_socket.call_args.args[1](websocket)
        popup.close.assert_called_once()
        websocket.close.assert_called_once()
        second = Mock()
        second.new_page.return_value.url = "https://example.com/"
        second.new_page.return_value.title.return_value = "Second"
        second.new_page.return_value.locator.return_value.inner_text.return_value = "Second page"
        self.browser.new_context.return_value = second
        self.assertIn("Second page", bridge.open_page("https://example.com"))
        self.context.close.assert_called_once()
        bridge.close_browser()
        second.close.assert_called_once()
        self.assertIsNone(bridge._page)
        self.assertIsNone(bridge._reading)

    def test_failed_navigation_discards_context(self):
        self.page.goto.side_effect = TimeoutError("timed out")
        with self.assertLogs(bridge.logger, level="ERROR"):
            self.assertIn("BROWSER-OPEN-FAILED", bridge.open_page(self.page.url))
        self.context.close.assert_called_once()
        self.assertIsNone(bridge._page)
        self.assertIsNone(bridge._context)

    def test_close_invalidates_all_page_commands_without_relaunching(self):
        bridge.open_page(self.page.url)
        bridge.close_browser()
        for name, command, args in (
            ("READ", bridge.read_page, ()),
            ("READ-MORE", bridge.read_more, ()),
            ("FIND", bridge.find_text, ("text",)),
            ("LINKS", bridge.list_links, ()),
            ("SCROLL", bridge.scroll_page, (900,)),
        ):
            with self.subTest(name=name), self.assertLogs(bridge.logger, level="ERROR"):
                self.assertTrue(command(*args).startswith(f"BROWSER-{name}-FAILED"))
        self.browser.new_context.assert_called_once()
        self.assertIsNone(bridge._proxy)

    def test_invalid_open_preserves_current_snapshot(self):
        with patch.object(bridge, "_max_text_chars", 5):
            bridge.open_page(self.page.url)
            for url in ("file:///tmp/page", "http://localhost/", "https://user:pass@example.org/"):
                with self.subTest(url=url), self.assertLogs(bridge.logger, level="ERROR"):
                    self.assertIn("BROWSER-OPEN-FAILED", bridge.open_page(url))
            self.assertIn("al te", bridge.read_more())
            self.context.close.assert_not_called()
            self.page.goto.assert_called_once()

    def test_route_restricts_methods_and_destinations(self):
        for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"):
            route = Mock()
            route.request.method = method
            route.request.url = self.page.url
            bridge._route_request(route)
            if method in {"GET", "HEAD"}:
                route.continue_.assert_called_once()
            else:
                route.abort.assert_called_once()
                route.continue_.assert_not_called()
        route = Mock()
        route.request.method = "GET"
        route.request.url = "http://localhost/"
        with self.assertLogs(bridge.logger, level="WARNING"):
            bridge._route_request(route)
        route.abort.assert_called_once()
        route.continue_.assert_not_called()
