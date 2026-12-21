# Deployment and operating notes

## Start

Use the README for a local run. Docker users can run these from the repository
root in PowerShell with Docker Desktop in Linux container mode.

```powershell
$env:WEBBENCH_REVISION = git rev-parse HEAD
$env:WEBBENCH_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
docker compose up --build -d
docker compose exec api python -m webbench enqueue
docker compose logs --tail 5 worker
Start-Process 'http://127.0.0.1:8000'
```

Refresh after the first enqueue. The generated token is held in the current
shell. For CLI-only usage omit WEBBENCH_TOKEN, disabling HTTP writes.
Use `docker compose down` to stop without deleting the history volume.
For local browser tests install playwright, then run
`python -m playwright install chromium`. Start the native API with a completed
full run and create .local, then run `python scripts/browser.py`.

## Interfaces

### Public preview deployment

The public preview requires a dedicated PostgreSQL 16+ database and a single
web process. It uses the existing live queue and starts a bounded evaluator in
FastAPI's lifespan. Queue claims, quota reservations and persistence are
serialized transactionally. The worker waits without polling when no work
exists and resumes pending jobs after startup. A paid worker or Redis service
is unnecessary for this limited interactive preview.

On the Render Free Python service, use `pip install -r requirements.txt` as the
build command and the following start command.

```sh
python -m uvicorn webbench.api:app --host 0.0.0.0 --port "$PORT" --no-proxy-headers --no-access-log
```

Set `WEBBENCH_PUBLIC=yes`, `WEBBENCH_CUSTOM_LIVE=yes`, `WEBBENCH_SESSION_SECRET`
to a randomly generated secret of at least 32 characters, and
`WEBBENCH_LIVE_DATABASE_URL` to the dedicated Neon PostgreSQL URI in Render's
secret settings. Never put these values in source or logs. The application
enforces full TLS certificate and hostname verification with the bundled Mozilla CA trust store. Render
provides the external hostname automatically; on another host set
`WEBBENCH_PUBLIC_HOST` explicitly. Configure `/health/live` as the platform
health endpoint so frequent background health probes do not wake the database.
`/health/ready` verifies the queue and should be called during deployment checks.
Do not set `WEBBENCH_LOCAL_PUBLIC_TEST` on a deployed service.

Public mode creates a seven-day anonymous browser workspace. API clients can
create a client credential by posting an empty JSON object to
`/api/v1/live/session` with header `X-WebBench-Client: api`. Save the returned
`api_token` securely and use `Authorization: Bearer <api_token>` on subsequent
requests. Public submissions must include `"authorized": true`. The public job
budget is four total URL-provider-repetition combinations and 16 KiB retained
text per request. Each trial uses two independent HTTP retrieval paths.

Example request body to `POST /api/v1/live/runs`:

```json
{"urls":["https://www.iana.org/help/example-domains"],"objective":"Retrieve the heading","providers":["direct","lxml"],"expected":{"heading":"Example Domains"},"authorized":true}
```

Use `Idempotency-Key` per submission and poll `/api/v1/live/runs/{id}/status`.
Get complete evidence at `/api/v1/live/runs/{id}` or download
`/api/v1/live/runs/{id}/report`, `/api/v1/live/runs/{id}/csv` and `/api/v1/live/runs/{id}/pdf`. Public mode
does not grant access to another browser's run. Use the Delete action or
`POST /api/v1/live/runs/{id}/delete` after completion to remove a run.
Use `POST /api/v1/live/runs/{id}/rerun` to enqueue the recorded configuration
under the same quota and idempotency policy. Compare two completed, matching
runs via `GET /api/v1/live/compare?before=ID&after=ID`. The response contains
matched success and latency observations, literal coverage and content hash
changes. Small samples are descriptive and cannot support statistical incident
classification. The existing synthetic drift harness supplies paired inference
for sufficiently large controlled cohorts.

