# BobSave For Business — Phase 3 Dispatch & Job Management

**Status:** Implementation baseline
**Branch:** `feature/business-dispatch-phase-3`
**Base:** `feature/business-gps-phase-2`
**Relationship:** Stacked on draft PR #6 and Phase 1 PR #5. Keep all PRs draft until the complete stack is reviewed.

## 1. Objective

Add a practical dispatch workflow to BobSave For Business: create service/delivery jobs, schedule them, assign an existing business driver and vehicle, track assignment history, and record controlled job-status transitions. Reuse the Phase 1 driver/vehicle model and Phase 2 GPS/event pipeline.

The repository audit found no existing business job, dispatch, work-order, or assignment module. The existing individual-user service-request and lookup flows are separate and must not be repurposed as fleet dispatch.

## 2. Job lifecycle

Initial status model:

- `draft`: created but not ready for dispatch.
- `scheduled`: job details and planned time confirmed.
- `assigned`: an active driver/vehicle assignment exists.
- `accepted`: assigned driver (when linked to a business member) confirms receipt.
- `in_progress`: work has started.
- `completed`: work completed.
- `cancelled`: job cancelled with a recorded reason.

Allowed transitions must be explicit and audited. A job cannot enter `assigned` without a valid active driver and vehicle assignment. A completed or cancelled job is terminal; reopening requires a separately audited manager action in a later release.

## 3. Job record

Each job is scoped to a business and contains:

- Company-unique job reference.
- Title and optional work description.
- Customer/contact name and phone (optional).
- Pickup and destination addresses.
- Optional pickup/destination coordinates.
- Scheduled start/end timestamps (timezone-aware).
- Priority: low, normal, high, urgent.
- Status and creator/timestamps.

Do not add invoicing, payment collection, customer accounts, or stock management to this phase.

## 4. Assignment model

Use a separate assignment-history table rather than overwriting driver/vehicle IDs on the job.

- One active assignment per job.
- A driver or vehicle may not hold two overlapping active assignments.
- Assignment references must belong to the same business.
- Preserve ended assignments and who assigned them.
- Driver profiles without a BobSave login remain assignable by dispatch managers.
- Where a driver is linked to a business member, that member can view and accept only their own assigned jobs.

## 5. Authorization

- Owners, administrators, and fleet managers can create, edit, schedule, assign, cancel, and reassign jobs.
- Active employees can read jobs assigned to their linked driver profile and update only the permitted driver-side transitions.
- Viewers can read company job summaries but cannot mutate jobs.
- Every route is scoped to the active business membership; cross-business IDs must fail closed.
- Do not expose private customer contact details to unrelated business members.

## 6. GPS integration

- Reuse the existing business device/vehicle link and Phase 2 tracking events.
- Job detail may display the assigned vehicle's latest business-device location using the existing company-scoped location API.
- Geofence/overspeed events remain separate immutable tracking events; do not duplicate GPS points into job tables.
- Route distance/ETA may be shown as an advisory estimate using the existing route service, but must not be represented as live traffic or guaranteed ETA.
- Do not claim a driver PWA can report continuously while the browser is suspended.

## 7. Audit and data integrity

- Every create, edit, assignment, reassignment, acceptance, status transition, and cancellation produces an immutable job event.
- Job, driver, vehicle, assignment, and event relationships are constrained by business ID.
- Assignment and status changes occur in a transaction.
- Prevent invalid status transitions server-side.
- Preserve customer and job history when an assignment ends.
- Index job lists by business/status/scheduled time and events by business/job/time.

## 8. UI scope

Extend the existing business workspace with:
- Job creation form.
- Filterable job list (status and scheduled window).
- Job detail and event timeline.
- Assign/reassign driver and vehicle.
- Driver-side assigned-jobs view and accept/start/complete actions where the driver is linked to an employee account.

Do not replace the existing business dashboard, invitations, fleet, GPS map, geofence, overspeed, or activity sections.

## 9. Deferred

- Route optimization and multi-stop sequencing.
- Automatic dispatch/driver selection.
- Customer-facing tracking links.
- Proof-of-delivery photo/signature workflows.
- Billing, invoicing, fuel, maintenance, and inventory.
- Push/SMS/WhatsApp notification delivery until an existing delivery provider and opt-in policy are confirmed.
- Offline/background driver GPS guarantees.

## 10. Release boundaries

This branch is a draft implementation branch stacked on Phase 2. It does not authorize merge, deployment, production migration, or changes to the live database. Use disposable PostgreSQL integration tests and review the migration against a staging schema before any rollout.
