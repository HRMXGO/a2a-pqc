#!/usr/bin/env bash
# Deploy this repo to a Luxor sandbox (luxor.ai) and print its public HTTPS URL.
#
# Usage: deploy/luxor_deploy.sh [command]
#   deploy    (default) sandbox -> release (git archive of DEPLOY_REF) -> deps -> private env -> warm embedding
#             model -> start app (supervised) -> check public /health -> print PUBLIC_URL
#   restart   rewrite app config (START_CMD etc.) and restart the app; no sync, no env refresh
#   run CMD.. one-off command in ~/app with the app's exact env, e.g.: run python -m market init
#   warm      (re)download + load the fastembed model into the persistent cache
#   rollback  swap back to the previous release and restart (state untouched)
#   stop      stop the app (e.g. before CLI init/load: single memory owner); `restart` brings it back
#   verify    platform checks (Python, egress to pypi/anthropic/huggingface, cognee install, model warmup)
#   status | logs | url | ssh
#   down --yes  terminate the sandbox (deletes its disk + preview URLs; NOT a mounted volume)
#
# Config (env vars, all optional):
#   START_CMD      start command run from ~/app, must serve plain HTTP on 0.0.0.0:$PORT, e.g.
#                  'exec python -m market serve'   (default: uvicorn $APP_MODULE, else deploy.smoke_app:app)
#   APP_MODULE     uvicorn target if no START_CMD;  APP_PORT (8000);  HEALTH_PATH (/health)
#   EXPECT_APP     required "app" value in the /health JSON, e.g. caption-market (a non-smoke deploy always
#                  rejects app=deploy-smoke)
#   APP_EXTRA_ENV  non-secret env for the app, space-separated KEY=VALUE, e.g. 'MARKET_RUN=stage'
#   ENV_FILE       local dotenv with secrets (default <repo>/.env); uploaded to ~/.deploy/app.env (600), never
#                  bundled or committed; local path keys (Cognee roots, model caches) are stripped
#   EXTRA_ENV_FILE second private dotenv appended after ENV_FILE (default deploy/.env.luxor if it exists;
#                  gitignored by .env.*), e.g. MARKET_DEMO_USER / MARKET_DEMO_PASSWORD for the exposed app
#   NO_START=1     deploy without starting: the app is left stopped for one-time bootstrap (init/load) via `run`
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
APP_PORT=${APP_PORT:-8000}
HEALTH_PATH=${HEALTH_PATH:-/health}
PYTHON_VERSION=${PYTHON_VERSION:-3.13}
APP_MODULE=${APP_MODULE:-}
START_CMD=${START_CMD:-}
EXPECT_APP=${EXPECT_APP:-}
APP_EXTRA_ENV=${APP_EXTRA_ENV:-}
ENV_FILE=${ENV_FILE:-$REPO_ROOT/.env}
EXTRA_ENV_FILE=${EXTRA_ENV_FILE:-$REPO_ROOT/deploy/.env.luxor}
DEPLOY_REF=${DEPLOY_REF:-HEAD}
VOLUME_ID=${VOLUME_ID:-}
RHOME=/home/tenki
RDEPLOY=$RHOME/.deploy

