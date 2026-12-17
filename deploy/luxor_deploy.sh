#!/usr/bin/env bash
# Deploy this repo to a Luxor sandbox (luxor.ai) and print its public HTTPS URL.
#
# Usage: deploy/luxor_deploy.sh [command]
#   deploy    (default) sandbox -> release (git archive of DEPLOY_REF) -> deps -> private env -> warm embedding
#             model -> start app (supervised) -> check public /health -> print PUBLIC_URL
#   restart   restart the app with the sandbox's saved app.conf (only keys you set explicitly are changed)
#   run CMD.. one-off command in ~/app with the app's exact env, e.g.: run python -m market --run demo init
#             (`feedback` needs ALLOW_WRITES=1 and is always refused on protected runs, default: demo)
#   bootstrap-run RUN  check-config + init (--grocery-seed demo for protected runs) + load (+ load-contracts
#             + load-groceries when shipped) + load-build for a NEW run (live Cognee writes, once per run);
#             never feedback. The served app keeps running unless RUN is the served run.
#   switch-run RUN     serve RUN (sets MARKET_RUN in app.conf), restart, check /health reports RUN
#   reset-run RUN      move a broken run's state aside (nothing deleted) after a failed load/feedback
#   run-state RUN      initialized / loaded / built / contracts / groceries / corrected (F1, F2 or F3) / checkpoint
#   config    show the saved app config (and change only the keys set below), without restarting
#   warm      (re)download + load the fastembed model into the persistent cache
#   stop      stop the app (e.g. before CLI init/load on the served run: single memory owner)
#   rollback  swap back to the previous release and restart with the same app.conf (state untouched)
#   verify    platform checks (Python, egress to pypi/anthropic/huggingface, cognee install, model warmup)
#   status | logs | url | ssh
#   down --yes  terminate the sandbox (deletes its disk + preview URLs; NOT a mounted volume)
#
# App config lives in the sandbox (~/.deploy/app.conf) and survives fresh shells. These env vars CHANGE it
# only when set explicitly (unset = keep the saved value):
#   START_CMD      start command run from ~/app, plain HTTP on 0.0.0.0:$PORT, e.g. 'exec python -m market serve'
#   APP_MODULE     uvicorn target if no START_CMD
#   APP_EXTRA_ENV  non-secret env for the app, space-separated KEY=VALUE, e.g. 'MARKET_RUN=demo'
#   EXPECT_APP     required "app" value in the /health JSON, e.g. caption-market
#   PROTECTED_RUNS runs that must never receive feedback/cut/restore from tooling (default: demo)
#   APP_PORT (8000)  HEALTH_PATH (/health)
# With neither START_CMD nor APP_MODULE saved, the sandbox would serve deploy/smoke_app.py: that needs SMOKE=1.
#
# Other env vars:
#   ENV_FILE       local dotenv with secrets (default <repo>/.env); uploaded to ~/.deploy/app.env (600), never
#                  bundled or committed; local path keys (Cognee roots, model caches) are stripped. Its
#                  GEMINI_API_KEY line alone goes to ~/.deploy/intent.env (600), linked as the release .env: the
#                  chat's intent reader reads the key only there, so it is kept out of app.env and every process env
#   EXTRA_ENV_FILE second private dotenv appended after ENV_FILE (default deploy/.env.luxor if it exists;
#                  gitignored by .env.*): MARKET_DEMO_USER / MARKET_DEMO_PASSWORD for the exposed app
#   NO_START=1     deploy without starting: the app is left stopped for one-time bootstrap via `run`
#   DEPLOY_REF     git commit to release (default HEAD); only committed files ship, minus plans/ and agent dirs
#   PYTHON_VERSION 3.12-3.14 (default 3.13; Cognee 1.6.x needs <3.15)
#   SANDBOX_NAME   (a2a-pqc)  MAX_DURATION (24h)  CPU (2)  MEMORY_MB (4096)  DISK_GB (10)
#   VOLUME_ID      Luxor volume mounted at /home/tenki/state at create (state survives termination;
#                  storage bills $0.20/GiB/month from credits)
#   LUXOR          path to the CLI (default: luxor on PATH, else ~/.local/bin/luxor)
set -euo pipefail

REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
LUXOR=${LUXOR:-$(command -v luxor 2>/dev/null || echo "$HOME/.local/bin/luxor")}
SANDBOX=${SANDBOX_NAME:-a2a-pqc}
MAX_DURATION=${MAX_DURATION:-24h}
CPU=${CPU:-2}
MEMORY_MB=${MEMORY_MB:-4096}
DISK_GB=${DISK_GB:-10}
PYTHON_VERSION=${PYTHON_VERSION:-3.13}
ENV_FILE=${ENV_FILE:-$REPO_ROOT/.env}
EXTRA_ENV_FILE=${EXTRA_ENV_FILE:-$REPO_ROOT/deploy/.env.luxor}
DEPLOY_REF=${DEPLOY_REF:-HEAD}
VOLUME_ID=${VOLUME_ID:-}
CONF_KEYS="APP_MODULE START_CMD APP_PORT HEALTH_PATH APP_EXTRA_ENV EXPECT_APP PROTECTED_RUNS"
RHOME=/home/tenki
RDEPLOY=$RHOME/.deploy
TMP_DIR=""
trap '[ -n "$TMP_DIR" ] && rm -rf "$TMP_DIR"' EXIT   # never leave the plaintext env copy behind (review M1)

say() { printf '\033[1m==>\033[0m %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
lx() { "$LUXOR" "$@"; }
rexec() { lx sandbox exec --session "$SANDBOX" -c "$1"; }
remote() { rexec "PYTHON_VERSION=$PYTHON_VERSION ALLOW_WRITES=${ALLOW_WRITES:-} bash $RDEPLOY/luxor_remote.sh $*"; }
first_url() { grep -oE 'https://[A-Za-z0-9._~:/?#@!$&()*+,;=%-]+' | head -n1 | sed -E 's#/+$##'; }
valid_run() { [[ ${1:-} =~ ^[a-z0-9]{1,24}$ ]] || die "run name must be 1-24 lowercase letters/digits"; }

preflight() {
  [ -x "$LUXOR" ] || die "luxor CLI not found (set LUXOR=/path/to/luxor)"
  lx auth token >/dev/null 2>&1 || die "luxor is not logged in: run 'luxor login' (or 'luxor login --api-key <key>')"
  say "credits: $(lx billing balance 2>&1 | grep -E 'Available|Paid|Spent' | tr -s ' ' | tr '\n' ';')"
}

sandbox_state() { # prints the session state (RUNNING/PAUSED/...) or nothing if absent
  lx sandbox get "$SANDBOX" --json 2>/dev/null | python3 -c '
import json, sys
try: d = json.load(sys.stdin)
except Exception: sys.exit(0)
d = d.get("session", d) if isinstance(d, dict) else {}
print(str(d.get("state") or d.get("status") or "").upper())' || true
}

ensure_sandbox() {
  local state; state=$(sandbox_state)
  case "$state" in
    *RUNNING*|*READY*) say "sandbox $SANDBOX is $state" ;;
    *PAUSED*|*STOPPED*) say "resuming paused sandbox $SANDBOX"; lx sandbox resume "$SANDBOX" >/dev/null ;;
    "" | *TERMINAT* | *DELETED* | *FAILED*)
      say "creating sandbox $SANDBOX (${CPU} vCPU, ${MEMORY_MB} MB, ${DISK_GB} GiB, max ${MAX_DURATION})"
      local args=(sandbox create --name "$SANDBOX" --max-duration "$MAX_DURATION" --cpu "$CPU"
                  --memory-mb "$MEMORY_MB" --disk-size-gb "$DISK_GB" --tags a2a-pqc)
      [ -n "$VOLUME_ID" ] && args+=(--volume "$VOLUME_ID:$RHOME/state")
      lx "${args[@]}" >/dev/null ;;
    *) say "sandbox $SANDBOX state is '$state'; trying to use it" ;;
  esac
  lx sandbox set "$SANDBOX" >/dev/null 2>&1 || true
}

