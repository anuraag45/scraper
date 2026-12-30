"""Bounded, operator-authorized HTTP crawler with PostgreSQL checkpoints."""
import asyncio
import json
import logging
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx
import psycopg
from protego import Protego

from . import storage

AGENT = "WebBenchBulk"
MAX_BODY = 512 * 1024
LOG = logging.getLogger("webbench.infrastructure")
DB_ERRORS = (psycopg.OperationalError, psycopg.InterfaceError)


def event(name, **fields):
    LOG.info(json.dumps({"at": datetime.now(UTC).isoformat(), "event": name, **fields}))


class Origin:
    def __init__(self, origin, *, local=False):
        if not isinstance(origin, str) or re.search(r"[\s\\\x00-\x1f\x7f]", origin):
            raise ValueError("invalid origin")
        parts = urlsplit(origin)
        if (parts.path not in ("", "/") or parts.query or parts.fragment or not parts.hostname
                or "@" in parts.netloc or "?" in origin or "#" in origin):
            raise ValueError("provide an exact origin without credentials, path or query")
        local_http = local and parts.scheme == "http" and parts.hostname in {"127.0.0.1", "::1", "localhost"}
        if parts.scheme != "https" and not local_http:
            raise ValueError("HTTPS required except for explicit local fixture mode")
        url = httpx.URL(origin)
        self.value = str(url.copy_with(path="")).rstrip("/")
        self.host = url.host

    def url(self, path):
        if (not isinstance(path, str) or len(path) > 2048 or not path.startswith("/")
                or path.startswith("//") or re.search(r"[\s\\#\x00-\x1f\x7f]", path)):
            raise ValueError("expected an origin-relative path")
        url = httpx.URL(self.value + path)
        if url.path == "/robots.txt":
            raise ValueError("robots.txt is managed by the crawler")
        return str(url)

    def path(self, path):
        return httpx.URL(self.url(path)).raw_path.decode("ascii")


def backoff(attempt):
    return min(30, .25 * 2 ** min(attempt - 1, 7))


def retry_after(value):
    if not value:
        return 0
    if value.isascii() and value.isdigit():
        return min(3600, int(value[:8]))
    try:
        when = parsedate_to_datetime(value)
        return max(0, min(3600, (when - datetime.now(UTC)).total_seconds()))
    except (ValueError, TypeError, OverflowError):
        return 0


class ResponseLimit(Exception):
    pass


class HostGate:
    def __init__(self, rate):
        self.spacing = 1 / rate
        self.last_start = float("-inf")
        self.lock = asyncio.Lock()

    async def wait(self):
        loop = asyncio.get_running_loop()
        async with self.lock:
            await asyncio.sleep(max(0, self.last_start + self.spacing - loop.time()))
            self.last_start = loop.time()


async def fetch(client, gate, url, timeout):
    await gate.wait()
    async with asyncio.timeout(timeout), client.stream("GET", url) as response:
        code = response.status_code
        retry = retry_after(response.headers.get("retry-after"))
        body = bytearray()
        if 200 <= code < 300:
            # Request identity encoding and bound bytes before decoding.
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise ResponseLimit("unsupported_content_encoding")
            async for chunk in response.aiter_raw():
                if len(body) + len(chunk) > MAX_BODY:
                    raise ResponseLimit("response_too_large")
                body.extend(chunk)
        return code, body.decode("utf-8", errors="replace").replace("\0", "\ufffd"), retry


async def robots_policy(client, gate, origin, timeout):
    for attempt in range(1, 4):
        try:
            code, body, delay = await fetch(client, gate, origin.value + "/robots.txt", timeout)
        except (httpx.TransportError, TimeoutError):
            code, delay = 503, 0
        if code in (401, 403):
            return Protego.parse("User-agent: *\nDisallow: /")
        if code in (404, 410):
            return Protego.parse("")
        if 200 <= code < 300:
            policy = Protego.parse(body)
            rate = policy.request_rate(AGENT)
            if rate and (rate.start_time is not None or rate.end_time is not None):
                raise RuntimeError("time-window robots Request-rate requires manual review")
            if rate and (rate.requests <= 0 or rate.seconds <= 0):
                raise RuntimeError("robots Request-rate must be positive")
            if rate:
                gate.spacing = max(gate.spacing, rate.seconds / rate.requests)
            gate.spacing = max(gate.spacing, policy.crawl_delay(AGENT) or 0)
            return policy
        if code not in (408, 425, 429) and code < 500:
            break
        if attempt < 3:
            if delay > 30:
                raise RuntimeError("robots asked to retry later; queue left intact")
            await asyncio.sleep(max(delay, backoff(attempt)))
    raise RuntimeError("robots policy unavailable; queue left intact")


