# BobSave.co.ke Beta Readiness, Integration and UI/UX Audit

**Status:** Audit plan and initial repository inventory
**Prepared:** 30 December 2026
**Repository:** https://github.com/BobMurithi/bobsax
**Audit mode:** Read-only. This document does not authorize code changes, merges, production migrations, or deployment.

## 1. Purpose and preservation rules

Establish whether the current BobSave.co.ke work can be safely integrated into a coherent beta, and identify the product, functional, security, accessibility, and usability work required before release.

This is an additive upgrade to the existing BobSave product. Preserve the existing individual-user experience, device tracking, GPS, authentication, subscriptions, billing, and workflows. For Business is an additional area, not a replacement. Fleetbase is an architectural reference only, not a runtime dependency. The native Android companion app is deferred; the installable PWA is the interim beta app.

The audit is read-only initially. Do not merge, deploy, run production migrations, change live configuration, or delete data. Treat Keycloak as implemented according to the owner's update, but verify its complete login/callback/session flow and deployment before calling it production-ready. Distinguish CI/source inspection from staging and live end-to-end verification.

## 2. Initial PR inventory (GitHub snapshot: 30 December 2026)

All PRs below were observed open, draft, and unmerged at the time of inspection.

| PR | Scope | Base branch | Head branch |
|---|---|---|---|
| #1 | For Business foundation | main-clean | feature/business-foundation |
| #2 | PWA foundation | feature/business-foundation | feature/persistent-bobsave-pwa |
| #3 | Persistent terminal | feature/persistent-bobsave-pwa | feature/bobsave-persistent-terminal |
| #4 | Not identified in current PR inventory | — | — |
| #5 | Business operations foundation | feature/business-foundation | feature/business-operations-phase-1 |
| #6 | GPS and geofencing | feature/business-operations-phase-1 | feature/business-gps-phase-2 |
| #7 | Dispatch/jobs | feature/business-gps-phase-2 | feature/business-dispatch-phase-3 |
| #8 | Maintenance and expenses | feature/business-dispatch-phase-3 | feature/business-maintenance-phase-4 |
| #9 | Event automation and notifications | feature/business-maintenance-phase-4 | feature/business-automation-phase-5 |
| #10 | Beta PWA installation | feature/business-automation-phase-5 | feature/pwa-beta-phase-6 |

### Branch/integration finding

These PRs are not one simple linear stack. PR #1 is the foundation. PRs #2 and #5 branch separately from it. PR #3 is stacked on PR #2. PRs #6–#9 are stacked sequentially on PR #5. PR #10 is stacked on PR #9, not on PR #3.

Therefore, PR #10 contains the later beta-PWA changes on the business branch, while the earlier PWA/terminal work is on a separate branch line. The integration audit must compare the PWA files, route changes, manifest, service-worker scope/caching, and terminal dependencies before recommending a merge order. Do not assume PR #10 already includes PR #2 or #3.

### Initial overlapping files

- PR #2 and PR #10 both modify `manifest.json`, `Where/pwa-init.js`, and `Where/service-worker.js`.
- PR #1 and PR #5–#9 both touch the business workspace and application/backend routes.
- PR #3 also changes `app.py` and `manifest.json`, and adds a `terminal/` service.
- PR #10 updates existing individual-user pages as well as the business page; these edits need regression review.

### CI snapshot

The GitHub Actions run list showed successful completed runs for PR #10 head `90e8168aa8d94743c097a256f23b9a644b3396e3` (run 52640939509) and PR #9 head `c3699b5290a363e98932ad054cb2d8914626d40f` (runs 52638201015 and 52638030087). Earlier runs on evolving branches include failures. Verify the latest commit and required checks for every PR and for the final integration candidate. A green CI run does not prove production deployment, live migration safety, real telemetry, or end-to-end usability.

## 3. Page-by-page audit inventory

This is a preliminary inventory from the route definitions and HTML files. Discover all additional routes, templates, and dynamically rendered pages before declaring the inventory complete.