public_url() { # existing preview URL for the app port, else expose it (works before the app is up)
  local url port=${APP_PORT:-8000}
  url=$(lx sandbox ports --session "$SANDBOX" --json 2>/dev/null | python3 -c '
import json, re, sys
port = int(sys.argv[1])
try: d = json.load(sys.stdin)
except Exception: sys.exit(0)
items = d if isinstance(d, list) else next((v for v in d.values() if isinstance(v, list)), []) if isinstance(d, dict) else []
for it in items:
    if isinstance(it, dict) and int(it.get("port") or it.get("guestPort") or 0) == port:
        m = re.search(r"https://[^\"\s]+", json.dumps(it))
        if m: print(m.group(0).rstrip("/")); break' "$port" || true)
  [ -n "$url" ] || url=$(lx sandbox expose "$port" --session "$SANDBOX" --json 2>&1 | first_url || true)
  [ -n "$url" ] || die "could not get a public URL for port $port (see: luxor sandbox ports --session $SANDBOX)"
  printf '%s\n' "$url"
}

upload_tooling() {
  rexec "umask 077; mkdir -p $RDEPLOY/logs $RHOME/state; chmod 700 $RDEPLOY" >/dev/null
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/luxor_remote.sh" --data-file "$REPO_ROOT/deploy/luxor_remote.sh" >/dev/null
}

configure() { # $1 = public origin. Merge explicitly-set keys into the saved app.conf; refuse an accidental smoke app.
  local override="" k
  for k in $CONF_KEYS; do
    if [ -n "${!k+x}" ]; then override+=$(printf '%s=%q' "$k" "${!k}")$'\n'; fi
  done
  override+=$(printf 'PUBLIC_ORIGIN=%q' "$1")$'\n'
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/app.conf.override" --data "$override" >/dev/null
  local eff; eff=$(remote conf-merge | grep -E '^[A-Z_]+=')
  # Effective (saved + overrides) config, parsed without eval.
  eval "$(python3 -c '
import shlex, sys
for line in sys.stdin.read().splitlines():
    k, _, v = line.partition("=")
    val = shlex.split(v)[0] if v.strip() else ""
    print(f"EFF_{k}={shlex.quote(val)}")' <<<"$eff")"
  EFF_RUN=stage
  for k in ${EFF_APP_EXTRA_ENV:-}; do case $k in MARKET_RUN=*) EFF_RUN=${k#MARKET_RUN=} ;; esac; done
  if [ -z "${EFF_START_CMD:-}" ] && [ -z "${EFF_APP_MODULE:-}" ] && [ "${SMOKE:-}" != 1 ]; then
    die "refusing: the saved config has no START_CMD/APP_MODULE, so the smoke app would replace the real app. Set START_CMD (e.g. START_CMD='exec python -m market serve') or SMOKE=1"
  fi
  remote conf-commit >/dev/null
  say "app config: run=$EFF_RUN start=${EFF_START_CMD:-uvicorn ${EFF_APP_MODULE:-deploy.smoke_app:app}} expect_app=${EFF_EXPECT_APP:-any}"
}

sync_release() {
  local sha; TMP_DIR=$(mktemp -d)
  sha=$(git -C "$REPO_ROOT" rev-parse --verify "$DEPLOY_REF^{commit}") || die "bad DEPLOY_REF $DEPLOY_REF"
  [ -z "$(git -C "$REPO_ROOT" status --porcelain -- . ':!plans' 2>/dev/null)" ] ||
    say "note: uncommitted changes are NOT deployed; releasing commit ${sha:0:12} only"
  # Release = committed tree of DEPLOY_REF, minus planning docs, agent config dirs and any .env* (except
  # .env.example). Untracked and ignored files (.env, .venv, .market-state, keys) can never ship.
  git -C "$REPO_ROOT" archive --format=tar "$sha" | python3 -c '
import io, re, sys, tarfile
skip = re.compile(r"^(plans|\.entire|\.claude|\.codex|\.agents|\.github)(/|$)|(^|/)\.env(\.(?!example$)[^/]*)?$")
src = tarfile.open(fileobj=io.BytesIO(sys.stdin.buffer.read()), mode="r:")
n = 0
with tarfile.open(sys.argv[1], "w:gz") as out:
    for m in src.getmembers():
        if m.isfile() and not skip.search(m.name):
            out.addfile(m, src.extractfile(m)); n += 1
print(f"release: {n} files", file=sys.stderr)' "$TMP_DIR/bundle.tgz"
  base64 <"$TMP_DIR/bundle.tgz" >"$TMP_DIR/bundle.tgz.b64"
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/bundle.tgz.b64" --data-file "$TMP_DIR/bundle.tgz.b64" >/dev/null
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/RELEASE.new" --data "$sha $(date -u +%FT%TZ)" >/dev/null
  # Private env: the local file minus keys that are local paths; the sandbox supervisor sets those itself.
  ( umask 077
    if [ -f "$ENV_FILE" ]; then
      say "injecting $(basename "$ENV_FILE") -> $RDEPLOY/app.env (mode 600; values never printed)"
      grep -vE '^[[:space:]]*(export[[:space:]]+)?(SYSTEM_ROOT_DIRECTORY|DATA_ROOT_DIRECTORY|COGNEE_LOGS_DIR|COGNEE_ENV_FILE|FASTEMBED_CACHE_PATH|HF_HOME|APP_STATE_DIR|GEMINI_API_KEY|GOOGLE_API_KEY)[[:space:]]*=' "$ENV_FILE" || true
    else
      say "no $ENV_FILE found; app starts without secrets (create it locally; it is gitignored)"
    fi
    if [ -f "$EXTRA_ENV_FILE" ]; then
      say "appending $(basename "$EXTRA_ENV_FILE") (private extras; values never printed)"
      printf '\n'; cat "$EXTRA_ENV_FILE"
    fi ) >"$TMP_DIR/app.env"
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/app.env" --data-file "$TMP_DIR/app.env" >/dev/null
  rexec "chmod 600 $RDEPLOY/app.env" >/dev/null
  # The chat's intent reader takes GEMINI_API_KEY only from the release's .env (market/intent.py). Ship that one
  # line to its own private file; `unpack` links it in as ~/app/.env. Values are never printed.
  ( [ -f "$ENV_FILE" ] && grep -E '^[[:space:]]*(export[[:space:]]+)?GEMINI_API_KEY[[:space:]]*=[[:space:]]*[^[:space:]#]' \
      "$ENV_FILE" | tail -n 1 ) >"$TMP_DIR/intent.env" || true
  if [ -s "$TMP_DIR/intent.env" ]; then
    say "GEMINI_API_KEY -> $RDEPLOY/intent.env (mode 600, linked as the release .env; value never printed)"
    lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/intent.env" --data-file "$TMP_DIR/intent.env" >/dev/null
    rexec "chmod 600 $RDEPLOY/intent.env" >/dev/null
  else
    say "no GEMINI_API_KEY in $(basename "$ENV_FILE"): the chat will read messages with keyword rules"
    rexec "rm -f $RDEPLOY/intent.env" >/dev/null
  fi
  rm -rf "$TMP_DIR"; TMP_DIR=""
  remote unpack
}

check_public() { # $1 = url. Health must match the saved config: app id, no smoke app unless SMOKE=1, served run.
  local url=$1 body="" hp=${EFF_HEALTH_PATH:-/health}
  for _ in $(seq 1 60); do
    if body=$(curl -fsS -m 10 "$url$hp" 2>/dev/null); then
      if [ "${SMOKE:-}" != 1 ] && grep -q '"app" *: *"deploy-smoke"' <<<"$body"; then die "health is the smoke app: $body"; fi
      if [ -n "${EFF_EXPECT_APP:-}" ] && ! grep -q "\"app\" *: *\"$EFF_EXPECT_APP\"" <<<"$body"; then die "health app is not $EFF_EXPECT_APP: $body"; fi
      if grep -q '"run"' <<<"$body" && ! grep -q "\"run\" *: *\"$EFF_RUN\"" <<<"$body"; then die "health run is not $EFF_RUN: $body"; fi
      say "public health OK: $body"; return 0
    fi
    sleep 2
  done
  die "public $url$hp did not answer in 120s (app may be fine locally: deploy/luxor_deploy.sh status)"
}

cmd_deploy() {
  preflight; ensure_sandbox
  local url; url=$(public_url); say "public URL: $url"
  upload_tooling; configure "$url"
  say "syncing release ($DEPLOY_REF)"; sync_release
  say "installing deps (Python $PYTHON_VERSION)"; remote install
  say "warming embedding model"; remote warm
  if [ -n "${NO_START:-}" ]; then
    remote stop
    say "NO_START set: app stopped for bootstrap. Next: $0 bootstrap-run <run> (or run ...), then $0 restart"
    echo "PUBLIC_URL=$url"; return 0
  fi
  say "starting app"; remote start
  check_public "$url"
  echo "PUBLIC_URL=$url"
}

cmd_restart() {
  local url; url=$(public_url); upload_tooling; configure "$url"; remote start; check_public "$url"; echo "PUBLIC_URL=$url"
}

cmd_bootstrap_run() {
  local run=${1:-}; valid_run "$run"
  local url; url=$(public_url); upload_tooling; configure "$url"
  if [ "$run" = "$EFF_RUN" ] && rexec "bash $RDEPLOY/luxor_remote.sh status" 2>/dev/null | grep -q 'supervisor pid .* running'; then
    die "run '$run' is being served; stop the app first ($0 stop) so one process owns its Cognee store"
  fi
  local st; st=$(remote run-state "$run" | grep '^run=')
  say "before: $st"
  case $st in *load_attempted=1*)
    die "run '$run' already had a load attempt (the app never reloads a run); bootstrap a NEW name, see the runbook's Recovery section" ;;
  esac
  say "bootstrapping run '$run' (live Cognee writes; never feedback)"
  remote run python -m market --run "$run" --json check-config
  if [[ " ${EFF_PROTECTED_RUNS//,/ } " == *" $run "* ]]; then
    remote run python -m market --run "$run" init --grocery-seed demo
  else
    remote run python -m market --run "$run" init
  fi
  remote run python -m market --run "$run" --json load
  if [[ $st == *contracts_available=1* ]]; then   # release ships contract memory (data/contracts.txt)
    remote run python -m market --run "$run" --json load-contracts
  fi
  if [[ $st == *groceries_available=1* ]]; then   # release ships grocery memory (data/groceries.txt)
    remote run python -m market --run "$run" --json load-groceries
  fi
  remote run python -m market --run "$run" --json load-build
  say "after: $(remote run-state "$run" | grep '^run=')"
  say "run '$run' loaded. Serve it with: $0 switch-run $run"
}

