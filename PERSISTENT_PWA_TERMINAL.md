# BobSave installable PWA and persistent terminal architecture

## PWA delivered in this change
- Installable manifest with standalone display mode and BobSave shortcuts.
- Install prompt on browsers that support `beforeinstallprompt`.
- iOS Safari instructions for Share → Add to Home Screen.
- Service worker registration and static asset caching.
- Offline fallback page.
- Dynamic bootstrap added to existing HTML responses so individual templates do not need to be rewritten.
- Authenticated pages, business pages, and API responses are explicitly excluded from service-worker caching.

## What PWA persistence means
The installed app remains on the device until the user uninstalls it. The service worker can provide offline access to its safe shell assets. Browser storage and service workers can still be evicted by the operating system, and a PWA cannot guarantee an always-running process on Android or iOS.

## Persistent terminal requirement (separate service)
A terminal that continues after the PWA closes must run outside the browser on an always-on host. Mobile and desktop PWAs should reconnect to that host over an authenticated TLS WebSocket. Terminal processes and output must be owned by the host service, not by a browser tab.

The current BobSave deployment notes describe a Flask process and Cloudflare Tunnel running on a Windows computer. The PWA itself cannot keep those Windows processes alive. A production terminal service therefore requires:
1. A dedicated Windows service (or always-on server) with automatic startup and restart.
2. A dedicated Cloudflare Tunnel hostname for the terminal gateway; do not expose a raw shell port.
3. Owner-only authorization, short-lived WebSocket tickets, origin checks, rate limits, audit logs, and per-session isolation.
4. Explicit command/session policy and process resource limits. Never expose an unauthenticated shell or accept arbitrary command execution through a normal BobSave API route.
5. Durable session metadata and output logs, plus reconnect support after mobile app closure.

This repository change does not expose a remote shell, create a privileged command-execution endpoint, change Cloudflare DNS/tunnel configuration, or claim that a terminal host is already running. Those steps require deployment configuration on the always-on host and must be tested before enabling remote terminal access.
