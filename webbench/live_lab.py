"""Private, persistent custom URL experiments using the single-host queue."""
import csv
import hashlib
import io
import json
import logging
import os
import random
import math
import re
import statistics
import threading
import time
import uuid
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import live_access, live_db
from .live_fetch import PROVIDERS, RetrievalError, allowed_hosts, retrieve, retrieve_isolated, validate_url

SCHEMA = """
CREATE TABLE IF NOT EXISTS live_runs (
 id TEXT PRIMARY KEY, token TEXT UNIQUE, config TEXT NOT NULL, state TEXT NOT NULL,
 started DOUBLE PRECISION NOT NULL, ended DOUBLE PRECISION, principal TEXT NOT NULL DEFAULT 'operator');
CREATE TABLE IF NOT EXISTS live_jobs (
 run TEXT NOT NULL REFERENCES live_runs(id), n INTEGER NOT NULL, url TEXT NOT NULL,
 provider TEXT NOT NULL, state TEXT NOT NULL, lease DOUBLE PRECISION, owner TEXT, result TEXT,
 PRIMARY KEY(run,n));
CREATE INDEX IF NOT EXISTS live_queue ON live_jobs(state,lease);
CREATE TABLE IF NOT EXISTS live_usage (kind TEXT NOT NULL, scope TEXT NOT NULL, at DOUBLE PRECISION NOT NULL, amount INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS live_usage_scope ON live_usage(kind,scope,at);
CREATE TABLE IF NOT EXISTS live_reviews (
 run TEXT NOT NULL REFERENCES live_runs(id) ON DELETE CASCADE, job INTEGER NOT NULL,
 revision INTEGER NOT NULL, verdict TEXT NOT NULL, rationale TEXT NOT NULL,
 evidence_hash TEXT NOT NULL, created DOUBLE PRECISION NOT NULL, PRIMARY KEY(run,job,revision));
CREATE TABLE IF NOT EXISTS live_shares (
 id TEXT PRIMARY KEY, run TEXT NOT NULL REFERENCES live_runs(id) ON DELETE CASCADE,
 token_hash TEXT UNIQUE NOT NULL, snapshot TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS live_schedules (
 principal TEXT PRIMARY KEY, config TEXT NOT NULL, source TEXT NOT NULL,
 next_due DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION NOT NULL,
 last_run TEXT, last_status TEXT);
"""

wake = threading.Event()
logger = logging.getLogger(__name__)


def init():
    if live_access.public_mode():
        live_access.secret()
        if os.getenv("RENDER") == "true" and os.getenv("WEBBENCH_LOCAL_PUBLIC_TEST") == "yes":
            raise RuntimeError("local public test settings are prohibited on Render")
        if not live_db.database_url() and os.getenv("WEBBENCH_LOCAL_PUBLIC_TEST") != "yes":
            raise RuntimeError("public execution requires a durable PostgreSQL database")
    live_db.migrate(SCHEMA)


class LiveConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    urls: list[str] = Field(min_length=1, max_length=5)
    objective: str = Field(min_length=1, max_length=500)
    expected: dict[str, str | list[str]] = Field(default_factory=dict, max_length=10)
    providers: list[str] = Field(min_length=1, max_length=2)
    repetitions: int = Field(default=1, ge=1, le=20)
    warmups: int = Field(default=0, ge=0, le=1)
    deadline_ms: int = Field(default=10000, ge=1000, le=15000)
    text_budget: int = Field(default=16384, ge=256, le=65536)
    minimum_reliability: float = Field(default=1.0, ge=0, le=1)
    minimum_coverage: float = Field(default=1.0, ge=0, le=1)
    authorized: bool = False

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
        for key, value in self.expected.items():
            scoped = key.startswith(("https://", "http://")) or isinstance(value, list)
            values = value if isinstance(value, list) else [value]
            if (not key.strip() or (scoped and key not in self.urls) or (not scoped and len(key) > 100)
                    or not 1 <= len(values) <= 10 or any(not v.strip() or len(v) > 200 for v in values)):
                raise ValueError("expected answers must be named strings or submitted URL keys with one to ten strings")
        if self.repetitions not in (1, 2, 3, 5, 10, 20):
            raise ValueError("choose 1, 3, 5, 10 or 20 repetitions (legacy 2 also supported)")
        count = len(self.urls) * len(self.providers) * (self.repetitions + self.warmups)
        if count > 40:
            raise ValueError("maximum 40 requests per private run including warmups")
        if live_access.public_mode() and count > 4:
            raise ValueError("public workspace maximum is four requests per run")
        if live_access.public_mode() and not self.authorized:
            raise ValueError("confirm that you have permission to retrieve the submitted URLs")
        return self


