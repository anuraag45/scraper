"""Single-host WAL queue. Write locks cover claims, never provider execution."""
import json
import os
import platform
import sqlite3
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from .analysis import drift, research, summarize
from .data import UNITS, dataset, digest, manifest, task
from .retrieval import retrieve, score

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(
 id TEXT PRIMARY KEY, token TEXT UNIQUE, config TEXT NOT NULL, state TEXT NOT NULL,
 started REAL NOT NULL, ended REAL, metadata TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(
 run TEXT REFERENCES runs(id), item TEXT, tool TEXT, state TEXT NOT NULL,
 attempts INTEGER DEFAULT 0, lease REAL DEFAULT 0, owner TEXT,
 result TEXT, error TEXT, PRIMARY KEY(run,item,tool));
CREATE INDEX IF NOT EXISTS queue ON jobs(state,lease,run);
CREATE TABLE IF NOT EXISTS alerts(
 current TEXT REFERENCES runs(id), baseline TEXT REFERENCES runs(id),
 body TEXT, PRIMARY KEY(current,baseline));
PRAGMA user_version=1;
"""


@contextmanager
def db():
    con = sqlite3.connect(os.getenv("WEBBENCH_DB", "bench.db"), timeout=15, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN IMMEDIATE")
        yield con
        con.commit()
    finally:
        con.close()


def init():
    with db() as c:
        c.commit()
        c.execute("PRAGMA journal_mode=WAL")
        if c.execute("PRAGMA user_version").fetchone()[0] > 1:
            raise RuntimeError("newer database")
        c.executescript(SCHEMA)


def revision():
    if os.getenv("WEBBENCH_REVISION"):
        return os.environ["WEBBENCH_REVISION"]
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], timeout=2,
                                       stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return os.getenv("WEBBENCH_REVISION", "unversioned")


def enqueue(config, token=None):
    run = uuid.uuid4().hex
    seed = config["seed"]
    raw = json.dumps(config, sort_keys=True)
    meta = dict(revision=revision(), python=platform.python_version(), mode="synthetic",
                dataset=manifest(seed)["sha256"], scoring="grounded-v1", judge=None,
                fingerprint=digest(config), units=UNITS)
    with db() as c:
        previous = c.execute("SELECT id,config FROM runs WHERE token=?", (token,)).fetchone()
        if previous:
            if previous["config"] != raw:
                raise ValueError("idempotency conflict")
            return previous["id"]
        if c.execute("SELECT count(*) FROM runs WHERE ended IS NULL").fetchone()[0] >= 8:
            raise ValueError("queue full")
        jobs = [(run, i, t, "queued") for i, r in dataset(seed).items()
                if r["suite"] in config["suites"] for t in config["tools"]]
        if not jobs or sum(UNITS[t] for _, _, t, _ in jobs) > config["budget"]:
            raise ValueError("empty or over budget")
        c.execute("INSERT INTO runs VALUES(?,?,?,?,?,NULL,?)",
                  (run, token, raw, "queued", time.time(), json.dumps(meta)))
        c.executemany("INSERT INTO jobs(run,item,tool,state) VALUES(?,?,?,?)", jobs)
    return run


def status(run):
    with db() as c:
        r = c.execute("SELECT * FROM runs WHERE id=?", (run,)).fetchone()
        if not r:
            raise KeyError(run)
        counts = dict(c.execute("SELECT state,count(*) FROM jobs WHERE run=? GROUP BY state", (run,)))
        return dict(id=run, state=r["state"], counts=counts, config=json.loads(r["config"]),
                    metadata=json.loads(r["metadata"]), started=r["started"], ended=r["ended"])


def cancel(run):
    with db() as c:
        c.execute("UPDATE runs SET state='cancelled',ended=? WHERE id=? AND ended IS NULL",
                  (time.time(), run))
        c.execute("UPDATE jobs SET state='cancelled' WHERE run=? AND state IN ('queued','active')",
                  (run,))
    return status(run)


def claim():
    owner = uuid.uuid4().hex
    now = time.time()
    with db() as c:
        c.execute("UPDATE jobs SET state='queued' WHERE state='active' AND lease<?", (now,))
        run = c.execute("SELECT * FROM runs WHERE ended IS NULL AND EXISTS "
                        "(SELECT 1 FROM jobs WHERE run=runs.id AND state='queued') "
                        "ORDER BY started LIMIT 1").fetchone()
        if not run:
            return None
        jobs = c.execute("SELECT item,tool,attempts FROM jobs WHERE run=? AND state='queued' LIMIT 24",
                         (run["id"],)).fetchall()
        c.execute("UPDATE runs SET state='running' WHERE id=?", (run["id"],))
        c.executemany("UPDATE jobs SET state='active',lease=?,owner=?,attempts=attempts+1 "
                      "WHERE run=? AND item=? AND tool=?",
                      [(now+60, owner, run["id"], j["item"], j["tool"]) for j in jobs])
    return run["id"], json.loads(run["config"]), owner, jobs


def execute(row, tool, fault=False):
    start = time.perf_counter_ns()
    request = task(row)
    if fault and tool == "verify":
        request = dict(request, pages={k: v.split("<table>", 1)[0]
                                       or "<main></main>" for k, v in row["pages"].items()})
    output = retrieve(tool, request)
    ms = (time.perf_counter_ns()-start)/1e6
    return dict(id=row["id"], suite=row["suite"], signal=row["signal"], tool=tool,
                case_hash=digest(row), output=output, metrics=score(row, output), ms=ms,
                timestamp=time.time())


def work():
    batch = claim()
    if not batch:
        return False
    run, config, owner, jobs = batch
    updates = []
    for item, tool, attempts in jobs:
        try:
            if attempts >= 3:
                raise TimeoutError("lease retries exhausted")
            value = execute(dataset(config["seed"])[item], tool, config["fault"])
            state, result, error = "done", json.dumps(value), None
        except Exception as exc:
            state = "dead" if attempts >= 2 else "queued"
            result, error = None, type(exc).__name__
        updates.append((state, result, error, run, item, tool, owner))
    with db() as c:
        c.executemany("UPDATE jobs SET state=?,result=?,error=? WHERE run=? AND item=? AND tool=? "
                      "AND owner=? AND state='active'", updates)
        counts = dict(c.execute("SELECT state,count(*) FROM jobs WHERE run=? GROUP BY state", (run,)))
        if not ("active" in counts or "queued" in counts or "cancelled" in counts):
            state = "completed" if "dead" not in counts else ("partial_failure" if "done" in counts else "failed")
            c.execute("UPDATE runs SET state=?,ended=? WHERE id=? AND ended IS NULL",
                      (state, time.time(), run))
    print(json.dumps(dict(run=run, counts=counts, batch=len(jobs))), flush=True)
    return True


def drain(threads=4):
    def loop():
        while work():
            pass
    with ThreadPoolExecutor(max_workers=threads) as pool:
        futures = [pool.submit(loop) for _ in range(threads)]
        for f in futures:
            f.result()


def rows(run):
    with db() as c:
        records = c.execute("SELECT result FROM jobs WHERE run=? AND state='done' ORDER BY item,tool",
                            (run,)).fetchall()
    return [json.loads(r[0]) for r in records]


def report(run, experiment=False):
    info = status(run)
    results = rows(run)
    return dict(run=info, summary=summarize(results), rows=results,
                research=research(results) if experiment and info["state"] == "completed" else {})


def compare(before, after):
    a, b = status(before), status(after)
    for key in ("dataset", "scoring", "judge"):
        if a["metadata"][key] != b["metadata"][key]:
            raise ValueError("incompatible runs")
    if a["state"] != "completed" or b["state"] != "completed":
        raise ValueError("incomplete run")
    alerts = drift(rows(before), rows(after))
    with db() as c:
        c.execute("INSERT OR IGNORE INTO alerts VALUES(?,?,?)", (after, before, json.dumps(alerts)))
    return alerts


def replay(path):
    doc = json.loads(Path(path).read_text())
    config = doc["run"]["config"]
    source = dataset(config["seed"])
    if manifest(config["seed"])["sha256"] != doc["run"]["metadata"]["dataset"]:
        raise ValueError("source mismatch")
    expected = {(i, t) for i, r in source.items() if r["suite"] in config["suites"]
                for t in config["tools"]}
    for row in doc["rows"]:
        expected.remove((row["id"], row["tool"]))
        case = source[row["id"]]
        if row["case_hash"] != digest(case) or row["metrics"] != score(case, row["output"]):
            raise ValueError("replay mismatch")
    if expected or summarize(doc["rows"]) != doc["summary"]:
        raise ValueError("incomplete or inconsistent report")
    if doc.get("research") and research(doc["rows"]) != doc["research"]:
        raise ValueError("routing replay mismatch")
    return len(doc["rows"])