Run public browser verification with `python -m scripts.public_browser --url
https://<verified-preview-host>` after deploying. The default invocation uses
an offline fixture and is safe for CI. The `--live` flag exercises a real URL
on a local preview. Browser tests verify that a visitor can run a benchmark,
reload history, reject local URLs, inspect evidence, download all three formats, and
that a second browser cannot read another workspace's run.

Free web service instances can sleep, and free plan quota exhaustion can suspend
the service. The database outlives a service restart, but unattended continuous
schedules need independent, authorized compute. The deployment is an interactive
preview, and the recorded research site remains available separately.

### Private custom live lab

Native Python only. The default Compose worker remains offline. Configure both
the API and worker shells with the same variables before starting them.

PowerShell example (copy the generated token to the second terminal securely):

```powershell
$env:WEBBENCH_CUSTOM_LIVE = 'yes'
$env:WEBBENCH_LIVE_HOSTS = 'peps.python.org'
$env:WEBBENCH_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
python -m uvicorn webbench.api:app
```

POSIX shell example:

```sh
export WEBBENCH_CUSTOM_LIVE=yes WEBBENCH_LIVE_HOSTS=peps.python.org
export WEBBENCH_TOKEN=$(python -c 'import secrets; print(secrets.token_urlsafe(32))')
python -m uvicorn webbench.api:app
```

Start `python -m webbench worker` in the other shell, then open `/benchmark.html`.
All `/api/v1/live/` routes require the token. `GET /api/v1/live/providers` reports
which local extraction paths are enabled. `POST /api/v1/live/runs` accepts e.g.
`{"urls":["https://peps.python.org/pep-0440/"],"objective":"Find a version identifier","providers":["direct","lxml"],"expected":{"suffix":".postN"}}`.
Use an Idempotency-Key header for safe retries. Poll `/api/v1/live/runs/{id}` for
progress and evidence or `/api/v1/live/runs/{id}/csv` for a comparison export.
Cancellation prevents queued work and discards a running request's result. A
request already sent may finish. Crashed worker leases are recorded as failures.
The global queue admits three runs at once and ten per hour. Keep the API bound
to loopback. The single shared token gives access to every private run and there
is no support for multiple tenants, public accounts or automated data retention.

### Synthetic evaluation

- GET /health/live checks process availability. GET /health/ready queries
  the queue. These are not worker heartbeat checks.
- POST /api/v1/runs with a Bearer token and JSON {} creates 2,160 jobs. Supply
  Idempotency-Key to deduplicate. Override seed, tools, suites, fault and
  budget as documented in /docs. Budget uses artificial units, never USD.
- GET /api/v1/runs/{id} gives counts. For partial runs inspect the jobs table
  for dead rows and error classes. After correcting the issue start a fresh run.
- GET /api/v1/results?run=ID&failures=true and GET
  /api/v1/evidence/ITEM?run=ID&tool=verify show supporting pages and metrics.
- POST /api/v1/recommendations accepts e.g.
  `{"run":"RUN_ID","suite":"research","signal":"cross-check","cap":6,"minimum":0.8}`.
  It filters calibration cohorts by a minimum of ten and the Wilson lower
  bound, then minimizes cost. This conservative serving rule differs from
  the exploratory empirical policy in the study. Null means abstention.
- Run `python -m webbench schedule BASELINE_ID --interval 86400` as a separate
  long-running process. Each cycle enqueues and drains, then compares if the
  run is complete. Do not run a second drainer for scheduled comparisons.
  Restart after failure. For a one-off comparison use
  `python -m webbench compare BASELINE_ID NEW_ID` and inspect /api/v1/drift.

## Architecture decisions

1. Python keeps parsers, scoring, sklearn and HTTP contracts in one process.
   FastAPI supplies schemas and OpenAPI. Static assets need no JS build chain.
2. SQLite WAL plus an atomic claim is appropriate for one machine and compact
   snapshots. Read helpers also use short immediate transactions. Contention
   is a trade-off. Never mount on a shared network filesystem. For multi-host
   work move claims to PostgreSQL with row locks, use object storage for large
   artifacts and add distributed quotas before running concurrent vendor jobs.
