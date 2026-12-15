#!/usr/bin/env bash
# Runs INSIDE the Luxor sandbox. Uploaded to ~/.deploy/ by deploy/luxor_deploy.sh; not meant to be run locally.
#
# Layout in the sandbox (user tenki, HOME=/home/tenki):
#   ~/app            synced repo (extracted in place, so runtime dirs the app creates inside it survive a re-sync)
#   ~/venv           Python venv, outside ~/app so a re-sync never deletes it (~/app/.venv links to it)
#   ~/state          persistent data; Cognee SYSTEM_ROOT_DIRECTORY / DATA_ROOT_DIRECTORY live here.
#                    Survives app restarts, re-deploys and pause/resume; mount a Luxor volume here to also
#                    survive sandbox termination.
#   ~/.deploy        this script, app.conf, app.env (secrets, mode 600), supervisor.pid, logs/app.log
#
# Subcommands: unpack | install | start | stop | status | logs | verify
set -euo pipefail

HOME_DIR=${HOME:-/home/tenki}
APP_DIR=$HOME_DIR/app
VENV=$HOME_DIR/venv
STATE=$HOME_DIR/state
DEPLOY_DIR=$HOME_DIR/.deploy
LOG=$DEPLOY_DIR/logs/app.log
PIDFILE=$DEPLOY_DIR/supervisor.pid
CONF=$DEPLOY_DIR/app.conf
ENVFILE=$DEPLOY_DIR/app.env
PYTHON_VERSION=${PYTHON_VERSION:-3.13}
export PATH=$HOME_DIR/.local/bin:$PATH

mkdir -p "$DEPLOY_DIR/logs" "$STATE/cognee/system" "$STATE/cognee/data" "$STATE/cognee/logs"

log() { printf '[remote] %s\n' "$*"; }

load_conf() {
  APP_MODULE=""; START_CMD=""; APP_PORT=8000; HEALTH_PATH=/health
  # shellcheck disable=SC1090
  [ -f "$CONF" ] && . "$CONF"
  : "${APP_PORT:=8000}" "${HEALTH_PATH:=/health}"
}

cmd_unpack() {
  # Extract the bundle uploaded as base64 over the existing tree (no delete: keeps app-created state dirs).
  mkdir -p "$APP_DIR"
  base64 -d "$DEPLOY_DIR/bundle.tgz.b64" | tar -xzf - -C "$APP_DIR"
  rm -f "$DEPLOY_DIR/bundle.tgz.b64"
  ln -sfn "$VENV" "$APP_DIR/.venv"
  if [ -f "$ENVFILE" ]; then chmod 600 "$ENVFILE"; ln -sfn "$ENVFILE" "$APP_DIR/.env"; fi
  log "unpacked $(find "$APP_DIR" -type f -not -path '*/.venv/*' | wc -l | tr -d ' ') files into $APP_DIR"
}

py_ok() { # $1 = python binary; true if it is 3.12-3.14
  "$1" -c 'import sys; sys.exit(0 if (3,12) <= sys.version_info[:2] <= (3,14) else 1)' 2>/dev/null
}

cmd_install() {
  local pip
  if command -v uv >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1; then
    uv python install "$PYTHON_VERSION" >/dev/null
    if ! { [ -x "$VENV/bin/python" ] && "$VENV/bin/python" -c "import sys; sys.exit(0 if '%d.%d' % sys.version_info[:2] == '$PYTHON_VERSION' else 1)"; }; then
      rm -rf "$VENV"; uv venv -q --python "$PYTHON_VERSION" "$VENV"
    fi
    pip=(uv pip install -q --python "$VENV/bin/python")
  else
    log "uv unavailable; falling back to system python3 + pip"
    py_ok python3 || { log "system python3 is $(python3 -V 2>&1), need 3.12-3.14"; exit 1; }
    [ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
    "$VENV/bin/python" -m pip install -q -U pip
    pip=("$VENV/bin/python" -m pip install -q)
  fi
  cd "$APP_DIR"
  if [ -f requirements.txt ]; then log "installing requirements.txt"; "${pip[@]}" -r requirements.txt; fi
  if [ -f pyproject.toml ]; then log "installing project (editable)"; "${pip[@]}" -e .; fi
  "$VENV/bin/python" -c 'import fastapi, uvicorn, dotenv' 2>/dev/null || "${pip[@]}" fastapi uvicorn python-dotenv
  log "python $("$VENV/bin/python" -V 2>&1 | cut -d' ' -f2), $("$VENV/bin/python" -m pip --version 2>/dev/null | cut -d' ' -f1-2 || echo 'uv-managed venv')"
}

cmd_supervise() {
  # Foreground loop; started detached by cmd_start. Restarts the app if it exits.
  load_conf
  # Secrets from the local .env (python-dotenv parser: handles quotes/spaces), then our state dirs win.
  if [ -f "$ENVFILE" ]; then
    eval "$("$VENV/bin/python" - "$ENVFILE" <<'PY'
import shlex, sys
from dotenv import dotenv_values
for k, v in dotenv_values(sys.argv[1]).items():
    if v is not None and k.isidentifier():
        print(f"export {k}={shlex.quote(v)}")
PY
)"
  fi
  export SYSTEM_ROOT_DIRECTORY=$STATE/cognee/system DATA_ROOT_DIRECTORY=$STATE/cognee/data
  export COGNEE_LOGS_DIR=$STATE/cognee/logs APP_STATE_DIR=$STATE PORT=$APP_PORT HOST=0.0.0.0
  export PATH=$VENV/bin:$PATH VIRTUAL_ENV=$VENV PYTHONUNBUFFERED=1
  cd "$APP_DIR"
  while true; do
    echo "[supervisor] $(date -u +%FT%TZ) starting (port $APP_PORT)" >>"$LOG"
    if [ -n "$START_CMD" ]; then
      bash -c "$START_CMD" >>"$LOG" 2>&1 || true
    else
      "$VENV/bin/python" -m uvicorn "${APP_MODULE:-deploy.smoke_app:app}" --host 0.0.0.0 --port "$APP_PORT" \
        --proxy-headers --forwarded-allow-ips='*' >>"$LOG" 2>&1 || true
    fi
    echo "[supervisor] $(date -u +%FT%TZ) app exited; restarting in 3s" >>"$LOG"
    sleep 3
  done
}