### Public and acquisition
| Page / route | Audit focus | Status |
|---|---|---|
| Home — `/` | Value proposition, feature clarity, pricing, CTA hierarchy, install messaging, responsive layout, navigation | Pending |
| Terms — `/terms` | Readability, legal links, consent, mobile typography | Pending |
| Safeguard — `/safeguard` | Purpose, onboarding, validation, route consistency | Pending |
| IMEI lookup — `/imei-lookup` | Input validation, pricing/credits, checkout, errors and success states | Pending |

### Authentication and account
| Page / route | Audit focus | Status |
|---|---|---|
| Sign in — `/signin`, `/login` | Canonical route, Keycloak/provider flow, errors, session persistence, redirects, accessibility | Pending |
| Sign up — `/signup`, `/signUp` | Duplicate route consistency, validation, terms acceptance, account creation | Pending |
| Profile — `/profile` | Profile updates, identity, image, subscription, account security | Pending |

### Individual-user workspace
| Page / route | Audit focus | Status |
|---|---|---|
| User dashboard — `/user` | Device overview, location, GPS permission, loading/empty/error states, navigation | Pending |
| Devices — `/devices` | Add/edit/delete, map, status, lookup credits, responsive tables, confirmations | Pending |
| Activity — `/activity` | Activity/location history, account summary, empty states | Pending |
| Billing — `/billing` | Plans, currency, checkout, payment verification, subscription state | Pending |

### Administration
| Page / route | Audit focus | Status |
|---|---|---|
| Admin — `/admin`, `/dashboard/admin` | Role enforcement, user/device management, content editing, service requests, auditability | Pending |

### For Business
| Page / module | Audit focus | Status |
|---|---|---|
| Business sign-in / entry | Actual route mapping, Keycloak, redirect and session behaviour | Pending |
| Business workspace | Company creation, business selector, separation from personal account | Pending |
| Employee invitations | Invite lifecycle, expiry, acceptance, duplicate/revoked invites | Pending |
| Fleet and vehicles | CRUD, statuses, validation, empty states, tenant boundaries | Pending |
| Business devices | Credential issue, assignment, revocation/rotation, last-seen freshness | Pending |
| Drivers and assignments | Driver details, sensitive licence visibility, history and conflicts | Pending |
| Live fleet map/history | Freshness, stale/offline states, map usability, polling, permissions | Pending |
| Geofences/tracking events | Create/edit/disable, transitions, duplicate suppression, map feedback | Pending |
| Overspeed rules | Units, thresholds, cooldown, state and feedback | Pending |
| Dispatch jobs | Create, assign, lifecycle, scheduling, history and validation | Pending |
| Maintenance/inspections | Due/overdue, failed-inspection follow-up, history and permissions | Pending |
| Expenses/fuel | Currency, validation, calculations, reporting and audit trail | Pending |
| Notifications/automation | Recipient roles, read states, duplicate prevention, rule controls | Pending |
| Business activity | Actor, action, timestamp, details, filtering and permissions | Pending |

The business workspace currently combines many operational modules on one large page. Assess whether navigation anchors, tabs, progressive disclosure, or dedicated sub-pages would improve usability. Do not split or redesign it until a proposal is reviewed.

### PWA and developer tooling
| Feature | Audit focus | Status |
|---|---|---|
| PWA installation | Browser support, install prompt, iOS instructions, icons, manifest, beta wording | Pending |
| Offline experience | Offline fallback, no private API/account caching, stale asset handling | Pending |
| Service worker | Scope, update lifecycle, cache versioning, cleanup and rollback | Pending |
| Persistent terminal | Authentication, isolation, lifecycle, network exposure, resource limits, persistence and secrets | Pending |

## 4. UI/UX review criteria

Inspect every page at representative desktop, tablet, and mobile widths. Capture screenshots or annotated examples where browser inspection is available. Score each criterion **Pass**, **Needs improvement**, **Blocker**, or **Not applicable**:

