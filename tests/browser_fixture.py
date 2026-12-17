"""Loopback server and failure evidence for the browser fixtures."""

import sys
from collections import deque
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread


class BrowserHTTPServer(ThreadingHTTPServer):
    # Chromium requests the module graph in bursts. The socketserver default
    # can refuse asset connections while Windows schedules the accept thread.
    request_queue_size = 32


@contextmanager
def serve_browser_files(root):
    handler = partial(SimpleHTTPRequestHandler, directory=str(root))
    with BrowserHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


class BrowserDiagnostics:
    def __init__(self):
        self.events = deque(maxlen=100)

    def watch(self, page, label):
        def log(message):
            self.events.append(f"{label}: {message}")

        def failed(request):
            if "/api/" not in request.url:
                log(f"asset {request.url}: {request.failure}")

        def response(result):
            if result.status >= 400 and "/api/" not in result.url:
                log(f"asset {result.url}: HTTP {result.status}")

        page.on("requestfailed", failed)
        page.on("response", response)
        page.on("pageerror", lambda error: log(f"page error: {error}"))

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        if exc_type:
            print("Browser fixture diagnostics:", file=sys.stderr)
            for event in self.events:
                print(event, file=sys.stderr)
            if not self.events:
                print("No failed asset requests or page errors recorded.", file=sys.stderr)
