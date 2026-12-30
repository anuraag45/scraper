"""Loopback-only HTTP workload with deterministic first-attempt failures."""
import socket
import threading
import time
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


class FixtureServer(ThreadingHTTPServer):
    request_queue_size = 64


def payload(path):
    return f"Fixture document {path}\n" + "synthetic payload " * 24


@contextmanager
def serve(delay=.025):
    hits = Counter()
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            super().setup()
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

        def log_message(self, *_):
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            with lock:
                hits[path] += 1
                attempt = hits[path]
            if path == "/robots.txt":
                self.respond(200, "User-agent: *\nDisallow: /blocked/*\nAllow: /blocked/allowed$\n")
                return
            if path.startswith("/fault/drop/") and attempt == 1:
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            if path.startswith("/fault/503/") and attempt == 1:
                self.respond(503, "", retry_after="1")
                return
            if path.startswith("/fault/timeout/") and attempt == 1:
                time.sleep(.45)
            elif path.startswith(("/fault/kill/", "/fault/database/")) and attempt == 1:
                time.sleep(.75)
            elif path == "/redirect":
                self.respond(302, "", location="/blocked/secret")
                return
            else:
                time.sleep(delay)
            self.respond(200, payload(path))

        def respond(self, code, body, retry_after=None, location=None):
            data = body.encode()
            try:
                self.send_response(code)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                if retry_after:
                    self.send_header("Retry-After", retry_after)
                if location:
                    self.send_header("Location", location)
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

    with FixtureServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", hits
        finally:
            server.shutdown()
            thread.join()
