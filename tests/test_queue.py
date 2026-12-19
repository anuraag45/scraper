import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webbench import store
from webbench.config import Config


class Queue(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.enterContext(patch.dict(os.environ, WEBBENCH_DB=str(self.path/"test.db")))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        store.init()
        self.config = Config(suites=["page"]).model_dump()

    def test_recovery(self):
        run = store.enqueue(self.config, "once")
        self.assertEqual(store.enqueue(self.config, "once"), run)
        with self.assertRaises(ValueError):
            store.enqueue(dict(self.config, seed=0), "once")
        store.claim()
        with store.db() as c:
            c.execute("UPDATE jobs SET lease=0")
        store.drain()
        self.assertEqual(store.status(run)["counts"], {"done": 540})
        path = self.path/"result.json"
        report = store.report(run)
        path.write_text(json.dumps(report))
        self.assertEqual(store.replay(path), 540)
        report["rows"][0]["metrics"]["success"] = -1
        path.write_text(json.dumps(report))
        with self.assertRaises(ValueError):
            store.replay(path)

    def test_cancel(self):
        run = store.enqueue(self.config)
        store.claim()
        store.cancel(run)
        self.assertFalse(store.work())
        self.assertEqual(store.status(run)["counts"], {"cancelled": 540})

    def test_budget(self):
        with self.assertRaises(ValueError):
            store.enqueue(dict(self.config, budget=5))

    def test_dead(self):
        run = store.enqueue(dict(self.config, tools=["basic"]))
        with patch.object(store, "execute", side_effect=TimeoutError):
            store.drain()
        self.assertEqual(store.status(run)["state"], "failed")
        self.assertEqual(store.status(run)["counts"], {"dead": 180})

    def test_drift(self):
        a = store.enqueue(self.config)
        b = store.enqueue(dict(self.config, fault=True))
        store.drain()
        self.assertFalse(store.compare(a, a))
        self.assertEqual(store.compare(a, b)[0]["tool"], "verify")
        store.compare(a, b)
        with store.db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM alerts").fetchone()[0], 2)

    def test_backup(self):
        run = store.enqueue(self.config)
        with contextlib.closing(sqlite3.connect(os.environ["WEBBENCH_DB"])) as src:
            with contextlib.closing(sqlite3.connect(self.path/"copy.db")) as copy:
                src.backup(copy)
                self.assertEqual(copy.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(copy.execute("SELECT id FROM runs").fetchone()[0], run)

    def test_experiment(self):
        run = store.enqueue(Config().model_dump())
        store.drain()
        experiment = store.report(run, experiment=True)["research"]
        evidence = experiment["policies"]["evidence"]
        self.assertEqual(evidence["n"], 240)
        self.assertEqual(experiment["policies"]["reordered"], evidence)
        self.assertLess(evidence["units"], experiment["policies"]["verify"]["units"])
        self.assertTrue(all(x["id"].startswith("holdout-") for x in experiment["trace"]))
        self.assertTrue(all(x["units"] <= 3 for x in experiment["trace"] if x["policy"] == "capped"))
