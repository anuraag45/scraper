import json
import os
import secrets
import threading
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Header, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import live_access, live_db, live_extensions, live_lab, store
from .config import Config
from .data import SUITES, UNITS, VERSION, dataset, manifest
from .vendors import ENDPOINTS


@asynccontextmanager
async def lifespan(app):
    store.init()
    live_lab.init()
    stop = threading.Event()
    worker = None
    if live_access.public_mode() and live_lab.enabled():
        worker = threading.Thread(target=live_lab.worker_loop, args=(stop,), daemon=True, name="live-evaluator")
        worker.start()
    try:
        yield
    finally:
        stop.set()
        live_lab.wake.set()
        if worker:
            worker.join(timeout=20)


app = FastAPI(title="WebBench", version="1.0", lifespan=lifespan)
hosts = ["127.0.0.1", "localhost"]
if not live_access.public_mode() or os.getenv("WEBBENCH_LOCAL_PUBLIC_TEST") == "yes":
    hosts.append("testserver")
if os.getenv("WEBBENCH_PUBLIC_HOST") or os.getenv("RENDER_EXTERNAL_HOSTNAME"):
    hosts.append(os.getenv("WEBBENCH_PUBLIC_HOST") or os.environ["RENDER_EXTERNAL_HOSTNAME"])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
prefix = "/api/v1"
writes = deque()
live_calls = deque()
live_writes = deque()
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=1000000)]


