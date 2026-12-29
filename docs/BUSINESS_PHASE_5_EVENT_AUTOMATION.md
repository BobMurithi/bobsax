# BobSave For Business — Phase 5 Event Automation & In-App Notifications

**Status:** Implementation baseline
**Branch:** `feature/business-automation-phase-5`
**Base:** `feature/business-maintenance-phase-4`
**Relationship:** Stacked on draft PR #8 and the earlier business phases.

## 1. Objective

Connect existing operational events to configurable, auditable in-app notifications. Reuse the event records already created by GPS/geofencing, overspeed, dispatch, inspections, and maintenance. This phase creates a reliable internal event-to-notification path without introducing a second messaging provider.

## 2. Initial event triggers

- `geofence.entered` and `geofence.exited`
- `tracking.overspeed`
- `job.assigned`
- `job.status_changed`
- `vehicle.inspection_failed`

Notifications are generated in the same database transaction as the source event wherever possible. Use a stable source key and unique constraint to prevent duplicate notifications on retries.

## 3. Notification delivery

Phase 5 delivers in the BobSave business workspace only:
- A notification inbox with unread count.
- Read/unread state per business member.
- Links/references to the source job, vehicle, geofence, or inspection.
- Bounded pagination and tenant/member isolation.

Do not send SMS, WhatsApp, email, push notifications, or external webhooks in this phase. Those require an approved provider, consent/preferences, retry policy, and delivery audit.

## 4. Configurable rules

Managers can enable/disable supported trigger rules and select recipient roles. Defaults notify owners, administrators, and fleet managers. Job assignment may additionally notify the linked employee account for the assigned driver.

Rules are limited to in-app notifications. Do not allow arbitrary SQL, shell commands, user-supplied URLs, or executable expressions as actions.

## 5. Security and resilience

- Every rule and notification is scoped to a business.
- Members can read/mark read only their own notifications.
- Owners/administrators/fleet managers manage rules.
- Use stable idempotency keys.
- Bound notification title/body lengths and event payload size.
- Do not include licence data, secrets, or unnecessary precise GPS coordinates in notification text.
- Source events remain authoritative; notifications are a derived inbox projection.
- A notification insert failure must roll back the source event transaction rather than silently lose an alert.

## 6. Deferred

- SMS, WhatsApp, email, web push, and third-party integrations.
- Scheduled maintenance reminders and offline-device alerts until a verified scheduler exists.
- AI natural-language command execution.
- Arbitrary user-defined automation graphs or code execution.
- External webhook delivery and retry queues.

## 7. Dashboard

Add an in-app notification inbox and rule controls to the existing business workspace. Preserve the fleet, GPS, geofence, overspeed, dispatch, maintenance, inspections, expenses, members, and invitations sections.

## 8. Release boundaries

Use the existing Flask/PostgreSQL stack and disposable integration database. No production migration, deployment, merge, external messaging, or payment changes are authorized.
