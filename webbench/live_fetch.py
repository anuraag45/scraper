"""Bounded, operator-allowlisted HTTP retrieval for the private live lab."""
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from lxml import html

AGENT = "WebBench/1.0"
LIMIT = 512 * 1024
ROBOTS_LIMIT = 64 * 1024
PROVIDERS = {"direct": "Direct HTTP (visible document text)",
             "lxml": "LXML (main content extraction)"}


class RetrievalError(Exception):
    pass


def allowed_hosts():
    return {host.strip().lower() for host in os.getenv("WEBBENCH_LIVE_HOSTS", "").split(",") if host.strip()}


def public_mode():
    return os.getenv("WEBBENCH_PUBLIC", "") == "yes"


def public_hostname(host):
    if not host or len(host) > 253 or "." not in host:
        return False
    if host.endswith((".local", ".localhost", ".internal", ".home.arpa", ".test", ".invalid", ".onion", ".arpa")):
        return False
    if not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split(".")):
        return False
    # Literal IPs and legacy numeric forms are never public-submission hosts.
    return bool(re.search(r"[a-z]", host.split(".")[-1]))


def validate_url(url):
    try:
        if len(url) > 1000 or any(ord(c) <= 32 or ord(c) >= 127 for c in url) or "\\" in url:
            raise ValueError
        parsed = urlsplit(url)
        permitted_host = public_hostname(parsed.hostname) if public_mode() else parsed.hostname in allowed_hosts()
        if (parsed.scheme not in ("http", "https") or not permitted_host
                or parsed.username is not None or parsed.password is not None or parsed.fragment
                or parsed.port not in (None, 443 if parsed.scheme == "https" else 80)):
            raise ValueError
        if parsed.netloc.lower() not in (parsed.hostname, f"{parsed.hostname}:{443 if parsed.scheme == 'https' else 80}"):
            raise ValueError
        return parsed
    except ValueError as exc:
        raise RetrievalError("destination_not_allowed") from exc


V6_SPECIAL = tuple(ipaddress.ip_network(network) for network in ("2001::/23", "2002::/16", "64:ff9b::/96", "64:ff9b:1::/48"))
V4_SPECIAL = tuple(ipaddress.ip_network(network) for network in ("192.0.0.0/24", "192.88.99.0/24", "198.18.0.0/15"))


def safe_ip(address):
    ip = ipaddress.ip_address(address)
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local or ip.is_loopback:
        return False
    if ip.version == 6:
        return ip in ipaddress.ip_network("2000::/3") and not any(ip in prefix for prefix in V6_SPECIAL)
    return not any(ip in prefix for prefix in V4_SPECIAL)


