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
- The terminal shortcut is added to the existing beta manifest.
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
