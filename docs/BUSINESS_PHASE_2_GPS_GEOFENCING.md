# BobSave For Business — Phase 2 GPS & Geofencing

**Status:** Design baseline for implementation
**Branch:** `feature/business-gps-phase-2`
**Base:** `feature/business-operations-phase-1`
**Relationship:** Stacked on draft PR #5; do not merge or deploy independently.

## 1. Objective

Extend BobSave's existing business-device telemetry into practical fleet visibility: configurable geofences, durable entry/exit events, and a reviewable event feed. This is an additive upgrade to BobSave, not a Fleetbase replacement or a new tracking service.

## 2. Existing architecture verified in the repository

The current Flask/PostgreSQL application already provides:

- Business devices with company ownership, optional vehicle and employee assignments, status, IMEI, and per-device bearer-token hashes.
- A credential-protected ingestion endpoint: `POST /api/business-device-telemetry/<device_id>/location`.
- Validation of latitude/longitude, optional accuracy/speed/heading, timezone-aware recorded timestamps, a 30-day accepted timestamp window, and per-device request throttling.
- `business_device_locations` with recorded/received timestamps and a device/time index.
- Company-authorized location history and latest-position endpoint: `GET /api/businesses/<business_id>/locations`.
- A business dashboard with existing map and history views.
- Separate individual-user tracking tables and routes (`devices`, `device_locations`, `/api/devices/<id>/location`, `/api/devices/<id>/history`). Phase 2 must not alter these individual-user routes or tables.

## 3. Phase 2 scope

### 2.1 Geofence management

Add company-scoped circular geofences first. Each fence has:

- Name and optional description.
- Centre latitude and longitude.
- Radius in metres.
- Active/inactive state.
- Created/updated timestamps and creator reference.

Initial geometry is a circle. Polygon support is deliberately deferred until the circle workflow, map UX, event semantics, and performance are validated.

### 2.2 Geofence transitions

Evaluate each accepted business-device location against active geofences belonging to that device's business. Persist an event only when a device transitions from outside to inside or inside to outside.

Required properties:

- Event types: `geofence.entered` and `geofence.exited`.
- Persist business, geofence, device, optional vehicle, source location, event time, and a compact snapshot of the fence/location values.
- Maintain per-device/per-geofence inside/outside state to avoid emitting an event for every GPS point.
- Process location insert, state transition, and event insert in the same PostgreSQL transaction.
- Replaying an identical location must not create duplicate transition events.
- Inactive devices and inactive geofences do not create transitions.
- Device/geofence relationships are always constrained by the same business ID.

### 2.3 Event centre

Provide a company-authorized, bounded, paginated event history. The business dashboard gains geofence management, configurable overspeed rules, map overlays, and a recent tracking-events section while preserving existing employee, vehicle, device, map, and history sections.

### 2.4 Overspeed events

Use the existing optional GPS `speed_kph` field. Companies may configure a speed threshold (10–250 km/h); a blank threshold disables overspeed events. When reported speed exceeds the threshold, persist a `tracking.overspeed` event. Apply a company-configurable cooldown (60–3600 seconds, default 300) per device to avoid event spam. This is an event record only; it does not automatically message drivers or authorities.

### 2.5 Notifications and automation

First persist and expose reliable events. Then connect them to BobSave's existing notification/automation mechanisms after confirming those mechanisms and delivery preferences in the repository. Do not introduce a second messaging engine or silently send SMS/email. Notification delivery must be opt-in/configurable and auditable.

## 4. Explicitly deferred

- Polygon geofences and route corridors.
- Automatic dispatch, job assignment, and driver navigation.
- Maintenance, fuel, expenses, and vehicle inspection workflows.
- Offline-device alerts that require a scheduler/worker not yet verified in this repository.
- External hardware/vendor integrations.
- Guaranteed continuous background GPS from a browser/PWA. Browser background execution is OS-controlled; do not promise tracking while a browser is suspended.
- Individual-user tracking changes.
- Fleetbase runtime dependency or stack migration.

Idle alerts remain deferred because the current telemetry does not provide a verified ignition state or a background scheduler. Overspeed events are now supported from the existing speed telemetry with an explicit company-configured threshold and cooldown.

## 5. Data and migration design

Use a new ordered PostgreSQL migration; never add Phase 2 tables through the legacy lazy schema initializer.

Proposed tables:

- `business_geofences`: business-scoped circular fence configuration, indexed by business and active state.
- `business_geofence_device_state`: unique state row per geofence/device pair, storing current inside/outside state and last evaluated location ID/time.
- `business_tracking_events`: immutable event records with business/geofence/device references, event type/time, source location reference, and JSONB snapshot.

Constraints and indexes:

- Composite foreign keys or equivalent database constraints must ensure geofence, device, and vehicle belong to the same business.
- Unique `(geofence_id, business_device_id)` state.
- Event index `(business_id, occurred_at DESC, id DESC)`.
- Event query filters must include business ID.
- Use PostGIS only if it is already an installed/approved dependency; otherwise use a parameterized Haversine calculation in PostgreSQL or application code. Do not introduce a new database extension as an implicit deployment prerequisite.
- Define deletion behavior so geofence deletion cannot erase historical events. Prefer soft deactivation; retain event snapshots.

## 6. Authorization and privacy

- Owners, administrators, and fleet managers can create, edit, activate, and deactivate geofences.
- Active business members can read geofences and tracking events according to their existing role policy.
- All reads and writes are scoped to the selected business membership.
- Device ingestion remains authenticated by its per-device hashed bearer token; raw tokens are never stored or logged.
- Do not expose employee licence data in event payloads.
- Avoid unnecessary precise-location disclosure in audit logs; audit configuration changes, not every GPS point.

## 7. Correctness and resilience requirements

- Invalid coordinates, invalid radii, stale/future timestamps, inactive devices, and invalid tokens are rejected by existing ingestion validation.
- GPS jitter near a boundary can cause repeated transitions. Add a configurable hysteresis/debounce policy only after tests establish a sensible default; do not hide events with arbitrary delays.
- Out-of-order GPS points must not roll the device's current geofence state backward. Compare the incoming recorded timestamp with the last evaluated timestamp for that device/geofence pair.
- Event creation must be transactionally consistent with location ingestion.
- Query paths must be bounded and indexed; never load all historical locations to evaluate a fence.
- Tests must cover boundary calculations, enter/exit, repeat points, out-of-order points, inactive fences/devices, cross-company isolation, role permissions, and rollback on event-write failure.

## 8. Delivery sequence

1. Complete and verify Phase 1 CI.
2. Add Phase 2 migration and isolated PostgreSQL integration tests.
3. Add geofence CRUD and event-read APIs with role/tenant enforcement.
4. Integrate transition evaluation into the existing business telemetry transaction.
5. Add geofence/event UI to the existing business dashboard without replacing its current layout.
6. Run regression checks for individual-user tracking and the existing business dashboard.
7. Review staging adoption and migration procedure before any production rollout.

## 9. Release boundaries

This branch is a draft implementation branch stacked on Phase 1. It does not authorize merging PR #5 or #6, running production migrations, changing production configuration, or deploying. Both PRs remain reviewable until CI, schema adoption, and manual end-to-end tests are complete.
