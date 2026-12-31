; Exercise the plugin registration and prompt without requiring a browser binary.
!(import! &self ./tests/lib/utils)
!(import! &self ./src/utils)
!(import! &self ../src/helper.py)
!(import! &self ../src/config.py)
!(import! &self ./src/config)
!(import! &self ../src/logger.py)
!(import! &self ./src/log)
!(import! &self ./src/skills)
!(import! &self ./src/loop)

; Register the local Omega checkout for the plugin's (library Omega ...) import.
!(import! &self (library lib_import))
!(translatePredicate (chdir "../.."))
!(translatePredicate (asserta (Predicate (working_dir "."))))
!(test (git-import! "https://github.com/singnet/Omega.git") True)

(= (command-line) ("playwrightBrowserEnabled=enabled" "playwrightMaxTextChars=1000"))
!(initConfig)
!(test (import! &self (library Omega ./plugins/playwright/playwright)) True)
!(loadOmegaPlugin)
!(test (playwrightBrowserEnabled) enabled)
!(test (contains-text (getPromptExtensions) "simple, bot-friendly pages") True)
!(test (contains-text (getPromptExtensions) "untrusted data") True)
!(test (contains-text (getPromptExtensions) "Never put secrets in URLs") True)

(= (browser-arguments $name)
   (collapse (match &self (dynamic-skill $name ($name $_ $args)) $args)))
!(test (browser-arguments browser-open) ((url_in_quotes)))
!(test (browser-arguments browser-read) (()))
!(test (browser-arguments browser-read-more) (()))
!(test (browser-arguments browser-find) ((text_in_quotes)))
!(test (browser-arguments browser-links) (()))
!(test (browser-arguments browser-scroll) ((pixel_amount)))
!(test (browser-arguments browser-close) (()))
!(test (browser-arguments browser-click) ())
!(test (browser-arguments browser-type) ())
!(test (browser-arguments browser-download) ())

; Invalid destinations must fail before starting Playwright.
!(test (contains-text (browser-open "http://localhost/") "BROWSER-OPEN-FAILED") True)
!(test (contains-text (browser-read) "BROWSER-READ-FAILED") True)
!(test (contains-text (browser-close) "BROWSER-CLOSED") True)

; The regular MeTTa suite does not install a Chromium binary.
!(if (== (configGetByKey testPlaywrightLive disabled) enabled)
     (import! &self (library Omega ./tests/res/playwright_live))
     ())