@app.middleware("http")
async def guard(request: Request, call_next):
    live_route = request.url.path.startswith(prefix+"/live/")
    if live_route:
        now = time.monotonic()
        for events, cap in ((live_calls, 300), (live_writes, 60)):
            if events is live_writes and request.method != "POST":
                continue
            while events and events[0] < now - 60:
                events.popleft()
            if len(events) >= cap:
                return JSONResponse({"detail": "public request rate limit"}, 429, headers={"Retry-After": "60"})
            events.append(now)
    if request.method == "POST":
        length = request.headers.get("content-length", "")
        if not length.isdecimal() or len(length) > 5 or int(length) > (8192 if live_route else 4096) or "transfer-encoding" in request.headers:
            return JSONResponse({"detail": "bounded content length required"}, 413)
        if not live_route:
            key = os.getenv("WEBBENCH_TOKEN", "")
            auth = request.headers.get("authorization", "")
            if live_access.public_mode() or len(key) < 24 or not secrets.compare_digest(auth.encode(), ("Bearer "+key).encode()):
                return JSONResponse({"detail": "write access disabled or denied"}, 401)
            now = time.monotonic()
            while writes and writes[0] < now-60:
                writes.popleft()
            if len(writes) >= 20:
                return JSONResponse({"detail": "write limit"}, 429)
            writes.append(now)
    response = await call_next(request)
    response.headers.update({"X-Request-ID": uuid.uuid4().hex, "X-Content-Type-Options": "nosniff",
                             "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    if not request.url.path.startswith(("/docs", "/redoc")):
        response.headers["Content-Security-Policy"] = "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    return response


@app.exception_handler(KeyError)
async def missing(request, exc):
    return JSONResponse({"detail": "not found"}, 404)


@app.exception_handler(ValueError)
async def invalid(request, exc):
    return JSONResponse({"detail": str(exc)}, 409)


@app.get("/health/live")
def live():
    return {"ok": True}


@app.get("/health/ready")
def ready():
    if live_access.public_mode():
        with live_db.transaction() as connection:
            return {"queued": live_db.scalar(connection, "SELECT count(*) AS n FROM live_jobs WHERE state='queued'")}
    with store.db() as c:
        return {"queued": c.execute("SELECT count(*) FROM jobs WHERE state='queued'").fetchone()[0]}


@app.get(prefix+"/providers")
def providers():
    return {**{k: dict(mode="synthetic", units=v, suites=list(SUITES)) for k, v in UNITS.items()},
            **{k: dict(mode="probe only", operation=v[0], public_available=False,
                       availability="operator-only local model" if k == "local" else "requires credentials and operator opt-in") for k, v in ENDPOINTS.items()},
            **{k: dict(mode="live", operation="document text", public_available=live_lab.enabled(),
                       label=v) for k, v in live_lab.PROVIDERS.items()}}


@app.get(prefix+"/providers/{name}")
def provider(name: str):
    return providers()[name]


@app.get(prefix+"/benchmarks")
def benchmarks():
    return SUITES


@app.get(prefix+"/benchmarks/{name}")
def benchmark(name: str):
    return SUITES[name]


@app.get(prefix+"/datasets")
def datasets():
    return manifest()


@app.get(prefix+"/datasets/text-fixtures-v1")
def independent_fixtures():
    path = Path(__file__).resolve().parents[1]/"experiments"/"text-fixtures-v1.json"
    return json.loads(path.read_text(encoding="utf-8"))


@app.get(prefix+"/datasets/gemini-reference-v1")
def gemini_reference():
    directory = Path(__file__).resolve().parents[1]/"experiments"
    return {key: json.loads((directory/name).read_text(encoding="utf-8")) for key, name in {
        "initial_comparison": "real-source-gemini-v1.json",
        "followup_comparison": "real-source-gemini-3.1-v1.json",
        "judge_calibration": "real-source-gemini-judge-v1.json"}.items()}


@app.post(prefix+"/runs", status_code=202)
def enqueue(config: Config, idempotency_key: Annotated[str | None, Header(max_length=100)] = None):
    return store.status(store.enqueue(config.model_dump(), idempotency_key))


@app.get(prefix+"/runs")
def runs(limit: Limit = 20, offset: Offset = 0):
    with store.db() as c:
        return [dict(r) for r in c.execute(
            "SELECT id,state,started,ended FROM runs ORDER BY started DESC LIMIT ? OFFSET ?", (limit, offset))]


@app.get(prefix+"/runs/{run}")
def status(run: str):
    return store.status(run)


@app.post(prefix+"/runs/{run}/cancel")
def cancel(run: str):
    return store.cancel(run)


@app.get(prefix+"/results")
def results(run: str, suite: str = "", tool: str = "", failures: bool = False,
            limit: Limit = 50, offset: Offset = 0):
    store.status(run)
    items = [r for r in store.rows(run) if (not suite or r["suite"] == suite)
             and (not tool or r["tool"] == tool) and (not failures or not r["metrics"]["success"])]
    return {"total": len(items), "items": items[offset:offset+limit]}


@app.get(prefix+"/evidence/{item}")
def evidence(run: str, item: str, tool: str):
    info = store.status(run)
    with store.db() as c:
        row = c.execute("SELECT result FROM jobs WHERE run=? AND item=? AND tool=? AND state='done'",
                        (run, item, tool)).fetchone()
    if not row:
        raise KeyError(item)
    return dict(case=dataset(info["config"]["seed"])[item], result=json.loads(row[0]), run=info)


@app.get(prefix+"/leaderboards")
def leaderboard(run: str):
    if store.status(run)["state"] != "completed":
        raise ValueError("incomplete run")
    return store.summarize(store.rows(run))


@app.get(prefix+"/comparisons")
def compare(before: str, after: str):
    for run in (before, after):
        if store.status(run)["state"] != "completed":
            raise ValueError("incomplete run")
    return store.drift(store.rows(before), store.rows(after))


@app.get(prefix+"/drift")
def alerts(limit: Limit = 20):
    with store.db() as c:
        return [dict(current=a, baseline=b, alerts=json.loads(body)) for a, b, body in c.execute(
            "SELECT current,baseline,body FROM alerts ORDER BY rowid DESC LIMIT ?", (limit,))]


@lru_cache(maxsize=4)
def policies(run):
    return store.research(store.rows(run))


@app.get(prefix+"/experiments")
def experiment(run: str):
    if store.status(run)["state"] != "completed":
        raise ValueError("incomplete run")
    return {k: v for k, v in policies(run).items() if k != "trace"}


@app.get(prefix+"/runs/{run}/report")
def download(run: str):
    report = store.report(run)
    if report["run"]["state"] == "completed":
        report["research"] = policies(run)
    return JSONResponse(report, headers={"Content-Disposition": 'attachment; filename="report.json"'})


class Need(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run: str
    suite: str
    signal: str
    cap: int = Field(default=6, ge=1, le=6)
    minimum: float = Field(default=.8, ge=0, le=1)


@app.post(prefix+"/recommendations")
def recommend(query: Need):
    info = store.status(query.run)
    if info["state"] != "completed" or info["config"]["fault"]:
        raise ValueError("completed control run required")
    subset = [r for r in store.rows(query.run) if r["id"].startswith("calibration-")
              and r["suite"] == query.suite and r["signal"] == query.signal]
    candidates = store.summarize(subset)
    eligible = [r for r in candidates if r["n"] >= 10 and r["units"] <= query.cap
                and r["ci"][0] >= query.minimum]
    winner = min(eligible, key=lambda r: r["units"])["tool"] if eligible else None
    return dict(tool=winner, evidence=candidates, version=VERSION, dataset=info["metadata"]["dataset"],
                as_of=info["ended"], limitation="Synthetic calibration only. Null means insufficient support.")


@app.get(prefix+"/public-studies/{trial}")
def public_trial(trial: str):
    name = {"first": "pep-first.json", "second": "pep-second.json"}[trial]
    return json.loads((Path(__file__).resolve().parents[1]/"experiments"/name).read_text(encoding="utf-8"))


app.include_router(live_lab.router)
app.include_router(live_extensions.router)


@app.get("/", include_in_schema=False)
def homepage():
    if live_access.public_mode():
        return RedirectResponse("/benchmark.html", status_code=302)
    return FileResponse(Path(__file__).parent / "static" / "index.html")


app.mount("/", StaticFiles(directory=Path(__file__).parent/"static", html=True), name="dashboard")
