#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_DIR="${APP_DIR:-$DEFAULT_APP_DIR}"
VENV_DIR="$APP_DIR/.venv"
PID_FILE="$HOME/tmp/geoau.pid"
LOCK_FILE="$HOME/tmp/geoau.lock"
LOG_FILE="$HOME/logs/geoau-app.log"
MAX_LOG_BYTES=$((20 * 1024 * 1024))
HEALTH_MAX_ATTEMPTS="${HEALTH_MAX_ATTEMPTS:-20}"
HEALTH_RETRY_DELAY="${HEALTH_RETRY_DELAY:-1}"

_OVERRIDE_HOST="${HOST:-}"
_OVERRIDE_PORT="${PORT:-}"

mkdir -p "$HOME/tmp" "$HOME/logs"

load_env_files() {
  local env_file
  for env_file in "$APP_DIR/.env" "$APP_DIR/.env.local"; do
    if [ -f "$env_file" ]; then
      set -a
      # shellcheck disable=SC1090
      source "$env_file"
      set +a
    fi
  done
  HOST="${_OVERRIDE_HOST:-${HOST:-127.0.0.1}}"
  PORT="${_OVERRIDE_PORT:-${PORT:-8000}}"
  HEALTH_URL="http://127.0.0.1:${PORT}/api/health"
}

load_env_files

log_msg() {
  printf '[%s] %s\n' "$(date -u +"%Y-%m-%dT%H:%M:%SZ")" "$*"
}

rotate_log_if_needed() {
  if [ -f "$LOG_FILE" ]; then
    local size
    size="$(wc -c < "$LOG_FILE" | tr -d '[:space:]')"
    if [ -n "$size" ] && [ "$size" -gt "$MAX_LOG_BYTES" ]; then
      mv -f "$LOG_FILE" "${LOG_FILE}.1"
      : > "$LOG_FILE"
      log_msg "Rotated log file (previous size: ${size} bytes)" >> "$LOG_FILE"
    fi
  fi
}

read_pid() {
  if [ -f "$PID_FILE" ]; then
    local pid
    pid="$(tr -d '[:space:]' < "$PID_FILE" 2>/dev/null || true)"
    if [[ "$pid" =~ ^[0-9]+$ ]]; then
      printf '%s' "$pid"
      return 0
    fi
  fi
  return 1
}

is_pid_running() {
  local pid
  if pid="$(read_pid)" && kill -0 "$pid" 2>/dev/null; then
    return 0
  fi
  return 1
}

is_healthy() {
  curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1
}

stop_process() {
  local pid=""
  if pid="$(read_pid)"; then
    if kill -0 "$pid" 2>/dev/null; then
      log_msg "Stopping GeoAu process (PID $pid)..."
      kill -TERM "$pid" 2>/dev/null || true
      local waited=0
      while kill -0 "$pid" 2>/dev/null && [ "$waited" -lt 10 ]; do
        sleep 1
        waited=$((waited + 1))
      done
      if kill -0 "$pid" 2>/dev/null; then
        log_msg "Process (PID $pid) still alive after 10s; sending SIGKILL..."
        kill -KILL "$pid" 2>/dev/null || true
        sleep 1
      fi
      log_msg "GeoAu process stopped."
    else
      log_msg "Removing stale PID file (PID $pid not running)."
    fi
  else
    log_msg "No active PID file found at $PID_FILE."
  fi
  rm -f "$PID_FILE"
}

wait_for_health() {
  local attempt=1
  while [ "$attempt" -le "$HEALTH_MAX_ATTEMPTS" ]; do
    if is_pid_running && is_healthy; then
      log_msg "GeoAu health check passed at $HEALTH_URL (attempt $attempt/$HEALTH_MAX_ATTEMPTS)."
      return 0
    fi
    if ! is_pid_running; then
      log_msg "ERROR: GeoAu process exited prematurely. Last log lines:" >&2
      tail -n 30 "$LOG_FILE" >&2 2>/dev/null || true
      return 1
    fi
    sleep "$HEALTH_RETRY_DELAY"
    attempt=$((attempt + 1))
  done
  log_msg "ERROR: Health check timed out at $HEALTH_URL after $HEALTH_MAX_ATTEMPTS attempts. Last log lines:" >&2
  tail -n 30 "$LOG_FILE" >&2 2>/dev/null || true
  return 1
}