def enabled():
    return os.getenv("WEBBENCH_CUSTOM_LIVE", "") == "yes" and (live_access.public_mode() or bool(allowed_hosts()))


router = APIRouter(prefix="/api/v1/live")


def expected_for(config, source):
    checks = {}
    for key, value in config.get("expected", {}).items():
        if key in config.get("urls", []):
            if key == source:
                for index, literal in enumerate(value if isinstance(value, list) else [value]):
                    checks[f"{key}#{index+1}"] = literal
        elif isinstance(value, str):
            checks[key] = value
    return checks


def score(config, result):
    text = " ".join(result.get("text", "").casefold().split())
    checks = {key: {"expected": value, "present": " ".join(value.casefold().split()) in text}
              for key, value in expected_for(config, result.get("source")).items()} if not result.get("error") else {}
    result.update(literal_checks=checks, literal_coverage=(sum(c["present"] for c in checks.values()) / len(checks)
                                                         if checks else None), factual_accuracy=None,
                  coverage_status="retrieval_failed" if result.get("error") else "measured" if checks else "no_expectations")
    if not result.get("error"):
        words = re.findall(r"\w+", text)
        keywords = set(re.findall(r"\w{3,}", config.get("objective", "").casefold())) - {"the", "and", "for", "from", "with", "find", "retrieve", "this", "that", "into"}
        grams = list(zip(words, words[1:], words[2:], words[3:], words[4:]))
        result.update(expected_completeness=result["literal_coverage"],
                      keyword_coverage=len(keywords & set(words))/len(keywords) if keywords else None,
                      duplicate_content_ratio=1-len(set(grams))/len(grams) if grams else None)
    return result


def coverage_summary(results):
    checks = [item for result in results for item in result.get("literal_checks", {}).values()]
    return dict(literal_coverage=sum(c["present"] for c in checks)/len(checks) if checks else None,
                matched_literals=sum(c["present"] for c in checks), expected_literals=len(checks),
                coverage_status="measured" if checks else "no_expectations" if results else "no_successful_retrieval")


def enqueue_locked(conn, config, token, principal="operator", source="operator"):
    if not enabled():
        raise HTTPException(503, "custom retrieval is disabled; configure an authorized host allowlist")
    run = uuid.uuid4().hex
    raw = json.dumps(config, sort_keys=True)
    if token is not None and principal != "operator":
        token = hashlib.sha256(f"{principal}:{token}".encode()).hexdigest()
    jobs = []
    rng = random.Random(run)
    for _ in range(config["repetitions"] + config.get("warmups", 0)):
        batch = [(url, provider) for url in config["urls"] for provider in config["providers"]]
        rng.shuffle(batch)
        jobs.extend(batch)
    previous = conn.execute("SELECT id,config FROM live_runs WHERE token=?", (token,)).fetchone()
    if previous:
        if ({"warmups": 0} | json.loads(previous["config"])) != ({"warmups": 0} | config):
            raise ValueError("idempotency conflict")
        return previous["id"]
    if live_db.scalar(conn, "SELECT count(*) AS n FROM live_runs WHERE ended IS NULL") >= 3:
        raise HTTPException(429, "live queue full")
    if live_db.scalar(conn, "SELECT count(*) AS n FROM live_runs WHERE started>?", (time.time() - 3600,)) >= 10:
        raise HTTPException(429, "hourly live run limit")
    if live_access.public_mode():
        if live_db.scalar(conn, "SELECT count(*) AS n FROM live_runs WHERE principal=? AND ended IS NULL", (principal,)):
            raise HTTPException(429, "finish or cancel your current run first")
        conn.execute("DELETE FROM live_usage WHERE at<?", (time.time() - 86400,))
        live_access.reserve(conn, "jobs", "global", len(jobs), live_access.GLOBAL_JOBS)
        live_access.reserve(conn, "jobs", principal, len(jobs), live_access.WORKSPACE_JOBS)
        live_access.reserve(conn, "jobs", "source:" + source, len(jobs), live_access.SOURCE_JOBS)
        hosts = [urlsplit(url).hostname for url, _ in jobs]
        for host in set(hosts):
            live_access.reserve(conn, "hosts", host, hosts.count(host), live_access.HOST_JOBS)
    conn.execute("INSERT INTO live_runs(id,token,config,state,started,ended,principal) VALUES(?,?,?,?,?,NULL,?)",
                 (run, token, raw, "queued", time.time(), principal))
    conn.executemany("INSERT INTO live_jobs(run,n,url,provider,state) VALUES(?,?,?,?,'queued')",
                     [(run, n, url, provider) for n, (url, provider) in enumerate(jobs)])
    return run