async def retrieve(client, gate, policy, origin, path, timeout):
    url = origin.url(path)
    if not policy.can_fetch(url, AGENT):
        return {"state": "denied", "error": "robots_denied"}
    try:
        code, body, delay = await fetch(client, gate, url, timeout)
    except (httpx.TransportError, TimeoutError) as exc:
        return {"state": "queued", "error": "timeout" if isinstance(exc, (TimeoutError, httpx.TimeoutException))
                    else "transport_failure"}
    except ResponseLimit as exc:
        return {"state": "failed", "error": str(exc)}
    if 200 <= code < 300:
        return {"state": "done", "status": code, "body": body}
    if code in (408, 425, 429) or 500 <= code < 600:
        return {"state": "queued", "status": code, "error": "http_retryable", "delay": delay}
    return {"state": "failed", "status": code, "error": "unexpected_http_status"}


class WorkerDatabase:
    def __init__(self):
        self.connection = None

    def call(self, operation, *args, **kwargs):
        try:
            if self.connection is None:
                self.connection = storage.connect(storage.worker_application_name())
            with self.connection.transaction():
                return operation(self.connection, *args, **kwargs)
        except DB_ERRORS:
            self.close()
            raise

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None


async def db_call(db, operation, *args, **kwargs):
    # Let an in-flight transaction finish before releasing its connection on cancellation.
    task = asyncio.create_task(asyncio.to_thread(db.call, operation, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        try:
            await task
        except DB_ERRORS:
            pass
        raise


async def worker(client, gate, policy, origin, timeout, lease, max_attempts):
    db = WorkerDatabase()
    failures = 0
    try:
        while True:
            try:
                job = await db_call(db, storage.claim, origin.value, lease, max_attempts)
                if not job:
                    if not await db_call(db, storage.pending, origin.value):
                        return
                    await asyncio.sleep(.05)
                    continue
                result = await retrieve(client, gate, policy, origin, job["path"], timeout)
                if result["state"] == "queued":
                    result["delay"] = max(result.get("delay", 0), backoff(job["attempts"]))
                    if job["attempts"] >= max_attempts:
                        result["state"] = "failed"
                    event("crawl_attempt_failed", job=job["id"], attempt=job["attempts"],
                          state=result["state"], error=result["error"], status=result.get("status"))
                if not await db_call(db, storage.finish, job, **result):
                    event("crawl_lease_lost", job=job["id"], attempt=job["attempts"])
            except DB_ERRORS:
                failures += 1
                event("database_retry", delay=backoff(failures))
                await asyncio.sleep(backoff(failures))
            else:
                failures = 0
    finally:
        db.close()


async def drain(origin, *, workers=4, rate=2, timeout=5, lease=30, max_attempts=4):
    if not (1 <= workers <= 32 and .01 <= rate <= 10_000 and .01 <= timeout <= 60
            and 0 < lease <= 3600 and 1 <= max_attempts <= 20):
        raise ValueError("invalid crawler configuration")
    for attempt in range(1, 11):
        try:
            await guarded_drain(origin, workers, rate, timeout, lease, max_attempts)
            return
        except DB_ERRORS + (LockConnectionTimeout,):
            if attempt == 10:
                raise
            delay = backoff(attempt)
            event("database_guard_retry", delay=delay)
            await asyncio.sleep(delay)


class LockConnectionTimeout(Exception):
    pass


async def check_guard(guard):
    try:
        async with asyncio.timeout(4):
            await guard.execute("SELECT 1")
    except TimeoutError as exc:
        raise LockConnectionTimeout() from exc


async def guarded_drain(origin, workers, rate, timeout, lease, max_attempts):
    client_options = {
        "timeout": timeout, "limits": httpx.Limits(max_connections=workers, max_keepalive_connections=workers),
        "follow_redirects": False, "trust_env": False,
        "headers": {"User-Agent": AGENT, "Accept-Encoding": "identity"},
    }
    async with (
        httpx.AsyncClient(**client_options) as client,
        await psycopg.AsyncConnection.connect(
            storage.database_dsn(), autocommit=True, connect_timeout=3, tcp_user_timeout=5000,
            application_name=storage.worker_application_name() + ":lock",
        ) as guard,
    ):
        # The host limiter coordinates operator processes via a PostgreSQL session lock.
        lock = await guard.execute("SELECT pg_try_advisory_lock(hashtext(%s), 1309183)", (origin.host,))
        if not (await lock.fetchone())[0]:
            raise RuntimeError("another crawler holds this host in PostgreSQL")
        gate = HostGate(rate)
        policy = await robots_policy(client, gate, origin, timeout)
        effective_lease = max(lease, (workers + 1) * gate.spacing + timeout + .5)
        event("crawl_started", workers=workers, spacing_seconds=gate.spacing, lease_seconds=effective_lease)

        async def run_pool():
            async with asyncio.TaskGroup() as pool:
                for _ in range(workers):
                    pool.create_task(worker(client, gate, policy, origin, timeout, effective_lease, max_attempts))

        task = asyncio.create_task(run_pool())
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=.25)
                if not task.done():
                    await check_guard(guard)
            await task
        finally:
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        event("crawl_drained", workers=workers)
