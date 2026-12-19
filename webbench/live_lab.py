"""Private, persistent custom URL experiments using the single-host queue."""
import csv
import io
import json
import os
import secrets
import statistics
import time
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import store
from .live_fetch import PROVIDERS, RetrievalError, allowed_hosts, retrieve, validate_url

SCHEMA = """
CREATE TABLE IF NOT EXISTS live_runs (
 id TEXT PRIMARY KEY, token TEXT UNIQUE, config TEXT NOT NULL, state TEXT NOT NULL,
 started REAL NOT NULL, ended REAL);
CREATE TABLE IF NOT EXISTS live_jobs (
 run TEXT NOT NULL REFERENCES live_runs(id), n INTEGER NOT NULL, url TEXT NOT NULL,
 provider TEXT NOT NULL, state TEXT NOT NULL, lease REAL, owner TEXT, result TEXT,
 PRIMARY KEY(run,n));
CREATE INDEX IF NOT EXISTS live_queue ON live_jobs(state,lease);
"""


def init():
    with store.db() as conn:
        conn.executescript(SCHEMA)


class LiveConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    urls: list[str] = Field(min_length=1, max_length=5)
    objective: str = Field(min_length=1, max_length=500)
    expected: dict[str, str] = Field(default_factory=dict, max_length=10)
    providers: list[str] = Field(min_length=1, max_length=2)
    repetitions: int = Field(default=1, ge=1, le=3)
    deadline_ms: int = Field(default=10000, ge=1000, le=15000)
    text_budget: int = Field(default=16384, ge=256, le=32768)
    minimum_reliability: float = Field(default=1.0, ge=0, le=1)
    minimum_coverage: float = Field(default=1.0, ge=0, le=1)

    @model_validator(mode="after")
    def validate_inputs(self):
        if (not self.objective.strip() or len(set(self.urls)) != len(self.urls)
                or len(set(self.providers)) != len(self.providers)
                or not set(self.providers) <= PROVIDERS.keys()):
            raise ValueError("invalid or duplicate input")
        for url in self.urls:
            try:
                validate_url(url)
            except RetrievalError as exc:
                raise ValueError(str(exc)) from exc
        if any(not key.strip() or len(key) > 100 or not value.strip() or len(value) > 200
               for key, value in self.expected.items()):
            raise ValueError("invalid expected literal")
        return self


def enabled():
    return os.getenv("WEBBENCH_CUSTOM_LIVE", "") == "yes" and bool(allowed_hosts())


def private_access(authorization: str = Header(default="")):
    token = os.getenv("WEBBENCH_TOKEN", "")
    if len(token) < 24 or not secrets.compare_digest(authorization.encode(), ("Bearer " + token).encode()):
        raise HTTPException(401, "private lab token required")


router = APIRouter(prefix="/api/v1/live", dependencies=[Depends(private_access)])


def score(config, result):
    text = " ".join(result.get("text", "").casefold().split())
    checks = {key: {"expected": value, "present": " ".join(value.casefold().split()) in text}
              for key, value in config["expected"].items()}
    result.update(literal_checks=checks, literal_coverage=(sum(c["present"] for c in checks.values()) / len(checks)
                                                         if checks else None), factual_accuracy=None)
    return result


def enqueue(config, token):
    if not enabled():
        raise HTTPException(503, "custom retrieval is disabled; configure an authorized host allowlist")
    run = uuid.uuid4().hex
    raw = json.dumps(config, sort_keys=True)
    with store.db() as conn:
        previous = conn.execute("SELECT id,config FROM live_runs WHERE token=?", (token,)).fetchone()
        if previous:
            if previous["config"] != raw:
                raise ValueError("idempotency conflict")
            return previous["id"]
        if conn.execute("SELECT count(*) FROM live_runs WHERE ended IS NULL").fetchone()[0] >= 3:
            raise HTTPException(429, "live queue full")
        if conn.execute("SELECT count(*) FROM live_runs WHERE started>?", (time.time() - 3600,)).fetchone()[0] >= 10:
            raise HTTPException(429, "hourly live run limit")
        conn.execute("INSERT INTO live_runs VALUES(?,?,?,?,?,NULL)", (run, token, raw, "queued", time.time()))
        jobs = [(url, provider) for _ in range(config["repetitions"]) for url in config["urls"]
                for provider in config["providers"]]
        conn.executemany("INSERT INTO live_jobs(run,n,url,provider,state) VALUES(?,?,?,?,'queued')",
                         [(run, n, url, provider) for n, (url, provider) in enumerate(jobs)])
    return run


def finish_runs(conn):
    conn.execute("""UPDATE live_runs SET state='completed',ended=? WHERE ended IS NULL AND NOT EXISTS
                  (SELECT 1 FROM live_jobs WHERE run=live_runs.id AND state IN ('queued','running'))""",
                 (time.time(),))