def enqueue(config, token, principal="operator", source="operator"):
    with live_db.transaction() as conn:
        run = enqueue_locked(conn, config, token, principal, source)
    wake.set()
    return run


def finish_runs(conn):
    conn.execute("""UPDATE live_runs SET state='completed',ended=? WHERE ended IS NULL AND NOT EXISTS
                  (SELECT 1 FROM live_jobs WHERE run=live_runs.id AND state IN ('queued','running'))""",
                 (time.time(),))


def work():
    if not enabled():
        return False
    owner = uuid.uuid4().hex
    with live_db.transaction() as conn:
        # Requests left ambiguous by a crashed worker are recorded as failed.
        conn.execute("UPDATE live_jobs SET state='failed',result=? WHERE state='running' AND lease<?",
                     (json.dumps({"error": "worker_lease_expired"}), time.time()))
        finish_runs(conn)
        if conn.execute("SELECT 1 FROM live_jobs WHERE state='running' OR (state='cancelled' AND lease>?)", (time.time(),)).fetchone():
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
        fetcher = retrieve_isolated if live_access.public_mode() else retrieve
        result = fetcher(job["url"], job["provider"], config["text_budget"], config["deadline_ms"])
        result = score(config, {**result, "source": job["url"]})
    except Exception:
        result = score(config, {"source": job["url"], "error": "unexpected_worker_failure", "ms": (time.time()-started)*1000})
    result.update(started=started, ended=time.time())
    state = "done" if not result["error"] else "failed"
    with live_db.transaction() as conn:
        conn.execute("UPDATE live_jobs SET state=?,result=? WHERE run=? AND n=? AND owner=? AND state='running'",
                     (state, json.dumps(result), job["run"], job["n"], owner))
        conn.execute("UPDATE live_jobs SET lease=NULL,owner=NULL WHERE run=? AND n=? AND owner=?",
                     (job["run"], job["n"], owner))
        finish_runs(conn)
    time.sleep(1)
    return True


def summarize_jobs(config, jobs):
    summary = []
    for provider in config["providers"]:
        cohort = [j for j in jobs if j["provider"] == provider and not j["warmup"]]
        good = [j["result"] for j in cohort if j["state"] == "done"]
        completed = len(good)
        latency = statistics.median(r["ms"] for r in good) if good else None
        times = sorted(r["ms"] for r in good)
        coverage = coverage_summary(good)
        retained = [r["retained_bytes"] for r in good if "retained_bytes" in r]
        deadline_hits = sum(r["ms"] <= config["deadline_ms"] for r in good)
        summary.append(dict(provider=provider, attempts=len(cohort), successful=completed,
                            success_rate=completed / len(cohort), median_ms=latency,
                            p95_ms=times[math.ceil(.95*len(times))-1] if times else None,
                            min_ms=min(times) if times else None, max_ms=max(times) if times else None,
                            stdev_ms=statistics.stdev(times) if len(times)>1 else None,
                            failures=sum(j["state"] == "failed" for j in cohort),
                            deadline_success_rate=deadline_hits / len(cohort),
                            median_retained_bytes=statistics.median(retained) if retained else None,
                            truncated_requests=sum(bool(r.get("truncated")) for r in good),
                            quality={key: statistics.mean(values) if (values := [r[key] for r in good if r.get(key) is not None]) else None for key in ("expected_completeness", "keyword_coverage", "duplicate_content_ratio", "boilerplate_ratio")},
                            **coverage, per_url=[dict(source=url, **coverage_summary([j["result"] for j in cohort if j["source"] == url and j["state"] == "done"])) for url in config["urls"]], factual_accuracy=None, vendor_cost_usd=0.0,
                            total_cost_usd=None))
    return summary