start_process() {
  local uvicorn_bin="$VENV_DIR/bin/uvicorn"
  if [ ! -x "$uvicorn_bin" ]; then
    log_msg "ERROR: uvicorn not found at $uvicorn_bin. Run scripts/deploy-vps.sh first." >&2
    return 1
  fi

  rotate_log_if_needed
  load_env_files

  cd "$APP_DIR"
  log_msg "Starting GeoAu (uvicorn) on ${HOST}:${PORT}..." >> "$LOG_FILE"
  nohup "$uvicorn_bin" backend.main:app \
    --host "$HOST" \
    --port "$PORT" \
    --workers 1 \
    --proxy-headers \
    --forwarded-allow-ips=127.0.0.1 \
    --timeout-keep-alive 30 \
    >> "$LOG_FILE" 2>&1 < /dev/null 9>&- &
  local new_pid=$!
  printf '%s\n' "$new_pid" > "$PID_FILE"
  disown "$new_pid" 2>/dev/null || true
  log_msg "Spawned GeoAu (PID $new_pid). Waiting for health check..."
  wait_for_health
}

with_lock() {
  exec 9>"$LOCK_FILE"
  if ! flock -n 9; then
    return 99
  fi
}

cmd_start() {
  if ! with_lock; then
    log_msg "Another GeoAu service operation holds lock $LOCK_FILE; skipping start."
    return 0
  fi
  if is_pid_running; then
    local pid
    pid="$(read_pid)"
    if is_healthy; then
      log_msg "GeoAu is already running and healthy (PID $pid)."
      return 0
    fi
    log_msg "GeoAu PID $pid is running but unhealthy; restarting..."
    stop_process
  elif [ -f "$PID_FILE" ]; then
    rm -f "$PID_FILE"
  fi
  start_process
}

cmd_stop() {
  if ! with_lock; then
    log_msg "ERROR: Could not acquire lock $LOCK_FILE." >&2
    return 1
  fi
  stop_process
}

cmd_restart() {
  if ! with_lock; then
    log_msg "ERROR: Could not acquire lock $LOCK_FILE." >&2
    return 1
  fi
  stop_process
  start_process
}

cmd_ensure() {
  if ! with_lock; then
    return 0
  fi
  if is_pid_running; then
    local attempt=1
    while [ "$attempt" -le 3 ]; do
      if is_healthy; then
        return 0
      fi
      if [ "$attempt" -lt 3 ]; then
        sleep 3
        if ! is_pid_running; then
          break
        fi
      fi
      attempt=$((attempt + 1))
    done
  fi
  log_msg "GeoAu is down or unhealthy; restarting via ensure..."
  stop_process
  start_process
}

cmd_status() {
  if is_pid_running; then
    local pid
    pid="$(read_pid)"
    echo "PID: $pid (running)"
  else
    echo "PID: not running (pid file: $PID_FILE)"
  fi

  local health_resp
  if health_resp="$(curl -fsS --max-time 5 "$HEALTH_URL" 2>/dev/null)"; then
    echo "Health ($HEALTH_URL): OK"
    echo "$health_resp"
    return 0
  fi

  echo "Health ($HEALTH_URL): UNREACHABLE"
  return 1
}

ACTION="${1:-status}"
case "$ACTION" in
  start) cmd_start ;;
  stop) cmd_stop ;;
  restart) cmd_restart ;;
  ensure) cmd_ensure ;;
  status) cmd_status ;;
  *)
    echo "Usage: $0 {start|stop|restart|status|ensure}" >&2
    exit 2
    ;;
esac