3. Each run starts queued, becomes running, then completed, partial_failure or
   failed. A queued/running run can transition directly to cancelled. Batches
   lease 24 jobs for 60 seconds. After a crash, restart the worker. Expired
   jobs are reclaimed on the next poll. A stale claimant cannot overwrite a
   reclaimed or cancelled row. Three failed executions lead to dead jobs.
4. Reproducibility takes priority over mutable live pages. The JSON archives
   include predictions and metrics. The dataset seed plus source revision
   reconstructs the inputs. Restore the matching revision for historical replay.

## Recovery

Stop scheduling. Pause writes and workers. From a native checkout use
`python -c "import sqlite3; sqlite3.connect('bench.db').backup(sqlite3.connect('snapshot.db'))"`.
For Docker run the same command via docker compose exec api with absolute
/data paths, then copy snapshot.db out with docker compose cp. Keep backups
private and off the host. Restore to a new file, verify PRAGMA integrity_check
returns ok and run counts match, then switch WEBBENCH_DB to that copy.
Never overwrite the only working database. The schema initializer supports v1
and rejects newer versions. Roll back application and matching snapshot
together after a failed migration. Export approved study reports and rotate
the local database after each study. No automatic retention deletion.

If a credential is exposed, disable live access, revoke and rotate at the
provider, inspect usage and logs, rotate the write token and restart. Review
evidence before sharing. This local service does not include tenant isolation,
production monitoring, TLS termination or access management.

## Public Vercel build

Run `python -m scripts.static_site` from the repository root with Python 3.12.
Upload only .local/webbench.zip to Vercel Drop. This static snapshot contains
the two public studies, both offline runs, task evidence and recorded drift.
It never queues work or needs secrets. Do not upload the working directory.
Verify the packaged site with `python scripts/static_check.py` after installing
Playwright and Chromium. Rebuild and redeploy to publish newer measurements.
## Live benchmark measurement contract

`POST /api/v1/live/runs` accepts the legacy `expected` mapping of labels to strings, or URL keys mapped to one string or arrays of up to ten strings. URL keys must match submitted URLs exactly. Legacy labels apply to every URL. Matching uses Unicode case folding and collapsed whitespace. Coverage pools matched and total expected strings over successful measured requests; missing expectations and failed retrievals have separate status values and reliability reports failures independently. Per-URL coverage is returned in each provider summary.

`text_budget` is an integer from 256 to 65,536 UTF-8 bytes. Both paths receive the same budget, while the HTTP body remains capped at 512 KiB. Evidence includes `body_bytes`, `text_bytes`, `retained_bytes` and `truncated`. A partial final UTF-8 character is discarded. The historical default API budget remains 16,384; the new browser default is 50,000 bytes.

Repetitions are 1, 3, 5, 10 and 20 (legacy 2 accepted), with `warmups` 0 or 1 per URL and provider. The public four-request limit and existing daily quotas include warmups. Private runs are limited to 40 total jobs. Jobs execute in randomized blocks through the existing single leased worker, with bounded requests and cancellation. P95 uses nearest rank, and sample standard deviation requires two successful measured requests. Warmups do not contribute to statistics. Historical comparisons match by provider, URL, warmup category and repetition order.

Deterministic quality metrics include literal completeness, objective keyword coverage, repeated five-word sequence ratio and a navigation/header/footer/aside text contamination proxy. These are heuristic measures. Missing values remain null. The private optional AI CLI consumes an exported report, with explicit confirmed free-tier Gemini credentials and no tools: `python -m webbench.live_ai report.json --reference reference.txt --free-tier-confirmed --out assessment.json`. AI judgments are subjective, use bounded text, and include separate call elapsed time and token usage. Run the CLI only with authorization to send the retrieved text to the model provider. The public service does not expose operator model keys.
