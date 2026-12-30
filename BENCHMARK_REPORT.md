# WebBench infrastructure benchmark

The [benchmark harness](webbench/infrastructure/benchmark.py) exercises a
generated PostgreSQL document corpus and a local HTTP fixture. Published
retrieval and routing studies remain in [research results](docs/research/results.md).

## Evidence and reproduction

- [Raw JSON with query plans, trial metrics and fault evidence](benchmarks/infra/benchmark.json)
- [Individual PostgreSQL query timings](benchmarks/infra/query-samples.csv)
- [Individual crawl checkpoint timings](benchmarks/infra/crawl-jobs.csv)
- [Reproduction commands and architecture](docs/data-infrastructure.md)

## Conditions

The run started at 11:29 UTC on December 30, 2026. It used Python 3.12.16
and PostgreSQL 17.12 on Docker Desktop 29.10.2 with the WSL2 Linux kernel
6.6.114.1. The shared development machine had an Intel Core i5-12450H
with 8 physical cores and 12 logical CPUs. Docker exposed all 12 logical
CPUs and about 7.6 GiB of guest memory. PostgreSQL had `fsync` and
`synchronous_commit` enabled, with roughly 160 MiB of shared buffers.
The complete settings, cgroup data and package versions are in the raw JSON.

## Ingestion and integrity

Seed 42 generates 100,000 unique IDs across 250 sources, including 1,044
synthetic HTTP failure records. Each pass adds 1,000 repeated IDs and one
malformed record to the stream. The timing covers generation, validation,
COPY, deduplication and batch commits. Both passes use batches of 2,000.

| Index setup | First-pass time | Unique inserts/s | Replay time | Replay inserts |
|---|---:|---:|---:|---:|
| Primary key only | 4.64 s | 21,565 | 4.17 s | 0 |
| Primary key and secondary indexes | 5.16 s | 19,368 | 3.76 s | 0 |

Each first pass rejected the malformed row, deduplicated 1,000 input rows
and committed 100,000 distinct IDs. Comparison against the generated rows
found zero missing or duplicate committed records. The SHA-256 of all stored
fields in ID order matched the input corpus in both cases.

## PostgreSQL query plans

Both queries return the 50 newest rows for their predicate, with the
record ID breaking timestamp ties. Each phase ran 10 warmup queries and
150 timed calls per read on the same 100,000-row corpus. Client latency
includes execution, round trip and decoding. Percentiles use nearest rank.
The before and after result checksums matched for both queries.

| Query | Index setup | P50 | P95 | P99 | EXPLAIN execution | Shared hit / read blocks |
|---|---|---:|---:|---:|---:|---:|
| Source feed, `source-007` | Primary key only | 10.364 ms | 13.426 ms | 15.573 ms | 9.079 ms | 4,000 / 0 |
| Source feed, `source-007` | Indexed | 0.382 ms | 0.694 ms | 0.841 ms | 0.066 ms | 54 / 0 |
| Recent HTTP failures | Primary key only | 9.745 ms | 16.075 ms | 17.007 ms | 8.078 ms | 4,000 / 0 |
| Recent HTTP failures | Indexed | 0.438 ms | 0.723 ms | 0.890 ms | 0.084 ms | 52 / 0 |

Before indexing, `EXPLAIN (ANALYZE, BUFFERS)` showed a sequential scan
and a top-N sort for both reads. The source predicate discarded 99,590 rows
and the failure predicate discarded 98,956. The composite source/time index
and partial failure index let PostgreSQL emit rows in order and stop at the
limit. P95 fell by 94.8% for the source feed and 95.5% for the failure feed.
Document indexes grew from 3.03 to 8.73 MiB. The build and commit took 0.165 s
for all three secondary indexes, including the new queue index.

## Crawler scaling

The loopback fixture served deterministic text with a 25 ms handler delay.
The crawler used a 500 request/s host ceiling. Each worker configuration
drained 400 jobs per trial in a fresh crawler process, with three trials
and rotating configuration order. Throughput covers setup, robots fetch,
claims, HTTP and final checkpoints. The queue was populated before timing
the drainer. All 4,800 jobs committed the expected body with zero missing
records, duplicates or unplanned retries.

