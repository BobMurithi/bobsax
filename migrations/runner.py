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
MIGRATION_NAME = re.compile(r"^(\\d{3,})_[a-z0-9_]+\\.sql$")
LOCK_ID = 731905242

REQUIRED_COLUMNS = {
    "users": {"id"},
    "business_accounts": {"id", "status"},
    "business_members": {"id", "business_id", "status"},
    "business_vehicles": {"id", "business_id"},
    "business_devices": {"id", "business_id", "vehicle_id", "assigned_member_id"},
    "business_audit_logs": {"business_id", "actor_user_id", "action", "target_type", "target_id", "details"},
}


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


def _load_applied(cur):
    cur.execute("SELECT to_regclass('public.schema_migrations') AS ledger")
    if cur.fetchone()["ledger"] is None:
        return {}
    return read_applied(cur)


def _validate_ledger(migrations, applied):
    known_versions = {item[0] for item in migrations}
    unknown = sorted(set(applied) - known_versions)
    if unknown:
        raise RuntimeError(
            "Database contains migration versions absent from this checkout: "
            + ", ".join(map(str, unknown))
        )
    for version, filename, _sql, checksum in migrations:
        existing = applied.get(version)
        if existing and (
            existing["filename"] != filename
            or existing["checksum"].strip() != checksum
        ):
            raise RuntimeError(
                f"Migration {version} differs from the already-applied file. "
                "Do not edit applied migrations; create a new migration."
            )


def preflight():
    """Check prerequisites and legacy data before any pending migration runs."""
    migrations = discover_migrations()
    try:
        with connect() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                applied = _load_applied(cur)
                _validate_ledger(migrations, applied)
                pending = [item for item in migrations if item[0] not in applied]
                if not pending:
                    print("Preflight: no pending migrations; applied ledger matches this checkout.")
                    return 0

                cur.execute("SHOW server_version_num")
                server_version = int(cur.fetchone()["server_version_num"])
                if server_version < 150000:
                    raise RuntimeError(
                        "PostgreSQL 15 or newer is required for the column-specific "
                        "ON DELETE SET NULL constraints in this migration."
                    )

                cur.execute("""
                    SELECT table_name, column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = ANY(%s)
                """, (list(REQUIRED_COLUMNS),))
                actual_columns = {}
                for row in cur.fetchall():
                    actual_columns.setdefault(row["table_name"], set()).add(row["column_name"])

                missing = []
                for table, columns in REQUIRED_COLUMNS.items():
                    if table not in actual_columns:
                        missing.append(f"missing table public.{table}")
                        continue
                    for column in sorted(columns - actual_columns[table]):
                        missing.append(f"missing column public.{table}.{column}")
                if missing:
                    raise RuntimeError("Base business schema is incomplete: " + "; ".join(missing))

                cur.execute("""
                    SELECT conname
                    FROM pg_constraint
                    WHERE conrelid = 'public.business_devices'::regclass
                      AND contype = 'f'
                """)
                foreign_keys = {row["conname"] for row in cur.fetchall()}
                expected_fks = {
                    "business_devices_vehicle_id_fkey",
                    "business_devices_assigned_member_id_fkey",
                }
                missing_fks = expected_fks - foreign_keys
                if missing_fks:
                    raise RuntimeError(
                        "Expected legacy device foreign keys are missing: "
                        + ", ".join(sorted(missing_fks))
                        + ". Inspect the schema manually; do not guess constraint names."
                    )

                cur.execute("""
                    SELECT to_regclass('public.business_drivers') AS drivers,
                           to_regclass('public.business_vehicle_assignments') AS assignments
                """)
                targets = cur.fetchone()
                if targets["drivers"] or targets["assignments"]:
                    raise RuntimeError(
                        "Driver or assignment tables already exist while migration 001 is pending. "
                        "Manual adoption review is required; refusing to overwrite or infer a baseline."
                    )

                cur.execute("""
                    SELECT EXISTS (
                        SELECT 1 FROM business_devices d
                        JOIN business_vehicles v ON v.id = d.vehicle_id
                        WHERE d.vehicle_id IS NOT NULL AND d.business_id <> v.business_id
                    ) AS vehicle_mismatch,
                    EXISTS (
                        SELECT 1 FROM business_devices d
                        JOIN business_members m ON m.id = d.assigned_member_id
                        WHERE d.assigned_member_id IS NOT NULL AND d.business_id <> m.business_id
                    ) AS member_mismatch
                """)
                mismatches = cur.fetchone()
                if mismatches["vehicle_mismatch"] or mismatches["member_mismatch"]:
                    raise RuntimeError(
                        "Existing business devices contain cross-business links. "
                        "Resolve and review these records before applying the migration."
                    )

        print("Preflight: PASS. Base schema and legacy device relationships are compatible.")
        return 0
    except Exception as exc:
        print(f"Preflight: FAIL. {exc}", file=sys.stderr)
        return 1


def status():
    migrations = discover_migrations()
    with connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            applied = _load_applied(cur)
    _validate_ledger(migrations, applied)
    print(f"Migration files: {len(migrations)}")
    print(f"Migration ledger: {'present' if applied or _ledger_exists() else 'not created'}")
    for version, filename, _sql, _checksum in migrations:
        row = applied.get(version)
        state = "APPLIED" if row else "PENDING"
        print(f"{version:>4}  {state:<22} {filename}")
    return 0


def _ledger_exists():
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.schema_migrations')")
            return cur.fetchone()[0] is not None


def apply():
    if preflight() != 0:
        raise RuntimeError("Migration preflight failed; no database changes were made.")
    migrations = discover_migrations()
    with connect() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
            ensure_ledger(cur)
            applied = read_applied(cur)
            _validate_ledger(migrations, applied)
            for version, filename, sql, checksum in migrations:
                if version in applied:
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
    parser.add_argument(
        "command", choices=("status", "preflight", "apply"), nargs="?", default="status"
    )
    args = parser.parse_args()
    try:
        if args.command == "apply":
            apply()
        elif args.command == "preflight":
            return preflight()
        else:
            return status()
    except Exception as exc:
        print(f"Migration error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
