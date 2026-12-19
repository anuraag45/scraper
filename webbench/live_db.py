"""Durable live queue storage, with SQLite retained for local research."""
import os
from contextlib import contextmanager
from urllib.parse import urlsplit

from . import store


def database_url():
    return os.getenv("WEBBENCH_LIVE_DATABASE_URL", "")


class PostgresConnection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        return self.connection.execute(sql.replace("?", "%s"), params)

    def executemany(self, sql, params):
        with self.connection.cursor() as cursor:
            cursor.executemany(sql.replace("?", "%s"), params)


@contextmanager
def transaction():
    url = database_url()
    if not url:
        with store.db() as connection:
            yield connection
        return
    import psycopg
    import certifi
    from psycopg.rows import dict_row

    options = {"sslmode": "verify-full", "sslrootcert": certifi.where()}
    if (os.getenv("WEBBENCH_LOCAL_PUBLIC_TEST") == "yes"
            and urlsplit(url).hostname in {"localhost", "127.0.0.1"}):
        options = {"sslmode": "disable"}
    with psycopg.connect(url, row_factory=dict_row, connect_timeout=8, **options) as connection:
        connection.execute("SET LOCAL statement_timeout = '8s'")
        connection.execute("SELECT pg_advisory_xact_lock(74290734)")
        yield PostgresConnection(connection)


def scalar(connection, sql, params=()):
    row = connection.execute(sql, params).fetchone()
    return next(iter(dict(row).values()))


def migrate(schema):
    with transaction() as connection:
        for statement in schema.strip().split(";"):
            if statement.strip():
                connection.execute(statement)
        if database_url():
            connection.execute("ALTER TABLE live_runs ADD COLUMN IF NOT EXISTS principal TEXT NOT NULL DEFAULT 'operator'")
        else:
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(live_runs)")}
            if "principal" not in columns:
                connection.execute("ALTER TABLE live_runs ADD COLUMN principal TEXT NOT NULL DEFAULT 'operator'")
        connection.execute("CREATE INDEX IF NOT EXISTS live_principal ON live_runs(principal,started)")
