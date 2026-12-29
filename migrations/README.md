# BobSave database migrations

This directory contains explicit, versioned PostgreSQL migrations. Migrations
must be reviewed and tested against a disposable database before staging use.

## Commands

From the repository root, with the same PostgreSQL environment variables used
by the application:

```powershell
python migrations/runner.py status
python migrations/runner.py preflight
python migrations/runner.py apply
```

The default command is `status`. Run `preflight` before reviewing an apply. The
`apply` command runs preflight again and refuses to proceed if the existing
business schema, legacy device foreign keys, PostgreSQL version, or tenant
relationships do not match the migration's assumptions. The runner does not
run at Flask startup or during an API request.

## Migration naming and immutability

Use `NNN_lowercase_description.sql`, for example
`002_business_drivers.sql`. Versions must be unique and ordered. Once a
migration has been applied to any shared environment, do not edit it; add a
new migration instead. The runner records a SHA-256 checksum and rejects
checksum or filename drift.

## Safety and adoption

The runner creates `schema_migrations` only when the explicit `apply`
command is used. It serializes migration runs using a PostgreSQL transaction
advisory lock and applies the pending migration batch in one transaction.

**PostgreSQL 15 or newer is required** for the column-specific foreign-key
`ON DELETE SET NULL` behavior used to preserve each device's business owner.

**No baseline migration is included yet.** Existing BobSave databases may
already contain some or all business tables created by the current lazy
initializer. Do not mark a baseline as applied or execute a guessed baseline
against a live database. First inspect the actual schema in a disposable
database and staging copy, run the preflight checks, define an adoption
procedure, and test both a fresh business foundation and a database containing
the existing business schema. Preflight deliberately refuses to infer a
baseline or silently repair cross-business device assignments.

Do not run `apply` against production as part of this change. Back up the
database and obtain a separate release approval before any production change.

## Current limitation

The current Phase 1 migration adds driver profiles, vehicle/driver assignment
history, and same-business device relationship constraints. It is not a
baseline migration and must not be used to infer or repair an unknown existing
database state. A separate reviewed adoption procedure is still required for
shared environments that already contain business data.
