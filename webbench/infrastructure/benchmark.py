"""Isolated synthetic benchmark and deterministic fault injection for Linux."""
import argparse
import csv
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from psycopg import sql

from . import fixture, storage


def configure(parser):
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--records", type=int, default=100_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--batch-size", type=int, default=2000)
    parser.add_argument("--query-samples", type=int, default=150)
    parser.add_argument("--crawl-jobs", type=int, default=400)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 4, 8, 16])
    parser.add_argument("--fixture-delay-ms", type=float, default=25)
    parser.add_argument("--rate", type=float, default=500)


def percentiles(samples):
    if not samples:
        return {}
    ordered = sorted(samples)
    return {f"p{p}_ms": round(ordered[math.ceil(len(ordered) * p / 100) - 1], 6)
            for p in (50, 95, 99)}


def condition_snapshot(db):
    settings = dict(db.execute("""
        SELECT name, setting || COALESCE(unit,'') FROM pg_settings
        WHERE name = ANY(%s) ORDER BY name
    """, (["shared_buffers", "effective_cache_size", "work_mem", "max_connections",
           "synchronous_commit", "fsync", "track_io_timing", "max_parallel_workers_per_gather",
           "server_version", "random_page_cost", "seq_page_cost"],)).fetchall())
    cpuinfo = Path("/proc/cpuinfo").read_text(encoding="utf-8")
    model = next((line.partition(":")[2].strip() for line in cpuinfo.splitlines()
                  if line.startswith("model name")), platform.processor())
    paths = ["/sys/fs/cgroup/cpu.max", "/sys/fs/cgroup/cpuset.cpus.effective", "/sys/fs/cgroup/memory.max",
             "/proc/meminfo"]
    host = {path: Path(path).read_text().splitlines()[0] for path in paths if Path(path).is_file()}
    return {
        "started_utc": datetime.now(UTC).isoformat(),
        "os": platform.platform(), "arch": platform.machine(), "cpu_model": model,
        "visible_logical_cpus": len(os.sched_getaffinity(0)),
        "cpu_and_memory_limits": host, "python": platform.python_version(),
        "postgresql": db.execute("SELECT version()").fetchone()[0], "postgresql_settings": settings,
        "dependencies": {name: importlib.metadata.version(name) for name in ("httpx", "psycopg", "protego")},
        "runner": os.getenv("WEBBENCH_BENCH_RUNNER", "unspecified Linux environment"),
    }


def digest(rows):
    checksum = hashlib.sha256()
    for row in rows:
        normalized = json.dumps(row, ensure_ascii=False, separators=(",", ":"),
                                default=lambda stamp: stamp.astimezone(UTC).isoformat())
        checksum.update(normalized.encode("utf-8") + b"\n")
    return checksum.hexdigest()


def ingestion(db, args):
    def records():
        yield from storage.generate(args.records, args.seed)
        yield from storage.generate(min(args.records, 1000), args.seed)
        yield {"record_id": "malformed"}

    start = time.perf_counter()
    stats = storage.ingest(db, records(), args.batch_size)
    elapsed = time.perf_counter() - start
    replay_start = time.perf_counter()
    replay = storage.ingest(db, records(), args.batch_size)
    replay_time = time.perf_counter() - replay_start

    expected_hash = digest(storage.validate(row) for row in storage.generate(args.records, args.seed))
    with db.cursor(name="verification") as cursor:
        cursor.execute("SELECT record_id,source,observed_at,status,body FROM documents ORDER BY record_id COLLATE \"C\"")
        actual_hash = digest(cursor)
    count, distinct, errors = db.execute("""
        SELECT count(*),count(DISTINCT record_id),count(*) FILTER (WHERE status>=500) FROM documents
    """).fetchone()
    if stats != {"seen": args.records + min(args.records, 1000) + 1, "invalid": 1,
                 "duplicates": min(args.records, 1000), "inserted": args.records}:
        raise RuntimeError(f"unexpected ingestion counters: {stats}")
    if actual_hash != expected_hash or count != distinct or replay["inserted"]:
        raise RuntimeError("ingested dataset failed verification")
    return {
        "first_pass": stats, "seconds": elapsed, "unique_rows_per_second": stats["inserted"] / elapsed,
        "input_rows_per_second": stats["seen"] / elapsed,
        "replay": replay, "replay_seconds": replay_time, "rows": count, "distinct_ids": distinct,
        "http_error_rows": errors, "missing_rows": args.records - count,
        "duplicate_committed_rows": count - distinct,
        "expected_sha256": expected_hash, "stored_sha256": actual_hash,
    }


