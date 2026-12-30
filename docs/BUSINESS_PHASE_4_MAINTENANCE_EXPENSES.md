# BobSave For Business — Phase 4 Maintenance, Inspections & Expenses

**Status:** Implementation baseline
**Branch:** `feature/business-maintenance-phase-4`
**Base:** `feature/business-dispatch-phase-3`
**Relationship:** Stacked on draft PR #7 and earlier business phases.

## 1. Objective

Add vehicle lifecycle records that fleet operators can maintain alongside the existing vehicle, driver, dispatch, and GPS features. This phase introduces service history, inspections, fuel logs, and operating expenses without changing the existing individual-user subscription or payment systems.

## 2. Maintenance records

A maintenance record belongs to one business vehicle and captures:

- Service category (scheduled service, repair, tyres, battery, inspection follow-up, other).
- Description and service provider.
- Service date and optional next-due date.
- Optional odometer reading and next-due odometer.
- Cost, ISO 4217 currency code, and reference number.
- Created by and timestamps.

Due/overdue indicators are calculated from next-due date and odometer. Do not send automatic reminders until a verified scheduler and notification provider exist.

## 3. Vehicle inspections

A driver or authorized fleet user can record a vehicle inspection:

- Vehicle and optional linked driver.
- Inspection time, odometer, overall result (pass/fail).
- Checklist JSON with bounded size and validated shape.
- Notes and follow-up requirement.
- Creator and timestamps.

Failed inspections should create a visible follow-up flag; they must not automatically change vehicle status or block dispatch until a manager reviews and applies a status change.

## 4. Fuel and operating expenses

Use one consistent expense ledger rather than separate incompatible accounting tables.

Expense categories:
- Fuel
- Tolls/parking
- Repairs/maintenance
- Insurance/licensing
- Cleaning
- Other

Fields include vehicle, optional driver, category, transaction date, vendor, amount, ISO currency code, reference, notes, and optional fuel-specific litres/unit price/odometer fields.

Rules:
- Amount must be positive and bounded.
- Currency is required and stored per transaction; do not silently convert currencies or assume KSh.
- Fuel litres and unit price are required together for fuel entries; total amount remains the authoritative recorded cost.
- Receipt upload/storage is deferred until an approved object-storage workflow is located.
- This is an operational expense ledger, not an accounting/tax invoice system.

## 5. Authorization and privacy

- Owners, administrators, and fleet managers can create and review all vehicle lifecycle records. Records are append-only in this phase; corrections are recorded as a new entry rather than rewriting history.
- Employees may create inspections and fuel/expense records only for vehicles currently assigned to their linked driver profile.
- Viewers can read summaries but cannot create or edit.
- Every query and mutation is constrained by business ID.
- Licence details and unrelated customer contact information must not appear in maintenance/expense responses.
- Audit all create/update actions.

## 6. Data integrity

- Use ordered PostgreSQL migrations.
- Composite foreign keys must constrain vehicle and driver references to the same business.
- Preserve historical service, inspection, and expense rows.
- Avoid deleting vehicle history when a vehicle is deactivated.
- Index by business, vehicle, and date.
- Use decimal/numeric columns for money; never floating-point.
- Validate currency codes as uppercase three-letter ISO-style values (no exchange-rate lookup in this phase).
- Validate odometer values as nonnegative and prevent invalid date ranges.

## 7. Dashboard

Extend the existing business workspace with:
- Maintenance history and next-service due indicators.
- Inspection form and failed-inspection follow-up list.
- Fuel/expense entry and filtered ledger.
- Vehicle-specific lifecycle history.

Do not replace dispatch, GPS, geofence, overspeed, invitations, team, or fleet sections.

## 8. Deferred

- Automated service reminders and expense anomaly alerts.
- Accounting integrations, tax calculations, invoices, and payment collection.
- Receipt/photo uploads.
- Parts inventory and workshop procurement.
- Predictive maintenance/AI recommendations.
- Odometer reconciliation from external telematics unless a verified source exists.

## 9. Release boundaries

All changes remain in this stacked draft branch and use disposable PostgreSQL integration tests. No production migration, deployment, merge, payment changes, or destructive operation is authorized.
