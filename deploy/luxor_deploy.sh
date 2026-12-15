#!/usr/bin/env bash
# Deploy this repo to a Luxor sandbox (luxor.ai) and print its public HTTPS URL.
#
# Usage: deploy/luxor_deploy.sh [deploy|verify|restart|status|logs|url|ssh|down --yes]
#   deploy   (default) ensure sandbox -> sync repo -> install deps -> inject .env -> start app -> expose -> check
#   verify   step-3 platform checks in the sandbox (Python, outbound HTTPS, cognee install/import)
#   restart  restart the app only (no sync/install)
#   status   sandbox + app status;  logs: tail the app log;  url: print the public URL
#   down     terminate the sandbox (needs --yes; deletes its disk and preview URLs, NOT a mounted volume)
#
# Config (env vars, all optional):
#   APP_MODULE     uvicorn target, e.g. a2a_pqc.web:app   (default: deploy.smoke_app:app)
#   START_CMD      full start command instead of uvicorn, run from the repo root; must serve plain HTTP on
#                  0.0.0.0:$PORT (env PORT/HOST are set), e.g. '.venv/bin/python -m a2apqc serve'
#   APP_PORT       port the app listens on (8000);  HEALTH_PATH (/health)
#   ENV_FILE       local dotenv to inject (default: <repo>/.env); never committed, never put in the bundle
#   PYTHON_VERSION Python for the venv, 3.12-3.14 (default 3.13; Cognee 1.6.x needs <3.15)
#   SANDBOX_NAME   (a2a-pqc)  MAX_DURATION (24h)  CPU (2)  MEMORY_MB (4096)  DISK_GB (10)
#   VOLUME_ID      optional Luxor volume mounted at /home/tenki/state at create (Cognee data survives
#                  sandbox termination; storage bills $0.20/GiB/month from credits)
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
ENV_FILE=${ENV_FILE:-$REPO_ROOT/.env}
VOLUME_ID=${VOLUME_ID:-}
RHOME=/home/tenki
RDEPLOY=$RHOME/.deploy

say() { printf '\033[1m==>\033[0m %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
lx() { "$LUXOR" "$@"; }
rexec() { lx sandbox exec --session "$SANDBOX" -c "$1"; }
remote() { rexec "PYTHON_VERSION=$PYTHON_VERSION bash $RDEPLOY/luxor_remote.sh $*"; }
first_url() { grep -oE 'https://[A-Za-z0-9._~:/?#@!$&()*+,;=%-]+' | head -n1 | sed -E 's#/+$##'; }

preflight() {
  [ -x "$LUXOR" ] || die "luxor CLI not found (set LUXOR=/path/to/luxor)"
  lx auth token >/dev/null 2>&1 || die "luxor is not logged in: run 'luxor login' (or 'luxor login --no-browser')"
  say "credits: $(lx billing balance 2>&1 | tr '\n' ' ' | sed 's/  */ /g')"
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

upload_tooling() {
  rexec "mkdir -p $RDEPLOY/logs $RHOME/app $RHOME/state" >/dev/null
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/luxor_remote.sh" --data-file "$REPO_ROOT/deploy/luxor_remote.sh" >/dev/null
  local conf; conf=$(printf 'APP_MODULE=%q\nSTART_CMD=%q\nAPP_PORT=%q\nHEALTH_PATH=%q\n' \
    "${APP_MODULE:-deploy.smoke_app:app}" "$START_CMD" "$APP_PORT" "$HEALTH_PATH")
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/app.conf" --data "$conf" >/dev/null
}

sync_repo() {
  local tmp; tmp=$(mktemp -d)
  # Tracked + untracked-not-ignored files only (git ignore rules keep .env/.venv out); .env* are skipped again
  # explicitly (except .env.example) so a secret can never ride in the bundle.
  python3 - "$REPO_ROOT" "$tmp/bundle.tgz" <<'PY'
import os, re, subprocess, sys, tarfile
root, out = sys.argv[1], sys.argv[2]
names = subprocess.run(["git", "-C", root, "ls-files", "-co", "--exclude-standard", "-z"],
                       capture_output=True, check=True).stdout.decode().split("\0")
secret = re.compile(r"(^|/)\.env(\.(?!example$)[^/]*)?$")
n = 0
with tarfile.open(out, "w:gz") as t:
    for f in sorted(set(names)):
        p = os.path.join(root, f)
        if f and not secret.search(f) and os.path.isfile(p) and not os.path.islink(p):
            t.add(p, arcname=f); n += 1
print(f"bundled {n} files, {os.path.getsize(out)} bytes", file=sys.stderr)
PY
  base64 <"$tmp/bundle.tgz" >"$tmp/bundle.tgz.b64"
  lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/bundle.tgz.b64" --data-file "$tmp/bundle.tgz.b64" >/dev/null
  if [ -f "$ENV_FILE" ]; then
    say "injecting $(basename "$ENV_FILE") -> $RDEPLOY/app.env (mode 600, linked as ~/app/.env)"
    lx sandbox write --session "$SANDBOX" --path "$RDEPLOY/app.env" --data-file "$ENV_FILE" >/dev/null
  else
    say "no $ENV_FILE found; app starts without secrets (create it locally; it is gitignored)"
  fi
  rm -rf "$tmp"
  remote unpack
}

public_url() { # existing exposure for APP_PORT, else create one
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
  if [ -z "$url" ]; then
    url=$(lx sandbox expose "$APP_PORT" --session "$SANDBOX" --json 2>&1 | first_url || true)
  fi
  [ -n "$url" ] || die "could not get a public URL for port $APP_PORT (see: luxor sandbox ports --session $SANDBOX)"
  printf '%s\n' "$url"
}

check_public() {
  local url=$1 body
  for _ in $(seq 1 30); do
    if body=$(curl -fsS -m 10 "$url$HEALTH_PATH" 2>/dev/null); then say "public health OK: $body"; return 0; fi
    sleep 2
  done
  die "public $url$HEALTH_PATH did not answer (local app may be fine: deploy/luxor_deploy.sh status)"
}

cmd_deploy() {
  preflight; ensure_sandbox; upload_tooling
  say "syncing repo"; sync_repo
  say "installing deps (Python $PYTHON_VERSION)"; remote install
  say "starting app on :$APP_PORT"; remote start
  local url; url=$(public_url); check_public "$url"
  echo "PUBLIC_URL=$url"
}

case "${1:-deploy}" in
  deploy) cmd_deploy ;;
  verify) preflight; ensure_sandbox; upload_tooling; remote verify ;;
  restart) upload_tooling; remote start; url=$(public_url); check_public "$url"; echo "PUBLIC_URL=$url" ;;
  status) lx sandbox get "$SANDBOX" 2>&1 | head -n 20; remote status; lx sandbox ports --session "$SANDBOX" ;;
  logs) rexec "tail -n ${LINES_N:-80} $RDEPLOY/logs/app.log" ;;
  url) public_url ;;
  ssh) lx sandbox ssh "$SANDBOX" ;;
  down)
    [ "${2:-}" = "--yes" ] || die "this terminates $SANDBOX and deletes its disk + preview URLs; rerun: $0 down --yes"
    lx sandbox terminate "$SANDBOX" ;;
  *) sed -n '2,24p' "$0"; exit 2 ;;
esac
