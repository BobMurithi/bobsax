# BobSave persistent terminal (Windows host)

This is a separate, isolated terminal service. It does not modify BobSave's Flask routes, user accounts, business workspaces, billing, or tracking features.

## What persists

- Closing the browser/PWA disconnects the web terminal client but leaves the named tmux session running inside the container.
- Reopening the terminal attaches to the existing `bobsave` tmux session.
- The `terminal/workspace` directory is bind-mounted and persists on the Windows host.
- The terminal home directory is stored in a Docker named volume.
- Docker restarts the service after a container or Docker Desktop restart.

A full Windows shutdown or power loss stops running processes. Docker can restart the container after Windows and Docker Desktop start again, but an in-memory shell process cannot continue through a machine shutdown. This is a host-based service, not an independent cloud host.

## Requirements

- Windows 10/11
- Docker Desktop with Linux containers enabled
- PowerShell
- BobSave PWA already served over HTTPS for remote installation

## Start locally

From the repository root:

```powershell
cd terminal
.\setup.ps1
.\start.ps1
```

Open `http://127.0.0.1:7681`. Use the generated credential from `terminal/.env`. Keep that file private; it is ignored by Git.

The service is bound to loopback only. Do not change the port binding to `0.0.0.0` and do not create a public router port-forward.

## Connect through Cloudflare Tunnel

Use the existing Cloudflare Tunnel that runs on the Windows host. Add a dedicated hostname to its ingress rules, before the catch-all rule:

```yaml
- hostname: terminal.YOUR_DOMAIN
  service: http://localhost:7681
```

Replace `terminal.YOUR_DOMAIN` with a hostname in a DNS zone you control. Do not replace the existing BobSave ingress rules. Restart/reload cloudflared after validating the complete config.

Then create a Cloudflare Access self-hosted application for that exact hostname:
1. Require an explicit allow policy for your own sign-in email or identity group.
2. Enable MFA through your identity provider where available.
3. Keep the Access application in front of the tunnel hostname; do not create a bypass policy.
4. Keep the ttyd username/password as a second authentication layer.
5. Confirm WebSockets are allowed for the Access application.

Only after the hostname and Access policy are verified should the terminal URL be configured in BobSave as `BOBSAVE_TERMINAL_URL=https://terminal.YOUR_DOMAIN`.

## Security boundary

- The terminal runs as an unprivileged Linux user inside a container.
- Only `terminal/workspace` and the terminal home volume are mounted.
- The Docker socket, host root filesystem, and BobSave application secrets are not mounted.
- The service has no Linux capabilities, a read-only root filesystem, resource limits, and a loopback-only host port.
- The browser terminal has writable shell access inside this container. Treat access as privileged to the files and network resources available to that container.
- Both Cloudflare Access and ttyd credentials are required for remote access.
- Never commit `terminal/.env`, publish its password, or expose port 7681 directly to the internet.

## Useful commands

```powershell
docker compose --env-file .env -f compose.yaml ps
docker compose --env-file .env -f compose.yaml logs -f terminal
docker compose --env-file .env -f compose.yaml exec terminal tmux list-sessions
```

To stop the service, run `.\stop.ps1` from this directory. The named volume and workspace are preserved, but active processes end when the container stops.

## Current integration status

This repository adds the container and setup scripts plus an authenticated BobSave /terminal landing page and PWA shortcut. The landing page opens the terminal on a separate origin only when BOBSAVE_TERMINAL_URL is configured. It does not modify Cloudflare configuration, create an Access application, or expose the terminal to the internet. Those steps require the actual Cloudflare account/hostname and a deliberate deployment test. The terminal must remain unreachable remotely until the Access policy is in place.
