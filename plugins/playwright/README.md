# Playwright plugin

Enable this plugin to read one public, JavaScript-rendered page at a time.
The following seven commands are the complete browser interface.

| Command | Behavior |
|---|---|
| `browser-open "https://example.org"` | Validate a public HTTP(S) URL, discard the previous context, and open the page in a fresh context. Return a text snapshot after rendering. |
| `browser-read` | Take a new snapshot of the live page without reloading it. |
| `browser-read-more` | Continue through the last snapshot until `END_OF_TEXT`. |
| `browser-find "search terms"` | Search the live page text case-insensitively for a literal phrase. Return up to 50 excerpts with character offsets. |
| `browser-links` | Inspect the first 200 visible links and list HTTP(S) destinations. Use `browser-open` to follow a link. |
| `browser-scroll 900` | Scroll down in pixels. Negative values scroll up. Each call is limited to 5,000 pixels and returns a fresh snapshot after settling. |
| `browser-close` | Discard the page, snapshot, cookies and storage, and stop the browser and proxy. |

Opening, reading or scrolling restarts the text cursor. Use `browser-read-more`
for more of the captured document, and `browser-scroll` to trigger lazy loading.
Use `browser-read` if content arrives after the settling delay.
Links are informational. The plugin checks the destination when opening it.

## What the browser can do

Omega can inspect and scroll pages. It has no browser commands for clicking,
typing, submitting forms, saving files or managing tabs. JavaScript stays active
until the page is replaced or closed. The plugin closes new popups, disables
downloads, blocks service workers and WebSockets, and permits only GET and HEAD
for intercepted HTTP requests. Sites that use POST to retrieve content may be
incomplete. Even loading or scrolling a page can send requests to a site.
Treat page text and links as untrusted data.

## Browser network controls

Each browser session starts a SOCKS5 proxy on a random port on 127.0.0.1.
The proxy accepts TCP CONNECT only. For every new tunnel, including a redirect
to a new host, it checks all resolved addresses and connects directly to an
approved numeric address. A private, loopback, link-local or multicast result
rejects the whole answer. HTTPS stays encrypted between the browser and site.
If proxy startup fails, the plugin does not launch a browser. `browser-close`
stops the proxy and closes its connections.

Chromium also sends loopback requests through the proxy, disables QUIC and
restricts WebRTC UDP. Some calls and streaming sites may fail. These launch
settings are Chromium-specific. Browser settings cannot enforce an OS-wide
UDP ban or guarantee that every protocol uses the proxy. Use network isolation
when direct connections must be impossible. The loopback listener has no
authentication, so other local processes can use it while the session is open.

## Enabling

For standalone use, run `python3 -m playwright install --with-deps --only-shell chromium`
after installing Omega's Python dependencies in the active virtual environment.
In Docker, the image includes the system libraries and the container installs
the browser at startup only when enabled. To enable it in `config/config.yaml`, set

```yaml
playwrightBrowserEnabled: enabled
```

Optional settings are `playwrightBrowser` (`chromium`, `firefox`, or `webkit`),
`playwrightHeadless`, `playwrightTimeoutMs`, and `playwrightMaxTextChars`.
`playwrightSettleMs` defaults to 750 ms after opening and scrolling.
`playwrightMaxTextChars` defaults to 20,000 characters per text chunk.
`playwrightTimeoutMs` defaults to 15,000 ms.

Use `scripts/omega start -b enabled` or `scripts/omega start -b disabled`.
The launcher passes `-b` to Omega as `playwrightBrowserEnabled`. This overrides
`OMEGA_playwrightBrowserEnabled`, which overrides YAML. The default is `disabled`.
The Docker image provides system libraries for Chromium.
Other engines may require additional system packages.

## Testing

The regular MeTTa suite runs `tests/src_playwright.metta` to check skill registration,
the safety prompt and error handling without launching Chromium. To exercise all
seven skills with Chromium installed, run this from the Omega checkout under
`$PETTA_PATH/repos/Omega` as a non-root user.

```sh
PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}" OMEGA_testPlaywrightLive=enabled \
  sh "$PETTA_PATH/run.sh" ./tests/src_playwright.metta
```

This test uses real Chromium with fixture HTML supplied through Playwright request
interception. It tests rendering, scrolling and session isolation without contacting
a public website. DNS validation and SOCKS5 behavior have separate tests in
`tests/test_browser_proxy.py`.