def report(run, principal="operator", include_text=True):
    with live_db.transaction() as conn:
        row = conn.execute("SELECT * FROM live_runs WHERE id=? AND principal=?", (run, principal)).fetchone()
        if not row:
            raise KeyError(run)
        config = json.loads(row["config"])
        jobs = [dict(n=j["n"], source=j["url"], provider=j["provider"], state=j["state"],
                     result=json.loads(j["result"]) if j["result"] else None)
                for j in conn.execute("SELECT * FROM live_jobs WHERE run=? ORDER BY n", (run,))]
        history = []
        pooled_runs = 1
        public = live_access.public_mode() and principal != "operator"
        if public and row["state"] == "completed":
            # Keep each run's statistics separate. Only use earlier identical,
            # completed runs still retained in this workspace for the decision.
            earlier = conn.execute(
                "SELECT j.run,j.n,j.url,j.provider,j.state,j.result FROM live_jobs j "
                "JOIN live_runs r ON r.id=j.run WHERE r.principal=? AND r.config=? "
                "AND r.state='completed' AND r.ended<=? AND r.id<>? AND r.ended>=?",
                (principal, row["config"], row["started"], run, time.time() - live_access.SESSION_AGE))
            history = [dict(run=j["run"], n=j["n"], source=j["url"], provider=j["provider"],
                            state=j["state"], result=json.loads(j["result"]) if j["result"] else None)
                       for j in earlier]
            pooled_runs += len({j["run"] for j in history})
    warmup_count = config.get("warmups", 0) * len(config["urls"]) * len(config["providers"])
    for job in jobs + history:
        job["warmup"] = job["n"] < warmup_count
    if not include_text:
        for job in jobs:
            if job["result"]:
                job["result"].pop("text", None)
    summary = summarize_jobs(config, jobs)
    pooled_summary = summarize_jobs(config, jobs + history) if history else summary
    eligible = [r for r in pooled_summary if r["successful"] >= 5 and r["median_ms"] is not None
                and r["success_rate"] >= config["minimum_reliability"]
                and (r["literal_coverage"] is None or r["literal_coverage"] >= config["minimum_coverage"])]
    winner = min(eligible, key=lambda r: r["median_ms"])["provider"] if len(eligible) >= 2 and row["state"] == "completed" else None
    return dict(id=run, state=row["state"], started=row["started"], ended=row["ended"], config=config,
                jobs=jobs, summary=summary, recommendation=winner, mode="live_literal_coverage_v1",
                recommendation_summary=pooled_summary,
                limitations=(f"Recommendation uses {pooled_runs} retained matching run(s) in this workspace. "
                             "Run statistics below cover only this run. " if public else "") +
                            "A descriptive recommendation requires five successful measured requests per eligible provider, with both paths meeting thresholds. Small samples do not establish a definitive winner. Warmups are excluded. Literal presence does not establish factual correctness.")


@router.get("/mode")
def mode():
    return {"public": live_access.public_mode(), "enabled": enabled()}


@router.post("/session")
def new_session(request: Request, response: Response):
    existing = request.cookies.get(live_access.COOKIE, "")
    if live_access.public_mode() and live_access.verify(existing):
        if not live_access.origin_allowed(request):
            raise HTTPException(403, "same-origin request required")
        return {"authenticated": True}
    token = live_access.create_session(request)
    response.set_cookie(live_access.COOKIE, token, secure=True, httponly=True, samesite="strict",
                        max_age=live_access.SESSION_AGE, path="/api/v1/live")
    return {"authenticated": True, "api_token": token} if request.headers.get("x-webbench-client") == "api" else {"authenticated": True}


