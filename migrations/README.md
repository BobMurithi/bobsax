# BobSave database migrations

This directory contains explicit, versioned PostgreSQL migrations. Migrations
must be reviewed and tested against a disposable database before staging use.

## Commands

From the repository root, with the same PostgreSQL environment variables used
by the application:

```powershell
python migrations/runner.py status
python migrations/runner.py apply
```

The default command is `status`. The runner does not run at Flask startup or
during an API request.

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

**No baseline migration is included yet.** Existing BobSave databases may
already contain some or all business tables created by the current lazy
initializer. Do not mark a baseline as applied or execute a guessed baseline
against a live database. First inspect the actual schema in a disposable
database and staging copy, define an adoption/preflight procedure, and test
both a fresh database and a database containing the existing business schema.

Do not run `apply` against production as part of this change. Back up the
database and obtain a separate release approval before any production change.

## Current limitation

This initial runner is infrastructure only. It does not create, alter, or
migrate any BobSave business tables until reviewed SQL files are added under
`versions/`.