1. Information architecture: purpose, labels, navigation, hierarchy and back paths.
2. Visual consistency: typography, spacing, colours, controls, icons, cards, tables and branding.
3. Responsive behaviour: overflow, clipped controls, unusable tables and inaccessible menus.
4. Accessibility: semantic headings, labels, keyboard operation, visible focus, contrast, alt text and announced errors/status.
5. Forms: required fields, input types, constraints, validation, error recovery and duplicate-submit prevention.
6. System feedback: loading, empty, success, failure, offline, stale-data and permission-denied states.
7. User journeys: clear next steps, no dead ends or unexpected redirects.
8. Trust and safety: destructive-action confirmation, privacy, location consent and clear tracking state.
9. Performance: large scripts, map loading, image weight, polling and third-party dependencies.
10. Content quality: clear language, consistent naming, accurate pricing and no misleading store badges.

For every issue record the page/route, evidence, severity (Blocker/High/Medium/Low), user impact, recommended change, regression risk, and acceptance criteria.

## 5. Integration, backend and security audit

### Branch/code integration
- Verify every PR base/head SHA and mergeability.
- Compare overlapping files across PRs.
- Establish how PR #2/#3 and PR #5–#10 can be combined without dropping functionality.
- Review route collisions, template resolution, static paths, imports and configuration.
- Identify duplicate/conflicting PWA registration, manifests, service workers and cache policies.
- Verify terminal is optional and core BobSave works if it is unavailable.

### Database/migrations
- Review migration numbering, dependencies, locking, ledger, idempotency, preflight and recovery.
- Confirm additive compatibility with existing production records.
- Check indexes, foreign keys, tenant scoping and deletion behaviour.
- Never run migrations against production during this audit.

### Authentication/authorization
- Verify Keycloak login/logout/callback lifecycle, session cookies, CSRF, token handling and expiry.
- Check role and tenant enforcement on every business endpoint, not just UI controls.
- Test isolation between individual accounts and between business tenants.
- Review invitation expiry, acceptance, revocation and role escalation.
- Verify admin-only routes and sensitive driver/licence fields.

### GPS/device telemetry
- Verify existing individual-device tracking remains unchanged.
- Review business device credential issuance, storage, scope, rotation and revocation.
- Check telemetry authentication, validation, replay/duplicate handling and rate limits.
- Confirm freshness and offline/stale states are visible.
- Distinguish compatible hardware trackers from phone/PWA reporting.
- Do not promise continuous background GPS from a suspended PWA. Native Android/iOS tracking remains outside this beta.

### Payments/notifications
- Review plan and currency consistency, checkout, callbacks/webhooks, signatures and payment verification.
- Ensure entitlements are not granted from a client-side success page alone.
- Confirm individual/business billing boundaries.
- Current notifications are described as in-app only unless an external provider integration is independently verified.

### Terminal
- Confirm no public unauthenticated terminal route.
- Review container isolation, commands, mounts, network access, resource limits and cleanup.
- Check secrets and logs for credential/PII exposure.
- Confirm terminal is not required for normal BobSave operation.

## 6. Beta acceptance gates

- [ ] One reviewed integration candidate contains the intended features.
- [ ] Required CI passes on the exact candidate commit.
- [ ] Individual registration, login, dashboard, device tracking, activity and billing pass regression tests.
- [ ] Business creation, invitations, roles, fleet, GPS, dispatch, maintenance and notifications pass end-to-end tests.
- [ ] Tenant isolation and role enforcement tested with multiple users and businesses.
- [ ] Migration plan reviewed against a staging copy of the existing schema/data.
- [ ] PWA installs on supported Android and desktop browsers; iOS instructions are accurate.
- [ ] Service worker does not cache private API responses or authenticated pages.
- [ ] Terminal security review completed before beta exposure.
- [ ] Desktop/mobile visual review completed for critical pages.
- [ ] Loading, error, empty, offline and permission-denied states are usable.
- [ ] Backup, rollback and deployment procedures documented.
- [ ] Owner-led beta testing completed before public release.

