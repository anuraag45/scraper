"""Bounded, operator-allowlisted HTTP retrieval for the private live lab."""
import hashlib
import http.client
import ipaddress
import os
import socket
import ssl
import time
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from lxml import html

AGENT = "WebBench/1.0"
LIMIT = 512 * 1024
PROVIDERS = {"direct": "Direct HTTP (visible document text)",
             "lxml": "LXML (main content extraction)"}


class RetrievalError(Exception):
    pass


def allowed_hosts():
    return {host.strip().lower() for host in os.getenv("WEBBENCH_LIVE_HOSTS", "").split(",") if host.strip()}


def validate_url(url):
    try:
        if len(url) > 1000 or any(ord(c) <= 32 or ord(c) >= 127 for c in url) or "\\" in url:
            raise ValueError
        parsed = urlsplit(url)
        if (parsed.scheme not in ("http", "https") or parsed.hostname not in allowed_hosts()
                or parsed.username is not None or parsed.password is not None or parsed.fragment
                or parsed.port not in (None, 443 if parsed.scheme == "https" else 80)):
            raise ValueError
        return parsed
    except ValueError as exc:
        raise RetrievalError("destination_not_allowed") from exc


def resolve(host, port):
    addresses = {entry[4][0] for entry in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    if not addresses or any(not ipaddress.ip_address(address).is_global
                            or ipaddress.ip_address(address).is_multicast
                            or ipaddress.ip_address(address).is_reserved for address in addresses):
        raise RetrievalError("unsafe_destination")
    return sorted(addresses)[0]


class PinnedConnection(http.client.HTTPConnection):
    def __init__(self, host, ip, port, encrypted, timeout):
        super().__init__(host, port, timeout=timeout)
        self.ip = ip
        self.encrypted = encrypted

    def connect(self):
        connection = socket.create_connection((self.ip, self.port), self.timeout)
        try:
            self.sock = (ssl.create_default_context().wrap_socket(connection, server_hostname=self.host)
                         if self.encrypted else connection)
        except BaseException:
            connection.close()
            raise


def remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise RetrievalError("timeout")
    return min(seconds, 5)


def fetch(url, deadline, *, robots=False):
    for _ in range(4):
        parsed = validate_url(url)
        secure = parsed.scheme == "https"
        port = 443 if secure else 80
        ip = resolve(parsed.hostname, port)
        conn = PinnedConnection(parsed.hostname, ip, port, secure, remaining(deadline))
        try:
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            conn.request("GET", path, headers={"User-Agent": AGENT, "Accept-Encoding": "identity",
                                               "Connection": "close"})
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308) and not robots:
                location = response.getheader("Location")
                if not location:
                    raise RetrievalError("invalid_redirect")
                destination = urljoin(url, location)
                validate_url(destination)
                check_robots(destination, deadline)
                url = destination
                continue
            if robots and response.status in (404, 410):
                return b"", url
            if response.status != 200:
                raise RetrievalError(f"http_{response.status}")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise RetrievalError("unsupported_encoding")
            content_type = response.getheader("Content-Type", "").split(";")[0].strip().lower()
            if content_type not in ("text/plain", "text/html", "application/xhtml+xml"):
                raise RetrievalError("unsupported_content_type")
            raw = bytearray()
            while True:
                remaining(deadline)
                chunk = response.read1(16384)
                if not chunk:
                    break
                if len(raw) + len(chunk) > LIMIT:
                    raise RetrievalError("response_too_large")
                raw.extend(chunk)
            remaining(deadline)
            return bytes(raw), url
        finally:
            conn.close()
    raise RetrievalError("redirect_limit")


def check_robots(url, deadline):
    parsed = validate_url(url)
    policy, _ = fetch(f"{parsed.scheme}://{parsed.netloc}/robots.txt", deadline, robots=True)
    rules = RobotFileParser()
    rules.parse(policy.decode("utf-8", errors="replace").splitlines())
    if not rules.can_fetch(AGENT, url):
        raise RetrievalError("robots_denied")
    delay = rules.crawl_delay(AGENT) or rules.crawl_delay("*") or 0
    if delay:
        if delay > remaining(deadline):
            raise RetrievalError("crawl_delay_exceeds_deadline")
        time.sleep(delay)


def retrieve(url, provider, budget, timeout_ms):
    start = time.monotonic()
    deadline = start + timeout_ms / 1000
    result = {"source": url, "provider": provider, "error": None}
    try:
        check_robots(url, deadline)
        raw, final = fetch(url, deadline)
        document = html.fromstring(raw, parser=html.HTMLParser(no_network=True))
        for node in document.xpath("//script|//style|//noscript|//template|//iframe"):
            node.drop_tree()
        if provider == "lxml":
            for node in document.xpath("//nav|//footer|//aside"):
                node.drop_tree()
            main = document.xpath("//main|//article")
            if main:
                document = main[0]
        text = " ".join(document.text_content().split())
        encoded = text.encode("utf-8")
        retained = encoded[:budget].decode("utf-8", errors="ignore")
        if not retained:
            raise RetrievalError("empty_content")
        result.update(final_url=final, body_bytes=len(raw), text_bytes=len(encoded),
                      text=retained, retained_bytes=len(retained.encode()),
                      sha256=hashlib.sha256(raw).hexdigest())
    except RetrievalError as exc:
        result["error"] = str(exc)
    except (OSError, http.client.HTTPException, html.etree.ParserError, ValueError):
        result["error"] = "transport_or_parse"
    result["ms"] = round((time.monotonic() - start) * 1000, 2)
    return result
