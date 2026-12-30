# WebBench data infrastructure

## Baseline audit

Audited the default `webbench` branch at `6a1294f`, including application,
deployment, tests and the published evidence layout. The historical `main`
branch is the original Node/SQLite scraper, already covered by the
[legacy audit](legacy-audit.md).

| Area | Existing responsibilities | Bulk workload boundary |
|---|---|---|
| `webbench.store`, `data`, `retrieval`, `analysis`, `__main__` | Deterministic research dataset, SQLite leases, replay, calibration and drift | Keep the SQLite contract and artifacts |
| `api`, `live_lab`, `live_db`, `live_access`, `live_extensions`, `live_reports` | Private and public runs, scopes, quotas, review, sharing, scheduling and exports | Public PostgreSQL transactions use a global advisory lock and one active live request. Keep those public limits |
| `live_fetch`, `vendors`, `credentialed_retrieval`, `public_study` | Bounded live retrieval, host and outbound request checks, extraction variants, curated provider studies | Bulk work uses an explicitly authorized origin and a separate operator trust boundary |
| `judge`, `model_lab`, `real_eval`, `live_ai`, `fixture_lab` | Deterministic text fixtures, model studies and quality assessments | Keep original evidence and study runners |
| `static`, `scripts`, `experiments`, workflows | Browser UI, static exports, archives, CI, research schedules and Compose | Extend CI and use a separate opt-in Compose file |

The original system persisted interactive work and measured retrieval quality.
Its live worker deliberately serialized requests and marked expired leases
failed. It had no bulk dataset, batch COPY, query A/B or worker scaling study.
A comparison against baseline indexes in the new schema isolates query index
effects without treating the public preview as a throughput benchmark.

## Implementation phases

1. Establish regression coverage against the existing checkout. Specify and test
   dataset stability, validation, batch replay, and queue fencing before coding.
2. Add streaming generation and PostgreSQL COPY ingestion. Benchmark the same
   100,000 rows and read queries before and after secondary indexes.
3. Add bounded crawling with per-host pacing, robots policy, persistent retries
   and atomic result checkpointing. Exercise worker death and transient failures
   on local fixtures.
4. Make the Linux workflow repeatable, run the benchmark suite, and publish
   raw measurements, conditions and limitations.

## Architecture

```mermaid
flowchart LR
    Generator["Seeded generator / NDJSON"] --> Validate["Validation and batch COPY"]
    Validate --> Docs[("PostgreSQL documents")]
    Docs --> Read["Source feed and recent failures"]
    Operator["Operator-authorized origin and paths"] --> Queue[("PostgreSQL crawl jobs")]
    Queue -->|"Claim with SKIP LOCKED and lease token"| Pool["Bounded Python worker pool"]
    Pool -->|"Robots and per-host pacing"| Site["Authorized HTTP origin / loopback fixture"]
    Site --> Pool
    Pool -->|"Atomic result, retry time or terminal state"| Queue
    Docs --> Evidence["Benchmark JSON and CSV"]
    Read --> Evidence
    Queue --> Evidence
    Public["Interactive live preview"] --> Preview[("Preview PostgreSQL")]
    Research["Offline evaluator and research dashboard"] --> Offline[("SQLite and recorded artifacts")]
```

Documents use immutable IDs. Within each batch, the earliest valid occurrence
of an ID wins. Across batches or competing producers, the first committed value
wins. An invalid line never reserves its ID. A batch either commits or rolls back
as a unit. If the producer stops between batches or loses the commit response,
replaying the input is safe. For indexed reads the source feed uses a composite
source-and-time index and the recent-failures feed uses a partial time index.

Crawl jobs are keyed by origin and normalized path. Each claim increments
attempts and creates a token. The result and terminal state are persisted in one
update, conditional on that token and an unexpired lease. A restarted process
can reclaim expired jobs after the due time. Retries persist their next eligible
time, with exponential backoff and the server's `Retry-After` up to one hour.
HTTP delivery is at least once. Each job has at most one committed result
checkpoint. A final exhausted lease becomes terminal on the next drain.

The database advisory lock permits one active drainer per hostname in a
database. Its worker pool shares a request-start limiter, reuses connections,
and applies the stricter of the operator limit and robots pacing. Robots rules
are loaded once per drain. An unavailable or ambiguous policy leaves work queued
for a later run. Redirects are terminal and response bytes and wall-clock HTTP
duration are bounded. Start another drain to refresh policy for a later batch.

## Reproduce the Linux benchmark

Run from the repository root with Docker Engine and Compose. The network is
internal and the benchmark HTTP fixture binds to loopback inside the runner.
Python and PostgreSQL images are pinned by digest and the bulk dependencies
are version-pinned. Results go under `.local/infra` by default.

```sh
mkdir -p .local/infra
docker compose -f compose.infra.yaml build setup
docker compose -f compose.infra.yaml run --rm bench health
docker compose -f compose.infra.yaml run --rm --user "$(id -u):$(id -g)" \
  bench benchmark --out /results
docker compose -f compose.infra.yaml down
```

On Docker Desktop under PowerShell, omit the POSIX `--user` argument. Use
`--records 2000 --query-samples 10 --crawl-jobs 12 --repetitions 1 --workers 1 4`
for the same integrity and failure checks with smaller samples.

Compose gates setup on PostgreSQL readiness. The setup job creates the
tables and indexes, and `bench health` verifies access to both tables. The
benchmark creates and drops a uniquely named schema. It also terminates
one connection belonging to that schema's crawler as a recovery test. Use
the supplied test database for the benchmark. The named PostgreSQL volume
survives `down`.

Use `docker compose -f compose.infra.yaml ps -a` to inspect service states
and `docker stats` to watch live container CPU and memory. The crawler emits
JSON events on stderr for worker startup, retry, lost leases and drain
completion. The harness writes raw query plans and per-trial process CPU and
peak RSS to JSON. It writes individual query latencies and job checkpoint
latencies to CSV.

## Run an operator-authorized workload

For an approved HTTPS origin, run the CLI directly from an environment with
Python 3.12, the dependencies in `requirements-infra.txt` and a dedicated
PostgreSQL database. Set `WEBBENCH_BULK_DATABASE_URL` to its connection URI
and use `sslmode=verify-full` with a trusted root when connecting remotely.
The operator supplies one relative path per line in `paths.txt` and confirms
the site's terms and request limit before enqueueing.

```sh
python -m webbench.infrastructure init
python -m webbench.infrastructure generate --records 100000 --seed 42 > documents.ndjson
python -m webbench.infrastructure ingest documents.ndjson --batch-size 2000
python -m webbench.infrastructure query source_latest --source source-007
python -m webbench.infrastructure enqueue https://authorized.example paths.txt --authorized
python -m webbench.infrastructure crawl https://authorized.example --authorized --workers 4 --rate 2
python -m webbench.infrastructure status https://authorized.example
```

The bulk CLI accepts trusted operator input and is independent of the public
preview's URL validation and tenant boundaries. Use one database for all
bulk drainers that share a hostname limit. The crawl rate applies per hostname
within that database. The tool fetches only submitted paths, with no link
discovery. Re-enqueueing a path leaves its existing checkpoint in place. After an
interruption, repeat the same drain command to continue the queue.
