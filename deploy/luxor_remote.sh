#!/usr/bin/env bash
# Runs INSIDE the Luxor sandbox. Uploaded to ~/.deploy/ by deploy/luxor_deploy.sh; not meant to be run locally.
#
# Layout in the sandbox (user tenki, HOME=/home/tenki):
#   ~/app            current release (git archive of the deployed commit; ~/app/.venv -> ~/venv;
#                    ~/app/.env -> ~/.deploy/intent.env when the operator's .env has GEMINI_API_KEY)
#   ~/app.prev       previous release, for `luxor_deploy.sh rollback`
#   ~/venv           Python venv, outside the release dirs so a redeploy keeps it
#   ~/state          ONE persistent folder for all runtime data (APP_STATE_DIR):
#                      cognee/system, cognee/data, cognee/logs   Cognee roots
#                      models/fastembed, models/huggingface      embedding model cache (MiniLM, ~90 MB)
#                    Survives app restarts, redeploys, rollbacks and pause/resume. Mount a Luxor volume here
#                    to also survive sandbox termination.
#   ~/.deploy (700)  this script, app.conf (non-secret), app.env (secrets, 600), cognee.env (empty, 600),
#                    intent.env (only GEMINI_API_KEY, 600), RELEASE, supervisor.pid, logs/app.log
#
# app.conf is the source of truth for what is served (START_CMD, APP_EXTRA_ENV with MARKET_RUN, EXPECT_APP...).
# The local script only sends the keys an operator set explicitly (conf-merge), so a restart or rollback from a
# fresh shell keeps the real app instead of falling back to the smoke app (P8 review I1).
#
# Subcommands: unpack | install | warm | start | stop | status | logs | run <cmd...> | rollback | verify |
#              conf-merge | conf-commit | conf-show | reset-run <run> | run-state <run>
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
DEFAULT_EMBED_MODEL=sentence-transformers/all-MiniLM-L6-v2
export PATH=$HOME_DIR/.local/bin:$PATH

CONF_KEYS="APP_MODULE START_CMD APP_PORT HEALTH_PATH PUBLIC_ORIGIN APP_EXTRA_ENV EXPECT_APP PROTECTED_RUNS"

umask 077   # everything this script creates (deploy dir, logs, state) is owner-only
mkdir -p "$DEPLOY_DIR/logs" "$STATE/cognee/system" "$STATE/cognee/data" "$STATE/cognee/logs" \
         "$STATE/models/fastembed" "$STATE/models/huggingface"
chmod 700 "$DEPLOY_DIR" "$DEPLOY_DIR/logs"
[ -f "$DEPLOY_DIR/cognee.env" ] || : >"$DEPLOY_DIR/cognee.env"
[ -f "$ENVFILE" ] && chmod 600 "$ENVFILE"
INTENT_ENV=$DEPLOY_DIR/intent.env
[ -f "$INTENT_ENV" ] && chmod 600 "$INTENT_ENV"

log() { printf '[remote] %s\n' "$*"; }

load_conf() {
  APP_MODULE=""; START_CMD=""; APP_PORT=8000; HEALTH_PATH=/health; PUBLIC_ORIGIN=""; APP_EXTRA_ENV=""
  EXPECT_APP=""; PROTECTED_RUNS="demo"
  # shellcheck disable=SC1090
  [ -f "$CONF" ] && . "$CONF"
  : "${APP_PORT:=8000}" "${HEALTH_PATH:=/health}"
}

write_conf() { # $1 = path; current shell values of CONF_KEYS, shell-quoted
  local k; for k in $CONF_KEYS; do printf '%s=%q\n' "$k" "${!k}"; done >"$1"
}

conf_run() { # the MARKET_RUN the server uses (app default: stage)
  local kv r=stage; for kv in $APP_EXTRA_ENV; do case $kv in MARKET_RUN=*) r=${kv#MARKET_RUN=} ;; esac; done
  printf '%s\n' "$r"
}