cmd_stop() {
  if [ -f "$PIDFILE" ]; then
    local pid; pid=$(cat "$PIDFILE")
    # Kill the whole process group (supervisor + app) started by setsid.
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
    sleep 1; kill -KILL -- "-$pid" 2>/dev/null || true
    rm -f "$PIDFILE"
  fi
  pkill -f "luxor_remote.sh supervise" 2>/dev/null || true
  load_conf
  # Anything still holding the port (e.g. started by hand) goes too.
  if command -v fuser >/dev/null 2>&1; then fuser -k "$APP_PORT/tcp" >/dev/null 2>&1 || true; fi
}

cmd_start() {
  cmd_stop
  load_conf
  : >"$LOG"
  if command -v setsid >/dev/null 2>&1; then
    setsid bash "$DEPLOY_DIR/luxor_remote.sh" supervise </dev/null >/dev/null 2>&1 &
  else
    nohup bash "$DEPLOY_DIR/luxor_remote.sh" supervise </dev/null >/dev/null 2>&1 &
  fi
  echo $! >"$PIDFILE"
  for _ in $(seq 1 120); do
    if curl -fsS -m 2 "http://127.0.0.1:$APP_PORT$HEALTH_PATH" >/dev/null 2>&1; then
      log "local health OK: $(curl -fsS -m 2 "http://127.0.0.1:$APP_PORT$HEALTH_PATH")"; return 0
    fi
    sleep 1
  done
  log "app did not answer $HEALTH_PATH on :$APP_PORT within 120s; last log lines:"; tail -n 40 "$LOG"; exit 1
}

cmd_status() {
  load_conf
  if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then log "supervisor pid $(cat "$PIDFILE") running"; else log "supervisor not running"; fi
  curl -fsS -m 3 "http://127.0.0.1:$APP_PORT$HEALTH_PATH" && echo || log "health check failed on :$APP_PORT"
  log "state: $(du -sh "$STATE" 2>/dev/null | cut -f1) in $STATE"
}

cmd_verify() {
  # Step-3 platform checks: Python range, outbound HTTPS, Cognee install + import.
  local cognee_spec=${COGNEE_SPEC:-cognee==1.6.13}
  log "os: $(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-unknown}") $(uname -m)"
  log "system python3: $(python3 -V 2>&1 || echo none)"
  for u in https://pypi.org/simple/cognee/ https://api.openai.com/v1/models https://github.com; do
    log "outbound $u -> HTTP $(curl -sS -o /dev/null -m 15 -w '%{http_code}' "$u" 2>&1 || true)"
  done
  cmd_install
  log "installing $cognee_spec"
  if command -v uv >/dev/null 2>&1; then uv pip install -q --python "$VENV/bin/python" "$cognee_spec"; else "$VENV/bin/python" -m pip install -q "$cognee_spec"; fi
  SYSTEM_ROOT_DIRECTORY=$STATE/cognee/system DATA_ROOT_DIRECTORY=$STATE/cognee/data \
    "$VENV/bin/python" -c 'import importlib.metadata as m, sys, cognee; print("[remote] cognee", m.version("cognee"), "imports OK on python", sys.version.split()[0])'
  log "disk: $(df -h "$HOME_DIR" | awk 'NR==2{print $3" used / "$2}')"
}

case "${1:-}" in
  unpack) cmd_unpack ;;
  install) cmd_install ;;
  start) cmd_start ;;
  stop) cmd_stop; log "stopped" ;;
  supervise) cmd_supervise ;;
  status) cmd_status ;;
  logs) tail -n "${LINES_N:-80}" "$LOG" ;;
  verify) cmd_verify ;;
  *) echo "usage: $0 unpack|install|start|stop|status|logs|verify" >&2; exit 2 ;;
esac
