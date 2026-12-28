#!/usr/bin/env bash
set -euo pipefail

export PATH="$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_DIR="${APP_DIR:-$DEFAULT_APP_DIR}"
BRANCH="${DEPLOY_BRANCH:-main}"
PYTHON_BIN="${PYTHON_BIN:-/usr/bin/python3.12}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8000/api/health}"
MAX_ATTEMPTS="${HEALTH_MAX_ATTEMPTS:-15}"
RETRY_DELAY="${HEALTH_RETRY_DELAY:-2}"

echo "==> Deploying GeoAu in: $APP_DIR"
cd "$APP_DIR"

for cmd in git curl; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: Required command '$cmd' is not installed or not in PATH." >&2
    exit 1
  fi
done

if ! command -v uv >/dev/null 2>&1; then
  echo "==> Installing uv in user space (~/.local/bin)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "ERROR: 'uv' could not be found in PATH after installation." >&2
  exit 1
fi

if [ ! -f ".env" ] && [ ! -f ".env.local" ]; then
  echo "WARNING: Neither .env nor .env.local found in $APP_DIR. Ensure environment variables are configured." >&2
fi

echo "==> Pulling latest changes from origin/$BRANCH..."
git pull --ff-only origin "$BRANCH"

if [ ! -d ".venv" ]; then
  echo "==> Creating virtual environment (.venv) with $PYTHON_BIN..."
  uv venv --python "$PYTHON_BIN" .venv
fi

echo "==> Installing Python dependencies from requirements.txt..."
uv pip install --python .venv/bin/python -r requirements.txt

echo "==> Ensuring executable permissions on deployment scripts..."
chmod +x scripts/geoau-service.sh scripts/cron-sync-mining.sh scripts/deploy-vps.sh

echo "==> Restarting GeoAu service..."
bash scripts/geoau-service.sh restart

echo "==> Running local health smoke test at $HEALTH_URL..."
attempt=1
while [ "$attempt" -le "$MAX_ATTEMPTS" ]; do
  if response="$(curl -fsS --max-time 5 "$HEALTH_URL" 2>/dev/null)"; then
    if printf '%s' "$response" | .venv/bin/python -c 'import json,sys; d=json.load(sys.stdin); assert d.get("status")=="online" and d.get("system")=="GeoAu", f"Unexpected payload: {d}"' >/dev/null 2>&1; then
      echo "==> Health smoke test passed (attempt $attempt/$MAX_ATTEMPTS):"
      echo "$response"
      exit 0
    fi
    echo "    Attempt $attempt/$MAX_ATTEMPTS returned unexpected payload: $response"
  else
    echo "    Attempt $attempt/$MAX_ATTEMPTS failed; retrying in ${RETRY_DELAY}s..."
  fi
  sleep "$RETRY_DELAY"
  attempt=$((attempt + 1))
done

echo "ERROR: Health smoke test failed after $MAX_ATTEMPTS attempts at $HEALTH_URL" >&2
echo "Inspect logs with: tail -n 50 ~/logs/geoau-app.log" >&2
exit 1
