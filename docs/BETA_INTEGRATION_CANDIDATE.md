# BobSave beta integration candidate

## Scope
This branch starts from the completed business Phase 5 + beta PWA branch and selectively adds the persistent terminal service. It does not merge the older PWA branch wholesale, because its PWA initializer, service worker and manifest overlap with the newer beta PWA implementation.

## Terminal security
- The /terminal page requires a valid BobSave session and the administrator role.
- The configured terminal gateway URL must be HTTPS, contain no credentials/query/fragment, use only the default HTTPS port, and have no non-root path.
- The terminal runs separately in Docker, bound to loopback on the Windows host.
- Remote exposure requires a dedicated Cloudflare Tunnel hostname and a Cloudflare Access policy restricted to the owner, with MFA where available, plus ttyd credentials.
- The terminal container runs as an unprivileged user, has no Linux capabilities, a read-only root filesystem, resource limits, and only a named home volume plus its workspace mounted.
- Do not mount the Docker socket, host root, or BobSave application secrets.
- The PWA cannot keep the Windows host or shell alive during shutdown. Docker can restart the container after the host restarts; it cannot preserve an in-memory process through power loss.

## Integration notes
- The current beta PWA service worker and install experience remain the selected implementation.
- The terminal is deliberately not listed in the shared PWA manifest because it is restricted to administrators.
- No Cloudflare configuration, live service, production environment variable, database, or deployment is changed by this branch.
- Keep the terminal unavailable remotely until Cloudflare Access and the hostname are configured and tested.

## Verification required
- Run terminal container CI and Python syntax checks.
- Test /terminal as anonymous, normal user, and administrator: redirect, 403, and 200 respectively.
- Test gateway URL rejection for HTTP, credentials, custom ports, query strings, fragments, and non-root paths.
- Verify Cloudflare Access blocks non-owner identities and WebSocket connections work.


## Candidate CI result — 30 December 2026

The initial GitHub Actions checks passed on candidate commit `42f823d921e12a3f490808e7cddceebef652066d`:
- Business foundation checks: run 52643220095 — success.
- BobSave terminal checks: run 52643220144 — success.

The audit document `docs/BETA_READINESS_INTEGRATION_AND_UI_UX_AUDIT.md` records the wider integration graph, page inventory, security checks, beta gates and remaining manual verification.

Review PR #11 before merging. CI success is not production approval.


## Additional source-review findings — 30 December 2026

### Authentication integration requires explicit reconciliation
The candidate's business endpoints currently authenticate by reading Flask `session['user_id']`; the business workspace entry route redirects to `/signin`. The candidate source inspected in this pass did not expose an explicit Keycloak/OIDC callback, token-validation, or identity-mapping implementation. The owner has previously stated Keycloak was implemented, so this is not a claim that the deployed identity layer is absent; it is a requirement to identify where the Keycloak-to-Flask-session bridge lives and verify it end to end before beta. Do not add a second login implementation or bypass the existing identity provider.

### Invitation delivery
Invitation creation stores a SHA-256 token hash and returns a one-time invitation URL for the administrator to share. The code explicitly reports that email delivery is not configured. The invitation flow is therefore a manual-share beta workflow, not an email notification feature. Confirm this is acceptable for the beta and ensure the token is only shown once, expires, and cannot be reused after acceptance/revocation.


### Invitation hand-off refinements
- The unauthenticated business invitation route preserves the invitation URL through the sign-in redirect.
- The existing sign-up page already preserves a validated internal return path. The sign-in page now does the same, so an invited employee returns to the invitation after authenticating.
- The invitation token is removed from the browser address bar immediately after the authenticated business page loads, before the API hand-off. It remains single-use and is not persisted in browser storage.
- Email delivery is still not configured; the administrator must securely share the one-time link.

### Migration adoption
The migration documentation correctly warns that there is no baseline migration for existing BobSave databases and that the business foundation may have been created by the lazy schema initializer. The migration runner refuses to infer a baseline and checks existing schema/relationships. A separate staging adoption procedure is a release blocker for any database that already contains business data. Do not run the migration runner against production.

### CI whitespace correction
The business CI initially failed only at `git diff --check` because the audit document contained trailing spaces on the metadata lines. The SQL integration tests, Python compilation, PWA syntax checks and other preceding checks completed successfully in that run. The trailing spaces were removed; the latest candidate commit has new CI runs in progress. The terminal validation workflow passed on the same preceding candidate revision.


## PWA UX/security refinements

- The install prompt now remembers dismissal for the current browser session, avoiding repeated prompts on every page navigation. The explicit home-page install CTA can still reopen the instructions/prompt.
- Removed the persistent-terminal shortcut from the shared PWA manifest. The manifest is common to all customers, while `/terminal` is administrator-only; showing the shortcut to every installed customer would create a dead-end 403 experience. The terminal remains available through its protected URL to authorized administrators.

- Bumped the service-worker cache namespace to `bobsave-pwa-beta-v3` so this candidate does not reuse stale static assets from the prior beta cache namespace.

### Latest candidate source review
The current candidate CI passed on commit `710f68463e318bf608de9f8ae570ef28b55cfd62` (business foundation and terminal workflows). Two invitation-flow fixes were then committed: preserving the safe return path after sign-in and scrubbing invitation tokens from the address bar. The latest candidate commit `4bfd3accb59af33751da83325758f9b48e33a10c` passed both business foundation and terminal CI workflows (business run 52646082276; terminal run 52646073256). The business workflow now also checks the sign-in JavaScript syntax.

Keycloak remains an explicit beta gate. The candidate repository source does not contain an identifiable OIDC callback/token validation bridge; reconcile the deployed Keycloak configuration and the Flask session identity mapping before enabling business beta access. No replacement authentication flow has been added.

### Release status after invitation-flow follow-up
- Latest head: `4bfd3accb59af33751da83325758f9b48e33a10c`.
- Business foundation checks: PASS.
- Terminal checks: PASS.
- Pull request #11 remains draft, open, unmerged, and targeted at `main-clean`.
- Remaining non-CI gates: identify and verify the existing Keycloak-to-Flask session bridge; complete browser QA on desktop/mobile; test the migration adoption procedure against a disposable/staging copy; configure and verify Cloudflare Access before any remote terminal exposure.
- No production deployment, production migration, or merge has been performed.
