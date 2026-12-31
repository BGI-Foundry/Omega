"""Serve deterministic HTML inside the dedicated PeTTa browser test process."""

INDEX = """
<body style="height: 3000px">
<h1></h1><a href="/guide">Guide</a><p></p>
<script>
localStorage.setItem('visited', 'yes');
document.querySelector('h1').textContent = 'Rendered by JavaScript';
document.querySelector('p').textContent = 'a'.repeat(1100) + ' End of fixture';
window.addEventListener('scroll', () => {
    document.querySelector('h1').textContent = 'Scroll detected';
});
</script>
"""
GUIDE = """
<body><script>
document.body.textContent = localStorage.getItem('visited') ? 'Leaked state' : 'Fresh context';
</script>
"""
PAGES = {"https://omega.test/": INDEX, "https://omega.test/guide": GUIDE}


def install():
    import playwright_bridge

    def check_host(host, port):
        if host != "omega.test" or port is not None:
            raise ValueError("Unexpected fixture destination")

    def serve(route):
        page = PAGES.get(route.request.url)
        if page is None or route.request.method != "GET":
            route.abort()
        else:
            route.fulfill(content_type="text/html", body=page)

    # Resolve no external names and fulfill every navigation inside Chromium.
    playwright_bridge.public_endpoints = check_host
    playwright_bridge._route_request = serve
    return True