cmd_switch_run() {
  local run=${1:-}; valid_run "$run"
  local url; url=$(public_url); upload_tooling; configure "$url"
  local st; st=$(remote run-state "$run" | grep '^run=')
  say "target: $st"
  case $st in *loaded=1*built=1*) ;; *) die "run '$run' is not loaded and built; run: $0 bootstrap-run $run" ;; esac
  if [[ " ${EFF_PROTECTED_RUNS//,/ } " == *" $run "* ]] && [[ $st == *corrected=1* ]]; then
    die "run '$run' is protected but already holds a correction (F1, F2 or F3); it would not open on the original choice. Bootstrap a new run (Recovery)"
  fi
  if [[ " ${EFF_PROTECTED_RUNS//,/ } " == *" $run "* ]] && [[ $st =~ grocery_delivered=([1-9][0-9]*) ]]; then
    die "run '$run' is protected but already has ${BASH_REMATCH[1]} grocery delivery/deliveries; it would not open on week 1. Bootstrap a new run (Recovery)"
  fi
  local extra="" kv
  for kv in ${EFF_APP_EXTRA_ENV:-}; do case $kv in MARKET_RUN=*) ;; *) extra+="$kv " ;; esac; done
  APP_EXTRA_ENV="${extra}MARKET_RUN=$run" configure "$url"
  remote start; check_public "$url"; echo "PUBLIC_URL=$url"
}