def work():
    if not enabled():
        return False
    owner = uuid.uuid4().hex
    with store.db() as conn:
        # Requests left ambiguous by a crashed worker are recorded as failed.
        conn.execute("UPDATE live_jobs SET state='failed',result=? WHERE state='running' AND lease<?",
                     (json.dumps({"error": "worker_lease_expired"}), time.time()))
        finish_runs(conn)
        if conn.execute("SELECT 1 FROM live_jobs WHERE state='running'").fetchone():
            return False
        job = conn.execute("""SELECT j.*,r.config FROM live_jobs j JOIN live_runs r ON j.run=r.id
                           WHERE j.state='queued' AND r.ended IS NULL ORDER BY r.started,j.n LIMIT 1""").fetchone()
        if not job:
            return False
        conn.execute("UPDATE live_jobs SET state='running',owner=?,lease=? WHERE run=? AND n=?",
                     (owner, time.time() + 90, job["run"], job["n"]))
        conn.execute("UPDATE live_runs SET state='running' WHERE id=?", (job["run"],))
    config = json.loads(job["config"])
    started = time.time()
    try:
        result = score(config, retrieve(job["url"], job["provider"], config["text_budget"], config["deadline_ms"]))
    except Exception:
        result = score(config, {"error": "unexpected_worker_failure", "ms": (time.time()-started)*1000})
    result.update(started=started, ended=time.time())
    state = "done" if not result["error"] else "failed"
    with store.db() as conn:
        conn.execute("UPDATE live_jobs SET state=?,result=? WHERE run=? AND n=? AND owner=? AND state='running'",
                     (state, json.dumps(result), job["run"], job["n"], owner))
        finish_runs(conn)
    time.sleep(1)
    return True


def report(run):
    with store.db() as conn:
        row = conn.execute("SELECT * FROM live_runs WHERE id=?", (run,)).fetchone()
        if not row:
            raise KeyError(run)
        config = json.loads(row["config"])
        jobs = [dict(n=j["n"], source=j["url"], provider=j["provider"], state=j["state"],
                     result=json.loads(j["result"]) if j["result"] else None)
                for j in conn.execute("SELECT * FROM live_jobs WHERE run=? ORDER BY n", (run,))]
    summary = []
    for provider in config["providers"]:
        cohort = [j for j in jobs if j["provider"] == provider]
        good = [j["result"] for j in cohort if j["state"] == "done"]
        completed = len(good)
        latency = statistics.median(r["ms"] for r in good) if good else None
        coverage = (sum(r["literal_coverage"] for r in good) / len(cohort) if config["expected"] else None)
        summary.append(dict(provider=provider, attempts=len(cohort), successful=completed,
                            success_rate=completed / len(cohort), median_ms=latency,
                            literal_coverage=coverage, factual_accuracy=None, vendor_cost_usd=None))
    eligible = [r for r in summary if r["successful"] >= 2 and r["median_ms"] is not None
                and r["success_rate"] >= config["minimum_reliability"]
                and (r["literal_coverage"] is None or r["literal_coverage"] >= config["minimum_coverage"])]
    winner = min(eligible, key=lambda r: r["median_ms"])["provider"] if eligible and row["state"] == "completed" else None
    return dict(id=run, state=row["state"], started=row["started"], ended=row["ended"], config=config,
                jobs=jobs, summary=summary, recommendation=winner, mode="live_literal_coverage_v1",
                limitations="A recommendation requires at least two successful requests. Literal presence does not establish factual correctness. Local network and infrastructure costs are unmeasured. Objective is recorded, not interpreted by a model.")


@router.get("/providers")
def providers():
    return {name: {"label": label, "available": enabled(), "operation": "document text"}
            for name, label in PROVIDERS.items()}


@router.post("/runs", status_code=202)
def submit(config: LiveConfig, idempotency_key: str | None = Header(default=None, max_length=100)):
    return report(enqueue(config.model_dump(), idempotency_key))


@router.get("/runs")
def history():
    with store.db() as conn:
        return [dict(row) for row in conn.execute("SELECT id,state,started,ended FROM live_runs ORDER BY started DESC LIMIT 50")]


@router.get("/runs/{run}")
def get_run(run: str):
    return report(run)


@router.post("/runs/{run}/cancel")
def cancel(run: str):
    with store.db() as conn:
        conn.execute("UPDATE live_runs SET state='cancelled',ended=? WHERE id=? AND ended IS NULL", (time.time(), run))
        conn.execute("UPDATE live_jobs SET state='cancelled' WHERE run=? AND state IN ('queued','running')", (run,))
    return report(run)


def csv_safe(value):
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


@router.get("/runs/{run}/csv")
def export_csv(run: str):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["source", "provider", "state", "elapsed_ms", "literal_coverage", "error"])
    for job in report(run)["jobs"]:
        result = job["result"] or {}
        writer.writerow([csv_safe(value) for value in (job["source"], job["provider"], job["state"],
                        result.get("ms"), result.get("literal_coverage"), result.get("error"))])
    return Response(output.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="webbench-live.csv"'})
