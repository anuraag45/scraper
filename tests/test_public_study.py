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