is_protected() { local r; for r in ${PROTECTED_RUNS//,/ }; do [ "$r" = "$1" ] && return 0; done; return 1; }

valid_run() { [[ $1 =~ ^[a-z0-9]{1,24}$ ]]; }

supervisor_running() { [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; }

cmd_conf_merge() {
  # Overlay ONLY the keys in app.conf.override (sent by the operator) on the current app.conf -> app.conf.new.
  load_conf
  # shellcheck disable=SC1090
  [ -f "$CONF.override" ] && . "$CONF.override"
  rm -f "$CONF.override"
  write_conf "$CONF.new"
  cat "$CONF.new"
}

cmd_conf_commit() { [ -f "$CONF.new" ] && mv "$CONF.new" "$CONF"; log "app.conf committed (served run: $(load_conf; conf_run))"; }

cmd_conf_show() { load_conf; local k; for k in $CONF_KEYS; do printf '%s=%q\n' "$k" "${!k}"; done; }

cmd_run() {
  # One-off command with the app's exact env. `feedback` stores the next version of a rule (F1, F2 or F3) in a
  # run's Cognee store; versions are never removed, so it needs ALLOW_WRITES=1 and is always refused on
  # PROTECTED_RUNS (default: demo) - P8 review B1.
  app_env
  local target=${MARKET_RUN:-stage} prev="" a writes=0
  for a in "$@"; do
    [ "$prev" = "--run" ] && target=$a
    case $a in --run=*) target=${a#--run=} ;; feedback) writes=1 ;; esac
    prev=$a
  done
  if [ "$writes" = 1 ]; then
    if is_protected "$target"; then
      log "refused: 'feedback' would write the correction into protected run '$target' (PROTECTED_RUNS=$PROTECTED_RUNS); the correction belongs to the live demo only"; exit 3
    fi
    [ "${ALLOW_WRITES:-}" = 1 ] || { log "refused: 'feedback' writes permanently into run '$target'; rerun with ALLOW_WRITES=1"; exit 3; }
  fi
  cd "$APP_DIR"; exec "$@"
}

cmd_run_state() {
  # One line about a run's on-disk state, read from the app's own markers (market/memory.py): loading.json is
  # written when a load starts and never cleared; ready.json appears when the load finishes; load-build adds
  # build_checkpoint_id; each saved caption rule version (F1 v1, v2, ...) raises expected_rule_count by one, so
  # rules=N means the brief plus N-1 versions. Contract memory (if the release has it): contracts_loading.json
  # on a load-contracts attempt, contract_* keys in ready.json, and each F2 version raises
  # contract_expected_rule_count by one. Grocery memory (if the release has it): groceries_loading.json on a
  # load-groceries attempt, grocery_* keys in ready.json, each F3 version raises grocery_expected_rule_count
  # by one, and grocery_orders.json tracks grocery_delivered. corrected = at least one F1, F2 or F3 version.
  local name=${1:-}; valid_run "$name" || { log "run name must be 1-24 lowercase letters/digits"; exit 2; }
  python3 - "$STATE/$name" "$name" "$APP_DIR" <<'PY2'
import json, os, sys
d, name, app = sys.argv[1], sys.argv[2], sys.argv[3]
r = {}
try:
    with open(os.path.join(d, "ready.json"), encoding="utf-8") as fh:
        r = json.load(fh)
except (OSError, ValueError):
    pass
orders = {}
try:
    with open(os.path.join(d, "grocery_orders.json"), encoding="utf-8") as fh:
        orders = json.load(fh)
except (OSError, ValueError):
    pass
def n(key, src=r):
    v = src.get(key) if isinstance(src, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) else None
f1 = (n("expected_rule_count") or 0) > 1
f2 = (n("contract_expected_rule_count") or 0) > 1
f3 = (n("grocery_expected_rule_count") or 0) > 1
delivered = n("delivered", orders) or 0
print(f"run={name} initialized={int(os.path.isdir(os.path.join(d, 'crypto')))} "
      f"load_attempted={int(os.path.lexists(os.path.join(d, 'loading.json')))} loaded={int(bool(r))} "
      f"built={int(bool(r.get('build_checkpoint_id')))} rules={r.get('expected_rule_count', '-')} "
      f"contracts_available={int(os.path.isfile(os.path.join(app, 'data', 'contracts.txt')))} "
      f"contracts_attempted={int(os.path.lexists(os.path.join(d, 'contracts_loading.json')))} "
      f"contracts={int('contract_offers_dataset_id' in r)} contract_rules={r.get('contract_expected_rule_count', '-')} "
      f"corrected={int(f1 or f2 or f3)} checkpoint={r.get('build_checkpoint_id') or '-'} "
      f"groceries_available={int(os.path.isfile(os.path.join(app, 'data', 'groceries.txt')))} "
      f"groceries_attempted={int(os.path.lexists(os.path.join(d, 'groceries_loading.json')))} "
      f"groceries={int('grocery_offers_dataset_id' in r)} grocery_rules={r.get('grocery_expected_rule_count', '-')} "
      f"grocery_delivered={delivered}")
PY2
}

cmd_reset_run() {
  # Recovery for a run that a failed load/feedback left unusable (the app never reloads a dirty run, by design):
  # move its state aside (nothing is deleted) so the name can be bootstrapped again. Prefer a NEW run name.
  local name=${1:-}; load_conf
  valid_run "$name" || { log "run name must be 1-24 lowercase letters/digits"; exit 2; }
  if [ "$(conf_run)" = "$name" ] && supervisor_running; then
    log "refused: '$name' is the served run and the app is running; switch-run to another run or stop first"; exit 3
  fi
  local sfx d moved=0; sfx=reset-$(date -u +%Y%m%dT%H%M%SZ)
  for d in "$STATE/$name" "$STATE/cognee/system/$name" "$STATE/cognee/data/$name" "$STATE/cognee/cache/$name" "$STATE/cognee/logs/$name"; do
    if [ -e "$d" ]; then mv "$d" "$d.$sfx"; moved=$((moved + 1)); fi
  done
  log "run '$name': moved $moved dir(s) aside with suffix .$sfx (nothing deleted)"
}

app_env() {
  # The exact environment of the app process; also used by `run` so one-off CLI steps match the server.
  load_conf
  # 1. Private settings from the injected env file (python-dotenv parser; values never printed).
  if [ -f "$ENVFILE" ] && [ -x "$VENV/bin/python" ]; then
    eval "$("$VENV/bin/python" - "$ENVFILE" <<'PY'
import shlex, sys
from dotenv import dotenv_values
for k, v in dotenv_values(sys.argv[1]).items():
    if v is not None and k.isidentifier():
        print(f"export {k}={shlex.quote(v)}")
PY
)"
  fi
  # 2. Sandbox paths always win: everything persistent lives under ~/state.
  export APP_STATE_DIR=$STATE
  export SYSTEM_ROOT_DIRECTORY=$STATE/cognee/system DATA_ROOT_DIRECTORY=$STATE/cognee/data COGNEE_LOGS_DIR=$STATE/cognee/logs
  export FASTEMBED_CACHE_PATH=$STATE/models/fastembed HF_HOME=$STATE/models/huggingface
  # Cognee must not read a dotenv that could override the roots above (settings are already in the env).
  export COGNEE_ENV_FILE=$DEPLOY_DIR/cognee.env
  export HOST=0.0.0.0 PORT=$APP_PORT PYTHONUNBUFFERED=1
  [ -n "$PUBLIC_ORIGIN" ] && export PUBLIC_ORIGIN MARKET_ORIGIN=${MARKET_ORIGIN:-$PUBLIC_ORIGIN}
  # 3. Non-secret extras from app.conf (e.g. MARKET_RUN=stage), space-separated KEY=VALUE.
  local kv; for kv in $APP_EXTRA_ENV; do export "${kv?}"; done
  export PATH=$VENV/bin:$PATH VIRTUAL_ENV=$VENV
}

cmd_unpack() {
  # New release dir from the uploaded bundle, then swap; keep one previous release for rollback.
  rm -rf "$APP_DIR.new"; mkdir -p "$APP_DIR.new"
  base64 -d "$DEPLOY_DIR/bundle.tgz.b64" | tar -xzf - -C "$APP_DIR.new"
  rm -f "$DEPLOY_DIR/bundle.tgz.b64"
  ln -sfn "$VENV" "$APP_DIR.new/.venv"
  # The chat's intent reader takes GEMINI_API_KEY only from the release's .env (market/intent.py), never from the
  # process env, and Cognee reads only COGNEE_ENV_FILE. Link the private one-key file in; the release never ships
  # a .env and the key never lands in a release dir or any process env. No key: the chat uses keyword rules.
  if [ -f "$INTENT_ENV" ]; then ln -sfn "$INTENT_ENV" "$APP_DIR.new/.env"; fi
  if [ -d "$APP_DIR" ]; then
    rm -rf "$APP_DIR.prev"; mv "$APP_DIR" "$APP_DIR.prev"
    if [ -f "$DEPLOY_DIR/RELEASE" ]; then mv "$DEPLOY_DIR/RELEASE" "$DEPLOY_DIR/RELEASE.prev"; else echo unknown >"$DEPLOY_DIR/RELEASE.prev"; fi
  fi
  mv "$APP_DIR.new" "$APP_DIR"
  if [ -f "$DEPLOY_DIR/RELEASE.new" ]; then mv "$DEPLOY_DIR/RELEASE.new" "$DEPLOY_DIR/RELEASE"; else echo unknown >"$DEPLOY_DIR/RELEASE"; fi
  chmod 600 "$ENVFILE" 2>/dev/null || true
  log "release $(cat "$DEPLOY_DIR/RELEASE" 2>/dev/null || echo '?'): $(find "$APP_DIR/" -type f | wc -l | tr -d ' ') files in $APP_DIR"
}

cmd_rollback() {
  [ -d "$APP_DIR.prev" ] || { log "no previous release to roll back to"; exit 1; }
  mv "$APP_DIR" "$APP_DIR.rb"; mv "$APP_DIR.prev" "$APP_DIR"; mv "$APP_DIR.rb" "$APP_DIR.prev"
  [ -f "$DEPLOY_DIR/RELEASE" ] || echo unknown >"$DEPLOY_DIR/RELEASE"
  [ -f "$DEPLOY_DIR/RELEASE.prev" ] || echo unknown >"$DEPLOY_DIR/RELEASE.prev"
  mv "$DEPLOY_DIR/RELEASE" "$DEPLOY_DIR/RELEASE.rb"; mv "$DEPLOY_DIR/RELEASE.prev" "$DEPLOY_DIR/RELEASE"
  mv "$DEPLOY_DIR/RELEASE.rb" "$DEPLOY_DIR/RELEASE.prev"
  log "rolled back to release $(cat "$DEPLOY_DIR/RELEASE" 2>/dev/null || echo '?') (state in $STATE untouched)"
}

py_ok() { "$1" -c 'import sys; sys.exit(0 if (3,12) <= sys.version_info[:2] <= (3,14) else 1)' 2>/dev/null; }

cmd_install() {
  local pip
  if command -v uv >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1; then
    uv python install "$PYTHON_VERSION" >/dev/null 2>&1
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
  log "python $("$VENV/bin/python" -V 2>&1 | cut -d' ' -f2) in $VENV"
}

cmd_warm() {
  # Download + load the local embedding model into ~/state/models so the first demo request doesn't wait.
  # Uses the same cache dir Cognee resolves (FASTEMBED_CACHE_PATH). Prints only model id, vector length, timing.
  ( app_env
    "$VENV/bin/python" - "$DEFAULT_EMBED_MODEL" <<'PY'
import os, sys, time
try:
    from fastembed import TextEmbedding
except ImportError:
    print("[remote] warm: fastembed not installed in the venv; skipped (it ships with cognee 1.6.13)"); sys.exit(0)
model = os.environ.get("EMBEDDING_MODEL") or sys.argv[1]
if os.environ.get("EMBEDDING_PROVIDER", "fastembed") != "fastembed":
    print("[remote] warm: EMBEDDING_PROVIDER is not fastembed; skipped"); sys.exit(0)
t0 = time.perf_counter()
emb = TextEmbedding(model_name=model, cache_dir=os.environ["FASTEMBED_CACHE_PATH"])
n = len(next(iter(emb.embed(["warmup"]))))
print(f"[remote] warm: {model} ready, vector length {n}, {time.perf_counter() - t0:.1f}s "
      f"(cache {os.environ['FASTEMBED_CACHE_PATH']})")
PY
  )
}

cmd_supervise() {
  # Foreground loop, started detached by cmd_start. Restarts the app if it exits.
  app_env
  cd "$APP_DIR"
  while true; do
    echo "[supervisor] $(date -u +%FT%TZ) starting release $(cat "$DEPLOY_DIR/RELEASE" 2>/dev/null || echo '?') on :$APP_PORT" >>"$LOG"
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
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true  # whole setsid group
    # Give the app's clean shutdown (peers, buyer worker, an in-flight Cognee write) up to 10 s before SIGKILL.
    for _ in $(seq 1 40); do kill -0 -- "-$pid" 2>/dev/null || break; sleep 0.25; done
    kill -KILL -- "-$pid" 2>/dev/null || true
    rm -f "$PIDFILE"
  fi
  pkill -f "luxor_remote.sh supervise" 2>/dev/null || true
  load_conf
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
  log "app did not answer $HEALTH_PATH on :$APP_PORT within 120s; last log lines:"; tail -n 40 "$LOG"
  cmd_stop; log "supervisor stopped (no respawn loop left behind)"; exit 1
}

cmd_status() {
  load_conf
  log "served run: $(conf_run); start: ${START_CMD:-uvicorn ${APP_MODULE:-deploy.smoke_app:app} (SMOKE)}; protected runs: $PROTECTED_RUNS"
  log "release $(cat "$DEPLOY_DIR/RELEASE" 2>/dev/null || echo '?') (previous: $(cat "$DEPLOY_DIR/RELEASE.prev" 2>/dev/null || echo none))"
  if [ -f "$APP_DIR/.env" ]; then log "chat intent key: linked (GEMINI_API_KEY in the release .env)"; else log "chat intent key: none (keyword rules)"; fi
  if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then log "supervisor pid $(cat "$PIDFILE") running"; else log "supervisor not running"; fi
  curl -fsS -m 3 "http://127.0.0.1:$APP_PORT$HEALTH_PATH" && echo || log "health check failed on :$APP_PORT"
  log "state: $(du -sh "$STATE/cognee" 2>/dev/null | cut -f1) cognee, $(du -sh "$STATE/models" 2>/dev/null | cut -f1) models, disk $(df -h "$HOME_DIR" | awk 'NR==2{print $3" used / "$2}')"
}

cmd_verify() {
  # Platform checks: Python range, outbound HTTPS to the hosts the app needs, Cognee install + import.
  local cognee_spec=${COGNEE_SPEC:-cognee[anthropic]==1.6.13}
  log "os: $(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-unknown}") $(uname -m)"
  log "system python3: $(python3 -V 2>&1 || echo none)"
  for u in https://pypi.org/simple/cognee/ https://api.anthropic.com/v1/messages https://huggingface.co/api/models/qdrant/all-MiniLM-L6-v2-onnx https://github.com; do
    log "outbound $u -> HTTP $(curl -sS -o /dev/null -m 15 -w '%{http_code}' "$u" 2>&1 || true)"
  done
  cmd_install
  log "installing $cognee_spec"
  if command -v uv >/dev/null 2>&1; then uv pip install -q --python "$VENV/bin/python" "$cognee_spec"; else "$VENV/bin/python" -m pip install -q "$cognee_spec"; fi
  ( app_env; "$VENV/bin/python" -c 'import importlib.metadata as m, sys, cognee; print("[remote] cognee", m.version("cognee"), "imports OK on python", sys.version.split()[0])' 2>/dev/null | tail -1 )
  cmd_warm
  cmd_status
}

case "${1:-}" in
  unpack) cmd_unpack ;;
  install) cmd_install ;;
  warm) cmd_warm ;;
  start) cmd_start ;;
  stop) cmd_stop; log "stopped" ;;
  supervise) cmd_supervise ;;
  status) cmd_status ;;
  logs) tail -n "${LINES_N:-80}" "$LOG" ;;
  rollback) cmd_rollback ;;
  run) shift; cmd_run "$@" ;;
  verify) cmd_verify ;;
  conf-merge) cmd_conf_merge ;;
  conf-commit) cmd_conf_commit ;;
  conf-show) cmd_conf_show ;;
  reset-run) cmd_reset_run "${2:-}" ;;
  run-state) cmd_run_state "${2:-}" ;;
  *) echo "usage: $0 unpack|install|warm|start|stop|status|logs|run <cmd...>|rollback|verify|conf-merge|conf-commit|conf-show|reset-run <run>|run-state <run>" >&2; exit 2 ;;
esac