def queries(db, args, phase):
    results = {}
    for name, query in storage.READS.items():
        parameters = ("source-007",) if name == "source_latest" else ()
        for _ in range(10):
            db.execute(query, parameters, prepare=False).fetchall()
        plan = db.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query, parameters).fetchone()[0][0]
        samples = []
        for _ in range(args.query_samples):
            start = time.perf_counter_ns()
            rows = db.execute(query, parameters, prepare=False).fetchall()
            samples.append((time.perf_counter_ns() - start) / 1_000_000)
        results[name] = {"samples_ms": samples, **percentiles(samples), "plan": plan,
                         "rows": len(rows), "result_sha256": digest(rows)}
    relation_bytes = db.execute("SELECT pg_indexes_size('documents')").fetchone()[0]
    return {"phase": phase, "index_bytes": relation_bytes, "queries": results}


def read_jobs(db, origin, paths):
    return db.execute("""
        SELECT path,state,attempts,status,body,error,
            extract(epoch FROM finished_at-created_at)*1000 AS queue_ms,
            extract(epoch FROM finished_at-started_at)*1000 AS last_attempt_ms
        FROM crawl_jobs WHERE origin=%s AND path = ANY(%s) ORDER BY path
    """, (origin, paths)).fetchall()


def crawl_integrity(raw, paths):
    actual = {row[0] for row in raw if row[1] == "done"}
    desired = set(paths)
    committed = [row for row in raw if row[1] == "done"]
    result = {
        "expected": len(desired), "committed": len(committed),
        "missing": len(desired - actual), "unexpected": len(actual - desired),
        "duplicates": len(committed) - len(actual),
        "body_mismatches": sum(row[4] != fixture.payload(row[0]) or row[3] != 200 for row in committed),
        "retried": sum(row[2] > 1 for row in committed),
    }
    if any(result[key] for key in ("missing", "unexpected", "duplicates", "body_mismatches")):
        raise RuntimeError(f"crawl integrity verification failed: {result}")
    return result


def wait_for_hit(proc, hits, path):
    deadline = time.monotonic() + 8
    while not hits[path]:
        if proc.poll() is not None or time.monotonic() >= deadline:
            raise RuntimeError(f"worker never requested {path}")
        time.sleep(.005)


def child(origin, workers, rate, timeout, lease, logs):
    return subprocess.Popen(
        [sys.executable, "-m", "webbench.infrastructure.benchmark", origin,
         str(workers), str(rate), str(timeout), str(lease)],
        stdout=subprocess.PIPE, stderr=logs, text=True,
    )


def finish_child(proc, logs, deadline):
    try:
        output, _ = proc.communicate(timeout=deadline)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise
    logs.seek(0)
    events = [json.loads(line) for line in logs if line.startswith("{")]
    if proc.returncode:
        logs.seek(0)
        raise RuntimeError(f"crawler process exited {proc.returncode}\n{logs.read()}")
    return json.loads(output), events


def measure_crawl(db, args, origin, hits):
    runs, observations = [], []
    for repetition in range(args.repetitions):
        order = args.workers[repetition % len(args.workers):] + args.workers[:repetition % len(args.workers)]
        for workers in order:
            paths = [f"/load/{repetition}/{workers}/{i:05}" for i in range(args.crawl_jobs)]
            storage.enqueue(db, origin, paths)
            db.commit()
            with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as logs:
                proc = child(origin, workers, args.rate, 3, 20, logs)
                stats, events = finish_child(proc, logs, max(60, args.crawl_jobs * (1 / args.rate + .1)))
            raw = read_jobs(db, origin, paths)
            end_to_end = [float(row[6]) for row in raw]
            attempts = [float(row[7]) for row in raw]
            integrity = crawl_integrity(raw, paths)
            if integrity["retried"]:
                raise RuntimeError("load trial had unplanned retries")
            runs.append({
                "workers": workers, "repetition": repetition + 1, **stats,
                "records_per_second": integrity["committed"] / stats["seconds"],
                "lease_to_checkpoint": percentiles(attempts), "enqueue_to_checkpoint": percentiles(end_to_end),
                "integrity": integrity, "http_requests": sum(hits[path] for path in paths), "events": events,
            })
            observations.extend((repetition + 1, workers, row[0], row[2], float(row[6]), float(row[7])) for row in raw)
    return runs, observations