## 7. Deliverables

1. PR integration matrix: branch graph, dependencies, overlapping files, CI and merge recommendation.
2. Complete page inventory and review status.
3. Page-by-page UI/UX findings with evidence, severity and recommendations.
4. Security/data findings covering authentication, authorization, tenant isolation, migrations, telemetry and terminal.
5. Prioritized beta blocker register.
6. Proposed page redesign examples before implementation.
7. Release checklist covering staging, regression, deployment and rollback.

## 8. Recommended execution order

1. Complete PR/branch dependency and integration audit.
2. Review backend, migrations, authentication, authorization and security.
3. Review individual-user pages page by page.
4. Review For Business modules page by page.
5. Review PWA and terminal.
6. Inspect desktop/mobile browser rendering and capture evidence.
7. Publish prioritized findings and proposed page designs.
8. Obtain approval for implementation scope.
9. Implement fixes on reviewed branches, run regression/staging tests, then seek explicit approval before merge or deployment.

## 9. Initial findings and open questions

- PRs #1–#3 and #5–#10 were observed as draft and unmerged.
- No PR #4 was identified in the inventory; check its history/status.
- PR #2 and #10 both modify PWA assets/service-worker files.
- PR #3 is based on the PWA branch, while PR #10 is based on the Phase 5 business branch.
- PR #10 changes existing individual-user pages and requires regression review.
- The business workspace is a large multi-module page and needs dedicated navigation/usability review.
- Source inspection is not live browser inspection.
- The page inventory is preliminary; discover all remaining routes/templates.
- The deployed environment, production DB state and real telemetry need separate verification.

**Current conclusion:** BobSave has substantial implemented work, but the beta readiness audit is not complete. The immediate risk is integrating separately developed branches and proving that the combined product works without regressing the existing individual-user experience.


## 11. Integration candidate update — 30 December 2026

A separate integration candidate has now been created for review:

