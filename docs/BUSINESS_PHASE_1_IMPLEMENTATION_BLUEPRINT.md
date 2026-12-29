# BobSave For Business — Phase 1 Implementation Blueprint

**Status:** Approved for implementation planning
**Repository:** `BobMurithi/bobsax`
**Implementation branch:** `feature/business-operations-phase-1`
**Base:** `feature/business-foundation`
**Scope:** Business foundation hardening only. This document does not authorize production deployment, production database migration, merging unrelated pull requests, or destructive changes.

## 1. Objective

Strengthen the existing BobSave For Business foundation so that it can safely support the later tracking, dispatch, maintenance, reporting, and automation phases.

BobSave remains the customer-facing application and system of record. Fleetbase is an architectural reference only; Phase 1 must not add Fleetbase as a runtime dependency or transplant its Laravel/Ember/MySQL stack into this Flask/PostgreSQL application.

## 2. Non-negotiable preservation rules

1. Preserve existing individual-user sign-in, registration, devices, location tracking, billing, subscriptions, and admin behaviour.
2. Do not alter the existing individual `users`, `devices`, `device_locations`, or `subscriptions` data model as part of business fleet work.
3. Keep business records isolated and scoped to the owning `business_id`.
4. Preserve the invitation-only employee onboarding model and existing business roles unless a reviewed change is necessary.
5. Do not replace the current business dashboard in this backend phase.
6. Do not add external hardware integrations, dispatch, maintenance, billing, or payment processing in Phase 1.
7. Do not deploy, run production migrations, merge PRs, or change production configuration.

## 3. Existing foundation

The business foundation branch currently contains these business tables:

- `business_accounts`
- `business_members`
- `business_invitations`
- `business_vehicles`
- `business_devices`
- `business_device_locations`
- `business_audit_logs`

Existing capabilities include company creation, membership roles, invitation acceptance/revocation, vehicle and device registration, per-device hashed tracking credentials, GPS telemetry ingestion, location history, company-scoped authorization, and a basic fleet map.

Known limitations include incomplete vehicle/device editing, no first-class driver profiles or assignment history, no automated invitation delivery, no business billing enforcement, and schema initialization performed lazily by the business module. The current GPS map refresh is manual.

## 4. Phase 1 deliverables

### 4.1 Explicit database migrations

Replace lazy schema creation as the production schema-management strategy with versioned, reviewable PostgreSQL migrations.

Requirements:

- Introduce a migration ledger (for example, `schema_migrations`) with migration version, filename, checksum, and applied timestamp.
- Ensure migrations execute in a deterministic order and fail on checksum drift.
- Use transactions for migrations where PostgreSQL supports transactional DDL.
- Acquire a PostgreSQL advisory lock so two application instances cannot apply the same migration concurrently.
- Make migration execution an explicit release/developer command, not an implicit side effect of an ordinary business API request.
- Provide a safe baseline/adoption procedure for databases where the current business tables already exist. Do not blindly rerun initial CREATE statements against an unknown production state.
- Keep migration credentials separate from the normal runtime database role where operationally possible.
- Document backup, staging verification, rollback limitations, and forward-fix procedure.

Do not remove the existing schema initializer until the migration path has been tested against a disposable database and a staging copy containing the current business schema.

### 4.2 Driver profiles

Add a business-scoped driver profile. A driver may optionally link to an existing business member, but a driver profile must not require a BobSave login.

Proposed fields:

- `id`
- `business_id`
- `member_id` (nullable)
- `full_name`
- `phone`
- `license_number`
- `license_expiry`
- `status` (active, inactive, suspended)
- `created_at`
- `updated_at`

Validation must prevent cross-company member links and invalid status values. Treat licence information as sensitive operational data: expose it only to authorized company roles and avoid writing it into general application logs.

### 4.3 Vehicle/driver assignment history

Add a business-scoped assignment table rather than a single mutable driver field on the vehicle.

Proposed fields:

- `id`
- `business_id`
- `vehicle_id`
- `driver_id`
- `assigned_at`
- `ended_at` (nullable)
- `assigned_by` (nullable user reference, subject to existing schema conventions)