def faults(db, origin, hits):
    results = {}
    for kind in ("network", "kill", "database"):
        paths = ([f"/fault/{mode}/0" for mode in ("drop", "timeout", "503")]
                 if kind == "network" else [f"/fault/{kind}/0"])
        storage.enqueue(db, origin, paths)
        db.commit()
        start = time.perf_counter()
        intervention = {}
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as logs:
            proc = child(origin, 1, 100, .2 if kind == "network" else 1, 2, logs)
            try:
                if kind != "network":
                    wait_for_hit(proc, hits, paths[0])
                if kind == "kill":
                    proc.kill()
                    proc.communicate(timeout=5)
                    intervention["exit_code"] = proc.returncode
                    intervention["checkpoint_before_restart"] = read_jobs(db, origin, paths)[0][1]
                    if proc.returncode != -9 or intervention["checkpoint_before_restart"] != "leased":
                        raise RuntimeError(f"worker kill was not in flight: {intervention}")
                    interrupted = time.perf_counter()
                    proc = child(origin, 1, 100, 1, 2, logs)
                elif kind == "database":
                    pids = db.execute("""
                        SELECT pid FROM pg_stat_activity
                        WHERE application_name=%s AND pid <> pg_backend_pid()
                    """, (storage.worker_application_name(),)).fetchall()
                    if len(pids) != 1:
                        raise RuntimeError(f"expected one in-flight PostgreSQL worker session: {pids}")
                    pid = pids[0][0]
                    if not db.execute("SELECT pg_terminate_backend(%s, 1000)", (pid,)).fetchone()[0]:
                        raise RuntimeError("could not terminate PostgreSQL worker session")
                    intervention["terminated_postgresql_backend_pid"] = pid
                    intervention["checkpoint_after_interruption"] = read_jobs(db, origin, paths)[0][1]
                    interrupted = time.perf_counter()
                else:
                    interrupted = start
                stats, events = finish_child(proc, logs, 30)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()
        raw = read_jobs(db, origin, paths)
        integrity = crawl_integrity(raw, paths)
        if any(row[2] != 2 or hits[row[0]] != 2 for row in raw):
            raise RuntimeError(f"faults did not execute exactly one replay: {kind}")
        if kind == "database" and not any(event["event"] == "database_retry" for event in events):
            raise RuntimeError("PostgreSQL interruption was not observed by worker")
        if kind == "network":
            errors = {event.get("error") for event in events}
            if not {"transport_failure", "timeout", "http_retryable"} <= errors:
                raise RuntimeError(f"missing network errors: {errors}")
        results[kind] = {
            "seconds": time.perf_counter() - start, "recovery_seconds": time.perf_counter() - interrupted,
            "intervention": intervention, "integrity": integrity, "process": stats, "events": events,
            "checkpoints": [{"path": row[0], "state": row[1], "attempts": row[2], "http_hits": hits[row[0]],
                             "queue_to_checkpoint_ms": float(row[6])} for row in raw],
        }
    return results


def verify_policy(db, origin, hits):
    paths = ["/blocked/secret", "/blocked/allowed", "/redirect"]
    storage.enqueue(db, origin, paths)
    db.commit()
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as logs:
        finish_child(child(origin, 2, 50, 2, 4, logs), logs, 20)
    states = {row[0]: row[1] for row in read_jobs(db, origin, paths)}
    counts = {path: hits[path] for path in paths}
    if states != dict(zip(paths, ("denied", "done", "failed"))) or list(counts.values()) != [0, 1, 1]:
        raise RuntimeError(f"robots or redirect contract failed: {states} {counts}")
    return {"states": states, "http_hits": counts}


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)


