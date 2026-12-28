#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_DIR="${APP_DIR:-$DEFAULT_APP_DIR}"

_OVERRIDE_PORT="${PORT:-}"
_OVERRIDE_CRON_SECRET="${CRON_SECRET:-}"

for env_file in "$APP_DIR/.env" "$APP_DIR/.env.local"; do
  if [ -f "$env_file" ]; then
    set -a
    # shellcheck disable=SC1090
    source "$env_file"
    set +a
  fi
done

PORT="${_OVERRIDE_PORT:-${PORT:-8000}}"
CRON_SECRET="${_OVERRIDE_CRON_SECRET:-${CRON_SECRET:-}}"
SYNC_URL="http://127.0.0.1:${PORT}/api/cron/sync-mining"

ts() {
  date -u +"%Y-%m-%dT%H:%M:%SZ"
}

echo "[$(ts)] Starting GeoAu mining cadastre sync: $SYNC_URL"

CURL_ARGS=(-fsS --max-time 180)
if [ -n "$CRON_SECRET" ]; then
  CURL_ARGS+=(-H "Authorization: Bearer ${CRON_SECRET}")
fi

RESPONSE="$(curl "${CURL_ARGS[@]}" "$SYNC_URL")"
echo "[$(ts)] Sync completed: $RESPONSE"