Enforce that the vehicle and driver belong to the same business. Default policy: one active driver assignment per vehicle and one active vehicle assignment per driver. Preserve completed assignments for history. Assignment and unassignment actions must create audit events.

### 4.4 Vehicle and device management

Complete the missing CRUD/status operations using the existing business tables and existing per-device credential mechanism.

- Vehicle list, detail, create, update, and status change.
- Device list, detail, update, and status change.
- Validate vehicle/device/member relationships against the selected business on the server.
- Do not return tracking-token hashes.
- Show raw tracking credentials only at issuance/rotation, once.
- Keep the existing telemetry endpoint and payload contract compatible.

### 4.5 Identity and authorization verification

The user has confirmed that Keycloak has been implemented. The current business foundation code inspected during planning uses the Flask session `user_id` and resolves the BobSave user from PostgreSQL. Before changing authentication code:

1. Inspect the current implementation branch for the Keycloak callback/token validation and identity mapping.
2. Verify issuer, audience, signature, expiry, state/nonce, and secure callback handling as applicable to the actual integration.
3. Establish the stable Keycloak subject-to-BobSave-user mapping; do not map users by mutable email alone.
4. Verify logout/session expiry and account linking behaviour.
5. Ensure business authorization remains based on active BobSave business membership and server-side role checks, not client-supplied claims or IDs.
6. Do not replace or duplicate the existing Keycloak integration. Extend only after its actual implementation is understood.

Implementation and production verification must be reported separately.

## 5. Proposed code organisation

These are proposed paths; inspect the current repository before creating them and adapt to existing conventions rather than forcing a new structure.

```text
business/
  permissions.py
  auth.py
  services/
    vehicles.py
    drivers.py
    devices.py
    assignments.py
  routes/
    vehicles.py
    drivers.py
    devices.py
    assignments.py

migrations/
  runner.py
  versions/
    001_business_foundation_baseline.sql
    002_business_drivers.sql
    003_business_vehicle_assignments.sql
    004_business_fleet_constraints.sql

tests/
  test_business_permissions.py
  test_business_vehicles.py
  test_business_drivers.py
  test_business_devices.py
  test_business_assignments.py
  test_business_isolation.py
  test_individual_regression.py
```

Keep `app.py` and `business.py` as compatible entry points during incremental refactoring. Do not move or rename existing route files without proving imports and deployment entry points remain compatible.

## 6. Proposed API contracts

Use the existing business API conventions and response envelope where practical. Confirm route naming and avoid duplicating existing endpoints before implementation.

### Vehicles

- `GET /api/businesses/{business_id}/vehicles`
- `POST /api/businesses/{business_id}/vehicles`
- `GET /api/businesses/{business_id}/vehicles/{vehicle_id}`
- `PATCH /api/businesses/{business_id}/vehicles/{vehicle_id}`
- `PATCH /api/businesses/{business_id}/vehicles/{vehicle_id}/status`

### Drivers

- `GET /api/businesses/{business_id}/drivers`
- `POST /api/businesses/{business_id}/drivers`
- `GET /api/businesses/{business_id}/drivers/{driver_id}`
- `PATCH /api/businesses/{business_id}/drivers/{driver_id}`
- `PATCH /api/businesses/{business_id}/drivers/{driver_id}/status`

### Assignments

- `GET /api/businesses/{business_id}/assignments`
- `POST /api/businesses/{business_id}/assignments`
- `POST /api/businesses/{business_id}/assignments/{assignment_id}/end`

### Devices

- `GET /api/businesses/{business_id}/devices`
- `GET /api/businesses/{business_id}/devices/{device_id}`
- `PATCH /api/businesses/{business_id}/devices/{device_id}`
- `PATCH /api/businesses/{business_id}/devices/{device_id}/status`

Keep the existing GPS endpoint unchanged:

`POST /api/business-device-telemetry/{device_id}/location`

## 7. Authorization policy

Use the existing roles: owner, administrator, fleet_manager, employee, viewer.