def run(args):
    if (not 1 <= args.records <= 1_000_000 or args.query_samples < 1 or not 1 <= args.crawl_jobs <= 100_000
            or args.repetitions < 1 or any(not 1 <= n <= 32 for n in args.workers)
            or len(set(args.workers)) != len(args.workers) or not 0 <= args.fixture_delay_ms <= 1000
            or not .01 <= args.rate <= 10_000):
        raise ValueError("invalid benchmark parameters")
    if not sys.platform.startswith("linux"):
        raise RuntimeError("run the benchmark on Linux for comparable CPU and RSS metrics")
    args.out.mkdir(parents=True, exist_ok=True)
    schema = f"bench_{uuid4().hex}"
    previous_schema = os.environ.get("WEBBENCH_BULK_SCHEMA")
    os.environ["WEBBENCH_BULK_SCHEMA"] = schema
    try:
        with storage.connect() as db:
            conditions = condition_snapshot(db)
            storage.init(db, indexes=False)
            db.commit()
            ingest = ingestion(db, args)
            db.execute("ANALYZE documents")
            before = queries(db, args, "primary_key_only")
            start = time.perf_counter()
            storage.add_indexes(db)
            db.commit()
            index_seconds = time.perf_counter() - start
            db.execute("ANALYZE documents")
            after = queries(db, args, "secondary_indexes")
            for name in storage.READS:
                if before["queries"][name]["result_sha256"] != after["queries"][name]["result_sha256"]:
                    raise RuntimeError(f"result mismatch for {name}")
            db.execute("TRUNCATE documents")
            db.commit()
            indexed_ingest = ingestion(db, args)
            db.commit()
            with fixture.serve(args.fixture_delay_ms / 1000) as (origin, hits):
                load, observations = measure_crawl(db, args, origin, hits)
                policy = verify_policy(db, origin, hits)
                fault_results = faults(db, origin, hits)
    finally:
        try:
            with storage.connect() as db:
                db.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        finally:
            if previous_schema is None:
                os.environ.pop("WEBBENCH_BULK_SCHEMA", None)
            else:
                os.environ["WEBBENCH_BULK_SCHEMA"] = previous_schema
    results = {
        "conditions": conditions, "configuration": vars(args) | {"out": str(args.out)},
        "ingestion": ingest, "indexed_ingestion": indexed_ingest, "index_build_seconds": index_seconds,
        "query_phases": [before, after], "crawl_runs": load, "policy": policy, "faults": fault_results,
        "crawl_median_rps_by_workers": {
            str(n): statistics.median(row["records_per_second"] for row in load if row["workers"] == n)
            for n in args.workers
        },
    }
    (args.out / "benchmark.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    write_csv(args.out / "query-samples.csv", ["phase", "query", "sample", "latency_ms"],
              ((phase["phase"], name, i, value) for phase in (before, after)
               for name, row in phase["queries"].items() for i, value in enumerate(row["samples_ms"], 1)))
    write_csv(args.out / "crawl-jobs.csv",
              ["repetition", "workers", "path", "attempts", "enqueue_to_checkpoint_ms", "lease_to_checkpoint_ms"],
              observations)
    print(json.dumps({"records": ingest["rows"], "crawl_median_rps": results["crawl_median_rps_by_workers"],
                      "report": str(args.out / "benchmark.json")}))


def run_child():
    import asyncio
    import logging
    import resource

    from . import crawler

    parser = argparse.ArgumentParser()
    parser.add_argument("origin")
    parser.add_argument("workers", type=int)
    parser.add_argument("rate", type=float)
    parser.add_argument("timeout", type=float)
    parser.add_argument("lease", type=float)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    wall, cpu = time.perf_counter(), time.process_time()
    asyncio.run(crawler.drain(crawler.Origin(args.origin, local=True), workers=args.workers,
                              rate=args.rate, timeout=args.timeout, lease=args.lease))
    seconds = time.perf_counter() - wall
    cpu_seconds = time.process_time() - cpu
    print(json.dumps({"seconds": seconds, "cpu_seconds": cpu_seconds,
                      "cpu_percent_one_core": 100 * cpu_seconds / seconds,
                      "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}))


if __name__ == "__main__":
    run_child()