def resolve(host, port):
    addresses = {entry[4][0] for entry in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    if not addresses or any(not safe_ip(address) for address in addresses):
        raise RetrievalError("unsafe_destination")
    return sorted(addresses, key=lambda value: (ipaddress.ip_address(value).version, value))[0]


class PinnedConnection(http.client.HTTPConnection):
    def __init__(self, host, ip, port, encrypted, timeout):
        super().__init__(host, port, timeout=timeout)
        self.ip = ip
        self.encrypted = encrypted

    def connect(self):
        if not safe_ip(self.ip):
            raise RetrievalError("unsafe_destination")
        family = socket.AF_INET6 if ipaddress.ip_address(self.ip).version == 6 else socket.AF_INET
        connection = socket.socket(family, socket.SOCK_STREAM)
        try:
            connection.settimeout(self.timeout)
            connection.connect((self.ip, self.port))
            if ipaddress.ip_address(connection.getpeername()[0]) != ipaddress.ip_address(self.ip):
                raise RetrievalError("unsafe_peer")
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
                redirected = validate_url(destination)
                if secure and redirected.scheme != "https":
                    raise RetrievalError("insecure_redirect")
                if public_mode() and redirected.hostname != parsed.hostname:
                    raise RetrievalError("redirect_host_not_allowed")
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
            limit = ROBOTS_LIMIT if robots else LIMIT
            declared = response.getheader("Content-Length", "")
            if declared and (not declared.isdecimal() or len(declared) > 10 or int(declared) > limit):
                raise RetrievalError("response_too_large")
            raw = bytearray()
            while True:
                remaining(deadline)
                chunk = response.read1(16384)
                if not chunk:
                    break
                if len(raw) + len(chunk) > limit:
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
    rate = rules.request_rate(AGENT) or rules.request_rate("*")
    if rate and rate.requests > 0:
        delay = max(delay, rate.seconds / rate.requests)
    if delay:
        if delay > remaining(deadline):
            raise RetrievalError("crawl_delay_exceeds_deadline")
        time.sleep(delay)


def extract_text(raw, provider, budget, metrics=None):
    try:
        raw.decode("utf-8")
        encoding = "utf-8"
    except UnicodeDecodeError:
        encoding = None
    document = html.fromstring(raw, parser=html.HTMLParser(no_network=True, encoding=encoding))
    for node in document.xpath("//script|//style|//noscript|//template|//iframe"):
        node.drop_tree()
    if metrics is not None:
        boilerplate = [" ".join(node.text_content().split()) for node in document.xpath("//nav|//footer|//aside|//header")]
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
    if metrics is not None:
        words = retained.casefold().split()
        segments = {part.casefold() for part in boilerplate if part}
        contaminated = sum(len(part.split()) for part in segments if part in retained.casefold())
        metrics["boilerplate_ratio"] = min(1.0, contaminated/len(words)) if words else None
    return retained, len(encoded)


def retrieve(url, provider, budget, timeout_ms):
    start = time.monotonic()
    deadline = start + timeout_ms / 1000
    result = {"source": url, "provider": provider, "error": None}
    try:
        check_robots(url, deadline)
        raw, final = fetch(url, deadline)
        retained, size = extract_text(raw, provider, budget, result)
        result.update(final_url=final, body_bytes=len(raw), text_bytes=size,
                      text=retained, retained_bytes=len(retained.encode()),
                      truncated=len(retained.encode()) < size,
                      sha256=hashlib.sha256(raw).hexdigest())
    except RetrievalError as exc:
        result["error"] = str(exc)
    except (TimeoutError, socket.timeout):
        result["error"] = "timeout"
    except (html.etree.ParserError, ValueError):
        result["error"] = "extraction_failure"
    except (OSError, http.client.HTTPException):
        result["error"] = "transport_failure"
    result["ms"] = round((time.monotonic() - start) * 1000, 2)
    return result


def retrieve_isolated(url, provider, budget, timeout_ms):
    """Enforce a wall-clock deadline even if DNS or a server stops responding."""
    start = time.monotonic()
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "PYTHONPATH", "WEBBENCH_PUBLIC",
                                           "WEBBENCH_LIVE_HOSTS") if key in os.environ}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        child = subprocess.run([sys.executable, "-m", "webbench.live_fetch"], input=json.dumps([url, provider, budget, timeout_ms]),
                               text=True, encoding="utf-8", capture_output=True, env=env, timeout=timeout_ms / 1000 + 1,
                               check=True)
        result = json.loads(child.stdout)
        if not isinstance(result, dict):
            raise ValueError("invalid worker response")
        result["ms"] = round((time.monotonic() - start) * 1000, 2)
        if result["ms"] > timeout_ms and not result.get("error"):
            result["error"] = "timeout"
        return result
    except subprocess.TimeoutExpired:
        error = "timeout"
    except (OSError, subprocess.SubprocessError, ValueError):
        error = "isolated_worker_failed"
    return {"source": url, "provider": provider, "error": error, "ms": round((time.monotonic() - start) * 1000, 2)}


if __name__ == "__main__":
    if sys.platform.startswith("linux"):
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    args = json.loads(sys.stdin.read(8192))
    print(json.dumps(retrieve(*args)))
