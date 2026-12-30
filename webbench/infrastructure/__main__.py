"""CLI for ingestion, data queries, authorized crawling and local benchmarks."""
import argparse
import asyncio
import json
import logging
from itertools import islice
from pathlib import Path

from . import crawler, storage


def json_lines(stream):
    for line in stream:
        try:
            yield json.loads(line)
        except ValueError:
            yield None


def main():
    parser = argparse.ArgumentParser(prog="python -m webbench.infrastructure")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "health"):
        commands.add_parser(name)
    generate = commands.add_parser("generate")
    generate.add_argument("--records", type=int, default=100_000)
    generate.add_argument("--seed", type=int, default=42)
    ingest = commands.add_parser("ingest")
    ingest.add_argument("input", type=Path)
    ingest.add_argument("--batch-size", type=int, default=2000)
    query = commands.add_parser("query")
    query.add_argument("name", choices=storage.READS)
    query.add_argument("--source", default="source-007")
    for name in ("enqueue", "crawl", "status"):
        command = commands.add_parser(name)
        command.add_argument("origin")
        if name != "status":
            command.add_argument("--authorized", action="store_true", required=True)
        command.add_argument("--local-fixture", action="store_true")
        if name == "enqueue":
            command.add_argument("paths", type=Path)
        elif name == "crawl":
            command.add_argument("--workers", type=int, default=4)
            command.add_argument("--rate", type=float, default=2)
            command.add_argument("--timeout", type=float, default=5)
            command.add_argument("--lease", type=float, default=30)
            command.add_argument("--max-attempts", type=int, default=4)
    from . import benchmark
    benchmark.configure(commands.add_parser("benchmark"))

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.command == "generate":
        if args.records < 1:
            parser.error("--records must be positive")
        for record in storage.generate(args.records, args.seed):
            print(json.dumps(record))
        return
    if args.command == "benchmark":
        benchmark.run(args)
        return
    if args.command in ("crawl", "enqueue", "status"):
        origin = crawler.Origin(args.origin, local=args.local_fixture)
    if args.command == "crawl":
        asyncio.run(crawler.drain(origin, workers=args.workers, rate=args.rate, timeout=args.timeout,
                                  lease=args.lease, max_attempts=args.max_attempts))
        return
    with storage.connect() as db:
        if args.command == "init":
            storage.init(db)
            result = {"initialized": True}
        elif args.command == "health":
            db.execute("SELECT 1 FROM documents LIMIT 1")
            db.execute("SELECT 1 FROM crawl_jobs LIMIT 1")
            result = {"ready": True}
        elif args.command == "query":
            parameters = (args.source,) if args.name == "source_latest" else ()
            result = db.execute(storage.READS[args.name], parameters).fetchall()
        elif args.command == "ingest":
            with args.input.open("rb") as rows:
                result = storage.ingest(db, json_lines(rows), args.batch_size)
        elif args.command == "status":
            result = dict(db.execute(
                "SELECT state,count(*) FROM crawl_jobs WHERE origin=%s GROUP BY state", (origin.value,)
            ).fetchall())
        else:
            inserted = 0
            with args.paths.open(encoding="utf-8") as lines:
                while batch := list(islice(lines, 2000)):
                    paths = [line.strip() for line in batch if line.strip()]
                    paths = [origin.path(path) for path in paths]
                    inserted += storage.enqueue(db, origin.value, paths)
                    db.commit()
            result = {"inserted": inserted}
    print(json.dumps(result, default=str))


if __name__ == "__main__":
    main()
