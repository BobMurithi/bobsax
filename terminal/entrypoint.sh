#!/bin/sh
set -eu

: "${TTYD_USERNAME:?Set TTYD_USERNAME in terminal/.env}"
: "${TTYD_PASSWORD:?Run setup.ps1 to generate terminal/.env}"

if [ "${#TTYD_PASSWORD}" -lt 24 ]; then
  echo "TTYD_PASSWORD must be at least 24 characters." >&2
  exit 1
fi

# Start the named session before ttyd accepts browser connections. The tmux
# server owns the shell session, independently of the browser WebSocket.
tmux has-session -t bobsave 2>/dev/null || tmux new-session -d -s bobsave -c /workspace

exec ttyd \
  --port 7681 \
  --interface 0.0.0.0 \
  --credential "${TTYD_USERNAME}:${TTYD_PASSWORD}" \
  --writable \
  tmux attach-session -t bobsave
