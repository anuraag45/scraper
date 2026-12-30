"""PostgreSQL storage for append-only documents and leased crawl checkpoints."""
import os
import re
from datetime import UTC, datetime, timedelta
from itertools import islice
from random import Random
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

TABLES = (
    """CREATE TABLE IF NOT EXISTS documents (
        record_id text PRIMARY KEY, source text NOT NULL,
        observed_at timestamptz NOT NULL, status smallint NOT NULL CHECK (status BETWEEN 100 AND 599),
        body text NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS crawl_jobs (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        origin text NOT NULL, path text NOT NULL, UNIQUE (origin,path),
        state text NOT NULL DEFAULT 'queued'
            CHECK (state IN ('queued','leased','done','denied','failed')),
        attempts integer NOT NULL DEFAULT 0,
        due_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        lease_until timestamptz, owner uuid,
        status smallint, body text, error text,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(), started_at timestamptz,
        finished_at timestamptz)""",
)
INDEXES = (
    "CREATE INDEX IF NOT EXISTS documents_source_latest ON documents (source, observed_at DESC, record_id)",
    """CREATE INDEX IF NOT EXISTS documents_failed_latest
        ON documents (observed_at DESC, record_id) WHERE status >= 500""",
    """CREATE INDEX IF NOT EXISTS crawl_ready
        ON crawl_jobs (origin,due_at,id) WHERE state IN ('queued','leased')""",
)
READS = {
    "source_latest": """SELECT record_id,observed_at,status FROM documents
                        WHERE source=%s ORDER BY observed_at DESC,record_id LIMIT 50""",
    "failed_latest": """SELECT record_id,observed_at,status FROM documents
                        WHERE status >= 500 ORDER BY observed_at DESC,record_id LIMIT 50""",
}
COLUMNS = ("record_id", "source", "observed_at", "status", "body")


def database_dsn():
    return os.environ["WEBBENCH_BULK_DATABASE_URL"]


def worker_application_name():
    return "bulk_worker:" + os.environ.get("WEBBENCH_BULK_SCHEMA", "webbench_bulk")


def connect(application_name="webbench_bulk"):
    schema = os.environ.get("WEBBENCH_BULK_SCHEMA", "webbench_bulk")
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}", schema):
        raise ValueError("invalid WEBBENCH_BULK_SCHEMA")
    return psycopg.connect(
        database_dsn(), connect_timeout=3, tcp_user_timeout=5000, application_name=application_name,
        options=f"-csearch_path={schema} -cstatement_timeout=10000 -clock_timeout=3000",
    )


def init(db, *, temporary=False, indexes=True):
    if not temporary:
        schema = os.environ.get("WEBBENCH_BULK_SCHEMA", "webbench_bulk")
        db.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
    for ddl in TABLES:
        db.execute(ddl.replace("CREATE TABLE", "CREATE TEMP TABLE", 1) if temporary else ddl)
    if indexes:
        add_indexes(db)


def add_indexes(db):
    for ddl in INDEXES:
        db.execute(ddl)


def generate(count=100_000, seed=42):
    random = Random(seed)
    start = datetime(2025, 1, 1, tzinfo=UTC)
    for index in range(count):
        source = f"source-{random.randrange(250):03}"
        status = 503 if random.randrange(100) == 0 else 200
        observed = start + timedelta(seconds=random.randrange(31 * 86400))
        body = f"Synthetic document {index:06} from {source}. " + f"{random.getrandbits(64):016x} " * 12
        yield dict(zip(COLUMNS, (f"{seed}:{index:06}", source, observed.isoformat(), status, body)))


def validate(record):
    if not isinstance(record, dict) or set(record) != set(COLUMNS):
        raise ValueError("expected document fields")
    key, source, stamp, status, body = (record[column] for column in COLUMNS)
    for value, limit in ((key, 128), (source, 128), (body, 65536)):
        if not isinstance(value, str) or not value.strip() or "\0" in value:
            raise ValueError("invalid text")
        try:
            size = len(value.encode("utf-8"))
        except UnicodeError as exc:
            raise ValueError("invalid UTF-8") from exc
        if size > limit:
            raise ValueError("text exceeds byte limit")
    if not isinstance(stamp, str) or len(stamp) > 64 or type(status) is not int or not 100 <= status <= 599:
        raise ValueError("invalid timestamp or HTTP status")
    observed = datetime.fromisoformat(stamp)
    if observed.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    try:
        observed = observed.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("timestamp out of range") from exc
    return key, source, observed, status, body