say() { printf '\033[1m==>\033[0m %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
lx() { "$LUXOR" "$@"; }
rexec() { lx sandbox exec --session "$SANDBOX" -c "$1"; }
remote() { rexec "PYTHON_VERSION=$PYTHON_VERSION bash $RDEPLOY/luxor_remote.sh $*"; }
first_url() { grep -oE 'https://[A-Za-z0-9._~:/?#@!$&()*+,;=%-]+' | head -n1 | sed -E 's#/+$##'; }
is_smoke() { [ -z "$START_CMD" ] && [ -z "$APP_MODULE" ]; }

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

public_url() { # existing preview URL for APP_PORT, else expose it (works before the app is up)
  local url
  url=$(lx sandbox ports --session "$SANDBOX" --json 2>/dev/null | python3 -c '
import json, re, sys
port = int(sys.argv[1])
try: d = json.load(sys.stdin)
except Exception: sys.exit(0)
items = d if isinstance(d, list) else next((v for v in d.values() if isinstance(v, list)), []) if isinstance(d, dict) else []
for it in items:
    if isinstance(it, dict) and int(it.get("port") or it.get("guestPort") or 0) == port:
        m = re.search(r"https://[^\"\s]+", json.dumps(it))
        if m: print(m.group(0).rstrip("/")); break' "$APP_PORT" || true)
  [ -n "$url" ] || url=$(lx sandbox expose "$APP_PORT" --session "$SANDBOX" --json 2>&1 | first_url || true)
  [ -n "$url" ] || die "could not get a public URL for port $APP_PORT (see: luxor sandbox ports --session $SANDBOX)"
  printf '%s\n' "$url"
}

upload_tooling() { # $1 = public origin
  rexec "mkdir -p $RDEPLOY/logs $RHOME/state" >/dev/null
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/luxor_remote.sh" --data-file "$REPO_ROOT/deploy/luxor_remote.sh" >/dev/null
  local conf; conf=$(printf 'APP_MODULE=%q\nSTART_CMD=%q\nAPP_PORT=%q\nHEALTH_PATH=%q\nPUBLIC_ORIGIN=%q\nAPP_EXTRA_ENV=%q\n' \
    "$APP_MODULE" "$START_CMD" "$APP_PORT" "$HEALTH_PATH" "$1" "$APP_EXTRA_ENV")
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/app.conf" --data "$conf" >/dev/null
}

sync_release() {
  local tmp sha; tmp=$(mktemp -d)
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
print(f"release: {n} files", file=sys.stderr)' "$tmp/bundle.tgz"
  base64 <"$tmp/bundle.tgz" >"$tmp/bundle.tgz.b64"
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/bundle.tgz.b64" --data-file "$tmp/bundle.tgz.b64" >/dev/null
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/RELEASE.new" --data "$sha $(date -u +%FT%TZ)" >/dev/null
  # Private env: the local file minus keys that are local paths; the sandbox supervisor sets those itself.
  ( umask 077
    if [ -f "$ENV_FILE" ]; then
      say "injecting $(basename "$ENV_FILE") -> $RDEPLOY/app.env (mode 600; values never printed)"
      grep -vE '^[[:space:]]*(export[[:space:]]+)?(SYSTEM_ROOT_DIRECTORY|DATA_ROOT_DIRECTORY|COGNEE_LOGS_DIR|COGNEE_ENV_FILE|FASTEMBED_CACHE_PATH|HF_HOME|APP_STATE_DIR)[[:space:]]*=' "$ENV_FILE" || true
    else
      say "no $ENV_FILE found; app starts without secrets (create it locally; it is gitignored)"
    fi
    if [ -f "$EXTRA_ENV_FILE" ]; then
      say "appending $(basename "$EXTRA_ENV_FILE") (private extras; values never printed)"
      printf '\n'; cat "$EXTRA_ENV_FILE"
    fi ) >"$tmp/app.env"
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/app.env" --data-file "$tmp/app.env" >/dev/null
  rm -rf "$tmp"
  remote unpack
}

check_public() { # $1 = url
  local url=$1 body=""
  for _ in $(seq 1 60); do
    if body=$(curl -fsS -m 10 "$url$HEALTH_PATH" 2>/dev/null); then
      if ! is_smoke && grep -q '"app" *: *"deploy-smoke"' <<<"$body"; then die "health is still the smoke app: $body"; fi
      if [ -n "$EXPECT_APP" ] && ! grep -q "\"app\" *: *\"$EXPECT_APP\"" <<<"$body"; then die "health app is not $EXPECT_APP: $body"; fi
      say "public health OK: $body"; return 0
    fi
    sleep 2
  done
  die "public $url$HEALTH_PATH did not answer in 120s (app may be fine locally: deploy/luxor_deploy.sh status)"
}

cmd_deploy() {
  preflight; ensure_sandbox
  local url; url=$(public_url); say "public URL: $url"
  upload_tooling "$url"
  say "syncing release ($DEPLOY_REF)"; sync_release
  say "installing deps (Python $PYTHON_VERSION)"; remote install
  say "warming embedding model"; remote warm
  if [ -n "${NO_START:-}" ]; then
    remote stop
    say "NO_START set: app stopped for bootstrap. Next: $0 run <init/load...>, then $0 restart"
    echo "PUBLIC_URL=$url"; return 0
  fi
  say "starting app on :$APP_PORT"; remote start
  check_public "$url"
  echo "PUBLIC_URL=$url"
}

cmd_restart() {
  local url; url=$(public_url); upload_tooling "$url"; remote start; check_public "$url"; echo "PUBLIC_URL=$url"
}

case "${1:-deploy}" in
  deploy) cmd_deploy ;;
  restart) cmd_restart ;;
  run) shift; [ $# -gt 0 ] || die "usage: $0 run <command...>"
       rexec "bash $RDEPLOY/luxor_remote.sh run $(printf '%q ' "$@")" ;;
  warm) remote warm ;;
  stop) remote stop ;;
  rollback) remote rollback; cmd_restart ;;
  verify) preflight; ensure_sandbox; upload_tooling "$(public_url)"; remote verify ;;
  status) lx sandbox get "$SANDBOX" 2>&1 | head -n 20; remote status; lx sandbox ports --session "$SANDBOX" 2>/dev/null ;;
  logs) rexec "tail -n ${LINES_N:-80} $RDEPLOY/logs/app.log" ;;
  url) public_url ;;
  ssh) lx sandbox ssh "$SANDBOX" ;;
  down)
    [ "${2:-}" = "--yes" ] || die "this terminates $SANDBOX and deletes its disk + preview URLs; rerun: $0 down --yes"
    lx sandbox terminate "$SANDBOX" ;;
  *) sed -n '2,36p' "$0"; exit 2 ;;
esac
