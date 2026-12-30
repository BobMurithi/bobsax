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

## Fleet tracking foundation

Each business device can be issued an independent, randomly generated bearer credential. Only its SHA-256 hash is stored. The raw credential is returned once when a device is registered or when a fleet administrator rotates its credential. Rotating immediately invalidates the previous credential.

A compatible tracker, mobile application, or server-side gateway sends GPS updates to:

```text
POST /api/business-device-telemetry/{device_id}/location
Authorization: Bearer {device_tracking_token}
Content-Type: application/json
```

Example payload:

```json
{
  "latitude": -1.286389,
  "longitude": 36.817223,
  "recorded_at": "2026-12-28T12:00:00Z",
  "accuracy_m": 8.5,
  "speed_kph": 42.0,
  "heading_deg": 180,
  "source": "gps"
}
```

The API validates coordinate ranges, timestamp format/timezone, optional telemetry ranges, active device status and the per-device credential. It accepts timestamps no more than 30 days old and no more than five minutes in the future, and limits ingestion to one update per second per device. GPS history is isolated to the business device tables. The authenticated business locations API enforces active company membership before returning map or history data.

The dashboard uses Leaflet and OpenStreetMap tiles to display latest reported positions and a route trace from recent history. The map is refreshed manually; continuous polling is intentionally not enabled until real device traffic and operational load have been verified.

**Tracking is not activated merely by registering an IMEI.** The tracker must be configured to send this API request, or a compatible gateway must translate its vendor protocol into this payload. The IMEI is an identifier, not an authentication credential. Keep tracking tokens secret and rotate them immediately if exposed.