case "${1:-deploy}" in
  deploy) cmd_deploy ;;
  restart) cmd_restart ;;
  run) shift; [ $# -gt 0 ] || die "usage: $0 run <command...>"
       rexec "ALLOW_WRITES=${ALLOW_WRITES:-} bash $RDEPLOY/luxor_remote.sh run $(printf '%q ' "$@")" ;;
  bootstrap-run) cmd_bootstrap_run "${2:-}" ;;
  switch-run) cmd_switch_run "${2:-}" ;;
  reset-run) valid_run "${2:-}"; upload_tooling; remote reset-run "$2" ;;
  run-state) valid_run "${2:-}"; upload_tooling; remote run-state "$2" ;;
  config) url=$(public_url); upload_tooling; configure "$url"; remote conf-show ;;
  warm) remote warm ;;
  stop) remote stop ;;
  rollback) remote rollback; cmd_restart ;;
  verify) preflight; ensure_sandbox; upload_tooling; remote verify ;;
  status) lx sandbox get "$SANDBOX" 2>&1 | head -n 20; remote status; lx sandbox ports --session "$SANDBOX" 2>/dev/null ;;
  logs) rexec "tail -n ${LINES_N:-80} $RDEPLOY/logs/app.log" ;;
  url) public_url ;;
  ssh) lx sandbox ssh "$SANDBOX" ;;
  down)
    [ "${2:-}" = "--yes" ] || die "this terminates $SANDBOX and deletes its disk + preview URLs; rerun: $0 down --yes"
    lx sandbox terminate "$SANDBOX" ;;
  *) awk 'NR > 1 && /^set -euo/ {exit} NR > 1' "$0"; exit 2 ;;
esac
