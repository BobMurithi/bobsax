#!/bin/sh
set -eu

: "${TTYD_USERNAME:?Set TTYD_USERNAME in terminal/.env}"
: "${TTYD_PASSWORD:?Run setup.ps1 to generate terminal/.env}"

if [ "${#TTYD_PASSWORD}" -lt 24 ]; then
  echo "TTYD_PASSWORD must be at least 24 characters." >&2
  exit 1
fi

# The tmux server owns the shell session. Disconnecting a browser client does
# not kill this session; a later client attaches to the same named session.
exec ttyd \
  --port 7681 \
  --interface 0.0.0.0 \
  --credential "${TTYD_USERNAME}:${TTYD_PASSWORD}" \
  --writable \
  tmux new-session -A -s bobsave -c /workspace
