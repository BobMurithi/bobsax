# BobSave For Business — Foundation

This is an additive first implementation of the For Business workspace. It is isolated from the existing individual device and subscription tables.

## Included

- Company workspace creation; creator becomes the company owner.
- Company membership and roles: owner, administrator, fleet manager, employee, viewer.
- Invitation-only employee onboarding with a seven-day expiry, random bearer token, SHA-256 token hash at rest, single-use acceptance, authenticated-email matching, revocation, and audit events.
- Company fleet vehicle registry.
- Separate business device registry, with optional vehicle and active employee assignment.
- Business dashboard and a public navigation entry.
- Company-scoped access checks on business API endpoints.
- Origin validation for state-changing business API requests.
- Invitation redirect preservation through sign-in and account creation.

## Deliberately not included yet

- Email/SMS invitation delivery. The inviter copies the one-time link and sends it through a trusted channel. The raw token is returned once and is not stored in plaintext.
- Business subscription checkout, invoices, plan limits, or billing.
- Live GPS/device telemetry ingestion, location display, or hardware integrations. The business location-history table is only a data foundation.
- Editing employee roles, transferring ownership, vehicle editing/deletion, and device editing/deletion.
- Production deployment or database migration execution.

## Database behavior

The business API lazily creates its own additive tables and indexes on the first authenticated business API request. It does not alter `users`, `devices`, `device_locations`, or `subscriptions`. The application database role must have permission to create tables and indexes. For stricter production operations, move this DDL into a reviewed migration and run it separately before enabling the feature.

## Configuration

Set `BOBSAVE_PUBLIC_URL=https://bobsave.co.ke` in the application environment when the app is behind a reverse proxy or tunnel. If unset, invitation URLs are constructed using the request host and HTTPS, except localhost.

The existing Flask session configuration remains in effect. `SECRET_KEY` must be stable and secret across restarts and instances. Do not rely on the local development defaults in `run_flask.py` for production.

## Review and release checklist

1. Review this branch and the generated diff.
2. Configure a stable production `SECRET_KEY` and `BOBSAVE_PUBLIC_URL`.
3. Confirm the production database role can apply the additive schema, or convert the schema setup to an approved migration.
4. Run the application against a staging database and verify company creation, invitation, acceptance, revocation, membership removal, vehicle/device registration, and cross-company isolation.
5. Confirm existing individual login, devices, tracking, billing, and subscription flows remain unchanged.
6. Configure and test an email provider before describing invitations as email-delivered.
7. Do not merge or deploy until staging checks pass.

## Important

A company member can only query records within a company where they have an active membership. Company IDs, vehicle IDs, and membership IDs supplied by the client are revalidated against the selected company on the server. Individual BobSave accounts and their devices remain independent of business membership.