- Owner/administrator: manage company settings, members, vehicles, drivers, devices, and assignments.
- Fleet manager: manage fleet vehicles, drivers, devices, and assignments.
- Employee: access only explicitly permitted assigned operational information.
- Viewer: read-only access to permitted business information.

Every endpoint must authenticate the caller, check active company membership, enforce role permissions, and validate that every referenced object belongs to the same business. Return non-disclosing not-found responses where appropriate to avoid leaking cross-company records.

## 8. Required tests and acceptance criteria

### Database and migration tests

- Fresh disposable database can apply migrations in order.
- Existing business schema can be adopted using a documented, verified baseline procedure.
- Re-running migration command is safe and reports no pending migrations.
- Checksum mismatch fails clearly.
- Concurrent migration attempts serialize safely.
- Migration failure does not leave an undocumented partial state.

### Business feature tests

- Create/list/view/update/status vehicle.
- Create/list/view/update/status driver.
- Link a driver to a member in the same company.
- Reject cross-company member, driver, vehicle, and device references.
- Assign and end driver/vehicle assignment.
- Reassignment closes the previous assignment and preserves history.
- Reject duplicate active assignments under the Phase 1 policy.
- Device credential rotation invalidates the previous credential.
- Audit events are written for important mutations.
- Viewer and employee cannot perform management operations.

### Regression tests

- Individual signup, sign-in, logout, profile, devices, tracking, billing, subscriptions, and admin flows continue to work.
- Existing individual database tables and records remain unchanged.
- Existing business invitation flow remains compatible.
- Existing GPS telemetry request format remains compatible.

All database tests must run against PostgreSQL. Mock-only tests are insufficient for constraints, transactions, locking, and migration validation.

## 9. Implementation sequence

1. Inspect current branch, PR stack, application entry points, dependencies, database conventions, Keycloak implementation, and tests. Record actual findings before editing.
2. Add this blueprint and create the isolated Phase 1 branch.
3. Design migration adoption and runner; test against a disposable PostgreSQL database before changing runtime schema initialisation.
4. Add driver and assignment migrations.
5. Add services and endpoints for drivers and assignments.
6. Complete vehicle/device CRUD and status operations.
7. Verify Keycloak identity mapping and centralize business permission checks without replacing the current integration.
8. Add PostgreSQL integration tests and individual regression tests.
9. Run syntax, lint, unit, integration, and diff checks; report any unavailable environment-dependent tests.
10. Open a draft PR for review. Do not merge or deploy.

## 10. Explicit exclusions

Phase 1 does not include:

- Dispatch boards, jobs, orders, route planning, or proof of delivery.
- Geofences, automated alerting, continuous map polling, or hardware vendor integrations.
- Maintenance, inspections, fuel, or fleet analytics.
- Business billing, payment processing, or plan enforcement.
- New PWA background-location guarantees.
- Fleetbase installation or runtime integration.
- Public-site redesign or business dashboard replacement.
- Production database changes or deployment.

## 11. Definition of done

Phase 1 is complete only when the code is reviewed, PostgreSQL migrations and tests pass in a safe environment, cross-company isolation is demonstrated, existing individual flows pass regression tests, and Keycloak-to-BobSave identity mapping is verified against the actual implementation. A successful syntax check alone is not sufficient.


## 8.1 Business dashboard integration

The existing `Where/business.html` workspace is retained and extended rather than replaced. The Phase 1 dashboard integration now adds:
- Driver registration and listing, including licence expiry display where the caller's role permits it.
- Driver detail editing and active/inactive status controls.
- Vehicle detail editing and status controls.
- Device detail editing, status controls, and the existing one-time tracking-key rotation flow.
- Vehicle/driver assignment creation, assignment history, and ending active assignments.
- Company-scoped recent activity history.
- Existing invitation, employee, GPS map, location history, vehicle, and device workflows remain in the same workspace.

The activity endpoint is read-only and scoped to the active business membership. UI changes call the existing Flask session-protected APIs; no new frontend identity mechanism is introduced.