@router.get("/providers")
def providers(principal: str = Depends(live_access.access)):
    return {name: {"label": label, "available": enabled(), "operation": "document text"}
            for name, label in PROVIDERS.items()}


@router.post("/runs", status_code=202)
def submit(config: LiveConfig, request: Request, principal: str = Depends(live_access.access),
           idempotency_key: str | None = Header(default=None, max_length=100)):
    source = live_access.source_id(request) if live_access.public_mode() else "operator"
    return report(enqueue(config.model_dump(), idempotency_key, principal, source), principal, include_text=False)


@router.get("/runs")
def history(principal: str = Depends(live_access.access)):
    with live_db.transaction() as conn:
        return [dict(row) for row in conn.execute("SELECT id,state,started,ended FROM live_runs WHERE principal=? ORDER BY started DESC LIMIT 50", (principal,))]


@router.get("/runs/{run}")
def get_run(run: str, principal: str = Depends(live_access.access)):
    value = report(run, principal)
    wake.set()
    return value


@router.get("/runs/{run}/status")
def status(run: str, principal: str = Depends(live_access.access)):
    value = report(run, principal, include_text=False)
    wake.set()
    return value


@router.get("/runs/{run}/report")
def download_report(run: str, principal: str = Depends(live_access.access)):
    return Response(json.dumps(report(run, principal)), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="webbench-live.json"'})


@router.get("/compare")
def compare_runs(before: str, after: str, principal: str = Depends(live_access.access)):
    previous = report(before, principal, include_text=False)
    current = report(after, principal, include_text=False)
    if previous["state"] != "completed" or current["state"] != "completed" or ({"warmups": 0} | previous["config"]) != ({"warmups": 0} | current["config"]):
        raise HTTPException(409, "compare completed runs with matching configurations")
    pairs = []
    order = lambda job: (job["warmup"], job["provider"], job["source"], job["n"])
    for old, new in zip(sorted(previous["jobs"], key=order), sorted(current["jobs"], key=order), strict=True):
        if (old["warmup"], old["provider"], old["source"]) != (new["warmup"], new["provider"], new["source"]):
            raise HTTPException(409, "unmatched requests")
        a, b = old["result"] or {}, new["result"] or {}
        old_hash, new_hash = a.get("sha256"), b.get("sha256")
        coverage_a, coverage_b = a.get("literal_coverage"), b.get("literal_coverage")
        pairs.append(dict(source=old["source"], provider=old["provider"], before_state=old["state"], after_state=new["state"],
                          before_ms=a.get("ms"), after_ms=b.get("ms"), before_coverage=coverage_a, after_coverage=coverage_b,
                          content_changed=(old_hash != new_hash) if old_hash and new_hash else None,
                          success_delta=int(new["state"] == "done")-int(old["state"] == "done")))
    return dict(before=before, after=after, pairs=pairs, before_summary=previous["summary"], after_summary=current["summary"],
                observed_regressions=sum(p["success_delta"] < 0 for p in pairs),
                changed_content=sum(p["content_changed"] is True for p in pairs),
                limitation="Matched observations only. Sample sizes are too small for statistical incident classification or attribution.")


@router.post("/runs/{run}/rerun", status_code=202)
def rerun(run: str, request: Request, principal: str = Depends(live_access.access),
          idempotency_key: str | None = Header(default=None, max_length=100)):
    previous = report(run, principal, include_text=False)
    config = LiveConfig.model_validate(previous["config"]).model_dump()
    source = live_access.source_id(request) if live_access.public_mode() else "operator"
    return report(enqueue(config, idempotency_key, principal, source), principal, include_text=False)


@router.post("/runs/{run}/cancel")
def cancel(run: str, principal: str = Depends(live_access.access)):
    with live_db.transaction() as conn:
        if not conn.execute("SELECT id FROM live_runs WHERE id=? AND principal=?", (run, principal)).fetchone():
            raise KeyError(run)
        conn.execute("UPDATE live_runs SET state='cancelled',ended=? WHERE id=? AND principal=? AND ended IS NULL", (time.time(), run, principal))
        conn.execute("UPDATE live_jobs SET state='cancelled' WHERE run=? AND state IN ('queued','running')", (run,))
    return report(run, principal)


def csv_safe(value):
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n")):
        return "'" + text
    return text


@router.get("/runs/{run}/csv")
def export_csv(run: str, principal: str = Depends(live_access.access)):
    output = io.StringIO()
    writer = csv.writer(output)
    fields = ["body_bytes", "text_bytes", "retained_bytes", "truncated", "coverage_status", "expected_completeness", "keyword_coverage", "duplicate_content_ratio", "boilerplate_ratio"]
    metrics = ["median_ms", "p95_ms", "min_ms", "max_ms", "stdev_ms", "success_rate"]
    writer.writerow(["source", "provider", "state", "elapsed_ms", "literal_coverage", "error", "warmup", *fields, *metrics])
    data = report(run, principal)
    summaries = {row["provider"]: row for row in data["summary"]}
    for job in data["jobs"]:
        result = job["result"] or {}
        writer.writerow([csv_safe(value) for value in (job["source"], job["provider"], job["state"],
                        result.get("ms"), result.get("literal_coverage"), result.get("error"), job["warmup"],
                        *(result.get(key) for key in fields), *(summaries[job["provider"]].get(key) for key in metrics))])
    return Response(output.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="webbench-live.csv"'})


@router.get("/runs/{run}/pdf")
def export_pdf(run: str, principal: str = Depends(live_access.access)):
    from .live_reports import pdf_report
    return Response(pdf_report(report(run, principal, include_text=False)), media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="webbench-live.pdf"'})


@router.post("/runs/{run}/delete")
def delete_run(run: str, principal: str = Depends(live_access.access)):
    with live_db.transaction() as conn:
        row = conn.execute("SELECT ended FROM live_runs WHERE id=? AND principal=?", (run, principal)).fetchone()
        if not row:
            raise KeyError(run)
        if row["ended"] is None:
            raise HTTPException(409, "cancel the run before deleting it")
        if conn.execute("SELECT 1 FROM live_jobs WHERE run=? AND lease>?", (run, time.time())).fetchone():
            raise HTTPException(409, "wait for the in-flight request to finish before deleting")
        conn.execute("DELETE FROM live_jobs WHERE run=?", (run,))
        conn.execute("DELETE FROM live_runs WHERE id=? AND principal=?", (run, principal))
    return {"deleted": True}


def cleanup():
    with live_db.transaction() as conn:
        cutoff = time.time() - live_access.SESSION_AGE
        conn.execute("DELETE FROM live_shares WHERE expires<=?", (time.time(),))
        conn.execute("DELETE FROM live_schedules WHERE expires<=?", (time.time(),))
        conn.execute("DELETE FROM live_jobs WHERE run IN (SELECT id FROM live_runs WHERE principal<>'operator' AND ended<?)", (cutoff,))
        conn.execute("DELETE FROM live_runs WHERE principal<>'operator' AND ended<?", (cutoff,))
        conn.execute("DELETE FROM live_usage WHERE at<?", (time.time() - 86400,))


def worker_loop(stop):
    """Wait without querying the database when idle. Resume work on startup/submission."""
    cleanup_at = 0
    while not stop.is_set():
        try:
            from .live_extensions import dispatch_due
            if time.monotonic() - cleanup_at > 600 or cleanup_at == 0:
                cleanup()
                cleanup_at = time.monotonic()
            wake.clear()
            dispatch_due()
            if work():
                continue
            with live_db.transaction() as conn:
                pending = live_db.scalar(conn, "SELECT count(*) AS n FROM live_runs WHERE ended IS NULL")
            wake.wait(5 if pending else None)
        except Exception as exc:
            logger.warning("Live worker temporarily unavailable: %s", type(exc).__name__)
            stop.wait(5)
