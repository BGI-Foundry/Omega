; Opt in with OMEGA_testPlaywrightLive=enabled when running tests/src_playwright.metta.
!(import! &self (library Omega ./tests/res/playwright_fixture.py))
!(test (py-call (playwright_fixture.install)) True)

!(test (contains-text (browser-open "https://omega.test/") "Rendered by JavaScript") True)
!(test (contains-text (browser-read) "MORE_TEXT") True)
!(test (contains-text (browser-read-more) "End of fixture") True)
!(test (contains-text (browser-find "end of fixture") "End of fixture") True)
!(test (contains-text (browser-links) "Guide -> https://omega.test/guide") True)
!(test (contains-text (browser-read) "Scroll detected") False)
!(test (contains-text (browser-scroll 900) "Scroll detected") True)
!(test (contains-text (browser-open "https://omega.test/guide") "Fresh context") True)
!(test (contains-text (browser-close) "BROWSER-CLOSED") True)
!(test (contains-text (browser-read) "BROWSER-READ-FAILED") True)
