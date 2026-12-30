"""Bulk infrastructure contracts. PostgreSQL tests use the disposable CI database."""
import asyncio
import itertools
import os
import unittest

import httpx
import psycopg

from webbench.infrastructure import crawler, storage


class DatasetTests(unittest.TestCase):
    def test_reproducible_and_seeded(self):
        records = list(storage.generate(20, 123))
        self.assertEqual(records, list(storage.generate(20, 123)))
        self.assertNotEqual(records, list(storage.generate(20, 456)))
        self.assertEqual(len({row["record_id"] for row in records}), 20)
        self.assertEqual(storage.validate(records[0])[0], records[0]["record_id"])
        for override in (
            {"record_id": ""}, {"status": True}, {"status": 99},
            {"observed_at": "2020-01-01"}, {"body": "x" * 65537},
            {"source": "a\x00b"}, {"source": "\ud800"},
        ):
            with self.subTest(override=override), self.assertRaises(ValueError):
                storage.validate(records[0] | override)

    def test_origin_requires_explicit_local_mode(self):
        with self.assertRaises(ValueError):
            crawler.Origin("http://127.0.0.1:3000")
        with self.assertRaises(ValueError):
            crawler.Origin("https://example.com/path")
        origin = crawler.Origin("http://127.0.0.1:3000", local=True)
        self.assertEqual(origin.url("/ok?id=1"), "http://127.0.0.1:3000/ok?id=1")
        self.assertEqual(origin.path("/parent/../ok?id=1"), "/ok?id=1")
        for path in ["//example.com/", "/\\example.com/", "https://example.com", "/a#fragment", "/robots.txt"]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                origin.url(path)

    def test_backoff_is_bounded(self):
        self.assertEqual([crawler.backoff(i) for i in (1, 2, 3, 100)], [.25, .5, 1, 30])
        self.assertEqual(crawler.retry_after("120"), 120)
        self.assertEqual(crawler.retry_after("invalid"), 0)


class PolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_robots_deny_and_rate_before_request(self):
        requests = []

        def respond(request):
            requests.append((request.url.path, asyncio.get_running_loop().time()))
            body = (b"User-agent: *\nDisallow: /closed/*\nAllow: /closed/ok$\nCrawl-delay: 0.03\n"
                    if request.url.path == "/robots.txt" else b"fixture")
            return httpx.Response(200, stream=httpx.ByteStream(body))

        transport = httpx.MockTransport(respond)
        async with httpx.AsyncClient(transport=transport) as client:
            gate = crawler.HostGate(500)
            origin = crawler.Origin("https://fixture.example")
            policy = await crawler.robots_policy(client, gate, origin, 1)
            paths = ["/closed/no", "/closed/ok", "/open"]
            results = await asyncio.gather(
                *(crawler.retrieve(client, gate, policy, origin, path, 1) for path in paths)
            )
        self.assertEqual([row["state"] for row in results], ["denied", "done", "done"])
        self.assertEqual([path for path, _ in requests], ["/robots.txt", "/closed/ok", "/open"])
        self.assertAlmostEqual(gate.spacing, .03)
        self.assertTrue(all(right[1] - left[1] >= .029 for left, right in itertools.pairwise(requests)))


@unittest.skipUnless(os.getenv("WEBBENCH_TEST_POSTGRES_URL"), "requires disposable PostgreSQL")
class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = psycopg.connect(os.environ["WEBBENCH_TEST_POSTGRES_URL"])
        self.addCleanup(self.db.close)
        # Roll back all test DDL and state even if a test fails.
        self.db.execute("SET LOCAL search_path TO pg_temp, public")
        storage.init(self.db, temporary=True)

    def test_batch_validation_and_idempotent_replay(self):
        records = list(storage.generate(3, 123))
        wrong = records[0] | {"body": "later conflicting duplicate"}
        invalid = records[1] | {"status": 42}
        received = [records[0], wrong, invalid, *records[1:]]
        stats = storage.ingest(self.db, received, batch_size=2, commit=False)
        self.assertEqual(stats, {"seen": 5, "invalid": 1, "inserted": 3, "duplicates": 1})
        self.assertEqual(storage.ingest(self.db, records, commit=False)["inserted"], 0)
        self.assertEqual(
            self.db.execute("SELECT body FROM documents WHERE record_id=%s",
                            (records[0]["record_id"],)).fetchone()[0], records[0]["body"],
        )

    def test_expired_lease_is_fenced_and_checkpoint_is_atomic(self):
        origin = "http://127.0.0.1:9000"
        self.assertEqual(storage.enqueue(self.db, origin, ["/1", "/1"]), 1)
        first = storage.claim(self.db, origin, lease=10, max_attempts=3)
        self.expire_leases()
        second = storage.claim(self.db, origin, lease=10, max_attempts=3)
        self.assertEqual(second["attempts"], 2)
        self.assertFalse(storage.finish(self.db, first, state="done", status=200, body="stale"))
        self.assertTrue(storage.finish(self.db, second, state="done", status=200, body="ok"))
        self.assertFalse(storage.finish(self.db, second, state="done", status=200, body="again"))
        self.assertEqual(self.db.execute("SELECT state, body FROM crawl_jobs").fetchall(), [("done", "ok")])

    def test_last_lost_attempt_becomes_failed(self):
        origin = "http://127.0.0.1:9000"
        storage.enqueue(self.db, origin, ["/1"])
        storage.claim(self.db, origin, lease=1, max_attempts=1)
        self.expire_leases()
        self.assertIsNone(storage.claim(self.db, origin, lease=1, max_attempts=1))
        self.assertEqual(self.db.execute("SELECT state, error FROM crawl_jobs").fetchone(),
                         ("failed", "lease_expired"))

    def expire_leases(self):
        self.db.execute("""UPDATE crawl_jobs SET lease_until=clock_timestamp() - interval '1 sec',
                                                due_at=clock_timestamp() - interval '1 sec'""")