| Workers | Median jobs/s | Trial range | Lease-to-checkpoint P50 / P95 / P99 | Enqueue-to-checkpoint P95 | Median CPU¹ | Peak RSS² |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 26.38 | 25.70–28.95 | 31.14 / 32.92 / 34.14 ms | 15.12 s | 13.7% | 51.0 MiB |
| 4 | 108.22 | 99.66–110.15 | 30.81 / 36.07 / 42.66 ms | 4.40 s | 51.2% | 50.9 MiB |
| 8 | 118.03 | 114.54–128.55 | 45.87 / 64.40 / 72.23 ms | 4.15 s | 119.5% | 51.2 MiB |
| 16 | 112.68 | 92.97–114.69 | 94.27 / 166.47 / 219.49 ms | 4.09 s | 127.1% | 52.0 MiB |

Latency columns report the median of the three per-trial percentiles.
Checkpoint latency ends at the database's checkpoint update timestamp.
¹ CPU is crawler process CPU time as a percentage of one logical core.
² RSS is the highest crawler-process peak across the three trials. PostgreSQL
and the fixture server run outside the measured process.

Eight workers had the highest observed median throughput, 4.47× the
one-worker result. Four workers were within about 8% of that throughput
and had a 36.07 ms lease-to-checkpoint P95, compared with 64.40 ms at eight.
Sixteen showed higher tail latency and lower median throughput in this run.
The experiment did not isolate the cause of that change.

## Fault recovery

The worker-kill and database cases injected faults after the fixture observed
a request from a committed lease. A new crawler process reclaimed the expired
lease after SIGKILL. The PostgreSQL case used `pg_terminate_backend` on the
crawler's session, after which the same crawler process reconnected and
reclaimed the lease. In both cases, the stale attempt left no result.

| Intervention | Committed jobs | Retried jobs | Missing | Duplicate commits | Measured recovery |
|---|---:|---:|---:|---:|---:|
| Dropped socket, read timeout and HTTP 503 | 3 | 3 | 0 | 0 | 2.38 s |
| Worker SIGKILL and restart | 1 | 1 | 0 | 0 | 2.15 s |
| PostgreSQL worker session termination | 1 | 1 | 0 | 0 | 2.03 s |

Recovery time runs to a successful drain from the network trial's launch,
the worker restart, or the confirmed database intervention, respectively.
Each faulted job was requested twice and had one committed body matching
the fixture. A separate policy trial confirmed that the blocked path received
zero requests, an explicit robots exception was fetched, and a redirect
was recorded without following it.

## Regression verification

The existing checkout passed all 63 tests against a disposable PostgreSQL
database before the implementation. The upgraded checkout passed 70 tests,
including seven new contracts for validation, replay, lease fencing, retry
limits and robots pacing. The original Compose worker completed its
2,160-job offline run. The bulk Compose smoke test and operator CLI workflow
also passed. The recorded research files remained byte-for-byte identical.

## Limitations

- These are synthetic measurements from one shared machine. The HTTP fixture
  has one host, predictable latency and small bodies. Internet workloads
  add DNS, TLS, larger responses, source variation and real access limits.
- Both PostgreSQL query phases were warm and the primary-key phase ran first.
  The corpus fits the available cache, and the source query uses one source ID.
  The buffer results show shared-cache hits. Cold reads and wider predicates
  may favor different plans.
- The two ingestion figures come from successive passes on one host.
  They capture observed write cost, including generation and validation.
  They do not isolate index maintenance from cache and run-order effects.
- Fault tests cover a single worker process and one PostgreSQL session
  interruption. They do not measure cluster failover, disk loss or prolonged
  service outages. The persistent queue guarantees a fenced result checkpoint
  per job and can repeat an HTTP request after interruption.
- CI runs the integrity, robots and fault checks on a smaller corpus.
  No performance threshold is inferred from timings on shared CI runners.
