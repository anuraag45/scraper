import unittest
from unittest.mock import patch

import httpx

from webbench import public_study as live


class PublicStudy(unittest.TestCase):
    def test_anchors(self):
        self.assertEqual(live.offsets("é x86\\_64", ["X86_64", "missing"]), [10, None])
        self.assertEqual(live.offsets("12", ["1."]), [None])

    def test_html(self):
        raw = b"<main>value<nav>ignore</nav><script>wrong</script></main>"
        self.assertEqual(live.visible(raw, "html"), "value")

    def test_locked_sources(self):
        with self.assertRaises(ValueError):
            live.url(1000)

    @patch("builtins.print")
    def test_quota(self, log):
        def handler(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(404)
            if req.url.host == "r.jina.ai":
                return httpx.Response(429)
            return httpx.Response(200, text="<p>safe</p>")

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            study = live.collect(client, lambda _: None)
        self.assertEqual(len(study["rows"]), 36)
        self.assertEqual(sum(r["error"] == "skipped" for r in study["rows"]), 11)


class PublicReplay(unittest.TestCase):
    def test_boundaries(self):
        from webbench.public_report import evaluate
        r = dict(error=None, ends=[1, 50, 16384], text_bytes=20000,
                 sha256="f"*64, status=200, ms=5000)
        self.assertTrue(evaluate(r)["within"])
        self.assertTrue(evaluate(r)["compact"])
        self.assertFalse(evaluate(dict(r, ms=5001))["within"])
        self.assertFalse(evaluate(dict(r, ends=[1, 50, 16385]))["compact"])
        self.assertFalse(evaluate(dict(r, ends=[1, None, 3]))["full"])
        with self.assertRaises(ValueError):
            evaluate(dict(r, ends=[1, 50, 30000]))

    @patch("builtins.print")
    def test_replay(self, log):
        from webbench.public_report import summarize

        def handler(req):
            if req.url.path == "/robots.txt":
                return httpx.Response(404)
            return httpx.Response(200, text="<main>no anchors</main>")

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            study = live.collect(client, lambda _: None)
        self.assertEqual(summarize(study)["paired"]["jina vs markdown"]["neither"], 12)
        study["rows"].pop()
        with self.assertRaises(ValueError):
            summarize(study)
        study["rows"].append(study["rows"][0])
        with self.assertRaises(ValueError):
            summarize(study)
