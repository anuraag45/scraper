import contextlib
import io
import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from webbench.api import app
from webbench.store import drain


class API(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        token = "x"*28
        self.enterContext(patch.dict(os.environ, WEBBENCH_DB=directory+"/test.db", WEBBENCH_TOKEN=token))
        self.client = self.enterContext(TestClient(app, base_url="http://testserver/api/v1/"))
        self.headers = {"Authorization": "Bearer "+token}

    def test_denied(self):
        self.assertEqual(self.client.post("runs", json={}).status_code, 401)
        for body in ({"url": "http://localhost"}, {"tools": ["live"]}, {"tools": ["basic"]*2}):
            self.assertEqual(self.client.post("runs", json=body, headers=self.headers).status_code, 422)
        self.assertEqual(self.client.get("runs/absent").status_code, 404)

    def test_workflow(self):
        run = self.client.post("runs", json={"suites": ["research"]}, headers=self.headers).json()["id"]
        with contextlib.redirect_stdout(io.StringIO()):
            drain()
        result = self.client.get("results", params=dict(run=run, limit=1)).json()
        self.assertEqual(result["total"], 540)
        row = result["items"][0]
        evidence = self.client.get("evidence/"+row["id"], params=dict(run=run, tool=row["tool"]))
        self.assertIn("expected", evidence.json()["case"])
        body = dict(run=run, suite="research", signal="cross-check")
        self.assertEqual(self.client.post("recommendations", json=body, headers=self.headers).json()["tool"], "verify")
        body["cap"] = 1
        self.assertIsNone(self.client.post("recommendations", json=body, headers=self.headers).json()["tool"])

    def test_dashboard(self):
        for path in ("/", "/app.js", "/style.css", "/openapi.json", "/health/ready"):
            response = self.client.get("http://testserver"+path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn("X-Request-ID", response.headers)

    def test_public_measurements(self):
        from webbench.public_report import summarize
        for trial in ("first", "second"):
            response = self.client.get("public-studies/"+trial)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(summarize(response.json())["n"], 12)
        self.assertEqual(self.client.get("public-studies/other").status_code, 404)
        fixture = self.client.get("datasets/text-fixtures-v1")
        self.assertEqual(fixture.status_code, 200)
        self.assertEqual(fixture.json()["count"], 60)