- Branch: `beta/integration-candidate`
- Draft pull request: [#11 — Beta integration candidate](https://github.com/BobMurithi/bobsax/pull/11)
- Base: `main-clean`
- Candidate head: `42f823d921e12a3f490808e7cddceebef652066d`
- Candidate PR state: open, draft, unmerged; GitHub reported mergeable with an unstable status at the time of inspection.
- CI: both candidate workflows completed successfully on the exact head SHA:
  - Business foundation checks: run 52643220095 — success.
  - BobSave terminal checks: run 52643220144 — success.

### Integration decisions

- The candidate includes the Phase 1–5 business branch and Phase 6 beta PWA changes.
- The newer beta PWA initializer, service worker, and manifest were retained. The older PR #2 PWA implementation was not merged wholesale because it overlaps the newer implementation.
- The persistent terminal service files from PR #3 were selectively integrated into the candidate. This does not merge PR #3's full branch history.
- The `/terminal` entry route now requires an authenticated administrator, rather than any signed-in account.
- The configured terminal gateway URL is accepted only when it is HTTPS, has no embedded credentials, uses the default HTTPS port, and has no query, fragment, or non-root path.
- The terminal is a PWA shortcut and separate service. It is not remotely exposed by this code change; Cloudflare Tunnel and owner-only Access policy configuration remain deployment tasks.
- The candidate CI validates the Docker terminal build and Compose configuration, Python compilation, business integration tests, PWA manifest/JavaScript, terminal access-control source invariants, and whitespace.

### Remaining gates

A successful CI run does not complete the page-by-page UI/UX audit, browser testing, staging migration review, production configuration review, Cloudflare Access setup, or real-device telemetry validation. PR #11 remains draft and must not be merged or deployed until these are reviewed.

## 12. Source cross-check — current candidate head 74307e8 (30 December 2026)

This section supersedes the earlier candidate SHA and CI snapshot in Section 11.

### Verified repository and CI state

- Candidate head: `74307e8fb998d0502edaa4c46e86e52f3320e372`.
- PR #11 remains open, draft, unmerged, and targets `main-clean`.
- Business foundation checks: run 52646231176 — completed successfully on this exact head.
- Terminal checks: run 52646225566 — completed successfully on this exact head.
- The candidate contains the business phases, beta PWA, and selectively integrated terminal. No Keycloak/OIDC source file or OIDC callback/token-validation implementation was found in the candidate tree.
- The branch has no protection rule requiring status checks. CI is passing, but GitHub branch protection is not enforcing it.

### Authentication finding — release blocker

The candidate's current Flask login route still accepts email/password at `POST /api/login`, verifies a password against the BobSave `users` table, and writes `user_id`, `email`, and `is_admin` into the Flask session. The sign-in page still posts directly to that endpoint. The source tree does not contain an identifiable Keycloak OIDC authorization redirect, callback, state/nonce validation, ID-token signature/issuer/audience validation, logout flow, or Keycloak-to-local-user/session mapping.

This does **not** prove that no Keycloak service or external configuration exists. It means the claimed Keycloak integration is not verifiable from this candidate repository. Do not replace the existing login or introduce a second identity flow on assumption. Before beta, locate the actual Keycloak integration boundary and document/test how it establishes the Flask session and maps the Keycloak subject to a BobSave user. Until then, treat Keycloak integration as an unresolved release blocker.

### CSRF/session finding — high priority

- `WTF_CSRF_ENABLED=True` and `WTF_CSRF_TIME_LIMIT` are configured, but the app does not initialize Flask-WTF's `CSRFProtect` or issue/validate CSRF tokens. Those configuration values alone do not activate CSRF protection.
- Business and business-operations mutating endpoints implement an Origin/host comparison, and the session cookie is configured `SameSite=Lax`; these are useful mitigations but are not a complete, consistently applied CSRF-token strategy for the whole application.
- The legacy `/api/login` flow remains password-based and the candidate does not establish an OIDC session.
- Do not enable global CSRF enforcement as a quick patch: first inventory all existing mutating routes and wire token issuance/validation into existing forms and fetch calls without breaking individual-user flows.

### Tenant and invitation source review

- Business and business-operations endpoints use active business membership checks, and the integration suite includes cross-business driver/vehicle/assignment denial tests, viewer role restrictions, and employee job-scope tests.
- This is positive source/test evidence, not a substitute for staging tests using separate real accounts and businesses. Extend coverage to every resource family and test IDOR attempts against read, update, delete, export, and device-credential endpoints.
- Invitation tokens are stored as SHA-256 hashes, expire after seven days, are checked against the signed-in account email, and are marked accepted under a row lock. Revocation and one-time acceptance are implemented. Email delivery is not configured; the current beta hand-off is manual link sharing.
- The invite token is removed from the browser address bar when the business page loads. Continue to avoid storing it in localStorage/sessionStorage and verify browser history/referrer behaviour in staging.

### UI/UX and regression status

- Source inventory confirms the business workspace remains a single long multi-module page. A navigation/IA redesign proposal is still required before changing its layout.
- Existing individual-user pages are present in the candidate and have limited source-level changes, but there has been no browser/device visual inspection. Do not mark the page-by-page UI/UX audit complete.
- CI syntax and integration checks do not prove responsive layout, accessibility, real PWA installation, GPS behaviour, or regression-free user journeys.

### Next actions

1. Locate and verify the real Keycloak-to-Flask session bridge without replacing the current identity system.
2. Design a compatible, application-wide CSRF implementation and add route-level tests before enabling it.
3. Complete endpoint-by-endpoint tenant/role review and staging tests with multiple businesses and roles.
4. Perform desktop/mobile browser QA and publish proposed page redesigns before visual changes.
5. Keep PR #11 draft and unmerged until these gates, migration adoption, backup/rollback, and staging validation are complete.