def ingest(db, records, batch_size=2000, *, commit=True):
    if not 1 <= batch_size <= 10_000:
        raise ValueError("batch size must be in 1..10000")
    stats = {"seen": 0, "invalid": 0, "inserted": 0, "duplicates": 0}
    db.execute("""CREATE TEMP TABLE IF NOT EXISTS document_stage (
        seq integer, record_id text, source text, observed_at timestamptz,
        status smallint, body text)""")
    records = iter(records)
    while batch := list(islice(records, batch_size)):
        db.execute("TRUNCATE document_stage")
        accepted = 0
        with db.cursor().copy("COPY document_stage FROM STDIN") as copy:
            for sequence, record in enumerate(batch):
                stats["seen"] += 1
                try:
                    validated = validate(record)
                except ValueError:
                    stats["invalid"] += 1
                    continue
                copy.write_row((sequence, *validated))
                accepted += 1
        inserted = db.execute("""
            INSERT INTO documents (record_id,source,observed_at,status,body)
            SELECT DISTINCT ON (record_id) record_id,source,observed_at,status,body
            FROM document_stage ORDER BY record_id,seq
            ON CONFLICT (record_id) DO NOTHING
        """).rowcount
        if commit:
            db.commit()
        stats["inserted"] += inserted
        stats["duplicates"] += accepted - inserted
    if commit:
        db.commit()
    return stats


def enqueue(db, origin, paths):
    return db.execute("""
        INSERT INTO crawl_jobs (origin,path)
        SELECT %s,path FROM unnest(%s::text[]) AS items(path)
        ON CONFLICT (origin,path) DO NOTHING
    """, (origin, list(paths))).rowcount


def claim(db, origin, lease, max_attempts):
    db.execute("""
        UPDATE crawl_jobs SET state='failed', error='lease_expired',
            finished_at=clock_timestamp(), lease_until=NULL, owner=NULL
        WHERE origin=%s AND state IN ('queued','leased')
          AND due_at <= statement_timestamp() AND attempts >= %s
    """, (origin, max_attempts))
    with db.cursor(row_factory=dict_row) as cursor:
        return cursor.execute("""
            WITH next AS (
                SELECT id FROM crawl_jobs
                WHERE origin=%s AND state IN ('queued','leased')
                  AND due_at <= statement_timestamp()
                  AND (lease_until IS NULL OR lease_until <= statement_timestamp())
                  AND attempts < %s
                ORDER BY due_at,id LIMIT 1 FOR UPDATE SKIP LOCKED
            )
            UPDATE crawl_jobs AS job SET state='leased', attempts=attempts+1, owner=%s,
                started_at=clock_timestamp(),
                due_at=statement_timestamp()+make_interval(secs=>%s),
                lease_until=statement_timestamp()+make_interval(secs=>%s)
            FROM next WHERE job.id=next.id
            RETURNING job.id,job.path,job.owner,job.attempts
        """, (origin, max_attempts, uuid4(), lease, lease)).fetchone()


def finish(db, job, state, status=None, body=None, error=None, delay=0):
    return bool(db.execute("""
        UPDATE crawl_jobs SET state=%s, status=%s, body=%s, error=%s,
            due_at=statement_timestamp()+make_interval(secs=>%s),
            finished_at=CASE WHEN %s='queued' THEN NULL ELSE clock_timestamp() END,
            owner=NULL, lease_until=NULL
        WHERE id=%s AND owner=%s AND state='leased' AND lease_until > statement_timestamp()
    """, (state, status, body, error, delay, state, job["id"], job["owner"])).rowcount)


def pending(db, origin):
    return db.execute("""
        SELECT EXISTS (SELECT 1 FROM crawl_jobs WHERE origin=%s AND state IN ('queued','leased'))
    """, (origin,)).fetchone()[0]
