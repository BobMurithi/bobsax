"""Explicit PostgreSQL migration runner for BobSave.

This runner is intentionally separate from Flask request handling. It never
runs automatically when the application starts or when an API is called.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

import psycopg2
from psycopg2.extras import RealDictCursor

MIGRATIONS_DIR = Path(__file__).resolve().parent / "versions"
MIGRATION_NAME = re.compile(r"^(\d{3,})_[a-z0-9_]+\.sql$")
LOCK_ID = 731905242


def connect():
    return psycopg2.connect(
        host=os.getenv("PGHOST"),
        database=os.getenv("PGDATABASE"),
        user=os.getenv("PGUSER"),
        password=os.getenv("PGPASSWORD"),
        port=os.getenv("PGPORT", "5432"),
        connect_timeout=int(os.getenv("PGCONNECT_TIMEOUT", "10")),
    )


def discover_migrations():
    migrations = []
    for path in MIGRATIONS_DIR.glob("*.sql"):
        match = MIGRATION_NAME.fullmatch(path.name)
        if not match:
            raise RuntimeError(
                f"Invalid migration filename {path.name!r}; expected "
                "'NNN_lowercase_description.sql'."
            )
        version = int(match.group(1))
        sql = path.read_text(encoding="utf-8")
        if not sql.strip():
            raise RuntimeError(f"Migration {path.name} is empty.")
        migrations.append((version, path.name, sql, hashlib.sha256(sql.encode("utf-8")).hexdigest()))
    migrations.sort(key=lambda item: item[0])
    versions = [item[0] for item in migrations]
    if len(versions) != len(set(versions)):
        raise RuntimeError("Duplicate migration version numbers found.")
    return migrations


def ensure_ledger(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version BIGINT PRIMARY KEY,
            filename VARCHAR(255) NOT NULL,
            checksum CHAR(64) NOT NULL,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)


def read_applied(cur):
    cur.execute("""
        SELECT version, filename, checksum, applied_at
        FROM schema_migrations ORDER BY version
    """)
    return {int(row["version"]): row for row in cur.fetchall()}


def status():
    migrations = discover_migrations()
    with connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT to_regclass('public.schema_migrations') AS ledger")
            ledger_exists = cur.fetchone()["ledger"] is not None
            applied = {}
            if ledger_exists:
                applied = read_applied(cur)
    print(f"Migration files: {len(migrations)}")
    print(f"Migration ledger: {'present' if ledger_exists else 'not created'}")
    for version, filename, _sql, checksum in migrations:
        row = applied.get(version)
        if row is None:
            state = "PENDING"
        elif row["filename"] != filename or row["checksum"].strip() != checksum:
            state = "CHECKSUM/NAME MISMATCH"
        else:
            state = "APPLIED"
        print(f"{version:>4}  {state:<22} {filename}")
    unknown = sorted(set(applied) - {item[0] for item in migrations})
    if unknown:
        print("Applied versions missing from this checkout:", ", ".join(map(str, unknown)))
        return 1
    if any(applied.get(v) and (applied[v]["filename"] != name or applied[v]["checksum"].strip() != checksum)
           for v, name, _sql, checksum in migrations):
        return 1
    return 0


def apply():
    migrations = discover_migrations()
    with connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
            ensure_ledger(cur)
            applied = read_applied(cur)
            known_versions = {item[0] for item in migrations}
            unknown = sorted(set(applied) - known_versions)
            if unknown:
                raise RuntimeError(
                    "Database contains migration versions absent from this checkout: "
                    + ", ".join(map(str, unknown))
                )
            for version, filename, sql, checksum in migrations:
                existing = applied.get(version)
                if existing:
                    if existing["filename"] != filename or existing["checksum"].strip() != checksum:
                        raise RuntimeError(
                            f"Migration {version} differs from the already-applied file. "
                            "Do not edit applied migrations; create a new migration."
                        )
                    print(f"SKIP {version}: {filename}")
                    continue
                print(f"APPLY {version}: {filename}")
                cur.execute(sql)
                cur.execute("""
                    INSERT INTO schema_migrations (version, filename, checksum)
                    VALUES (%s, %s, %s)
                """, (version, filename, checksum))
        # psycopg2 connection context commits the complete migration batch here.
    print("Migration run completed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "apply"), nargs="?", default="status")
    args = parser.parse_args()
    try:
        if args.command == "apply":
            apply()
        else:
            return status()
    except Exception as exc:
        print(f"Migration error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
