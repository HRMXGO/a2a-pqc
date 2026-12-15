# Luxor sandbox deployment runbook (A2A_PQC)

Owner: LUXTR (deployment). Scope: `deploy/` and `plans/deploy/` only. Implementer: AGYBLD (Caption Desk,
`plans/codex/a2a_market_build_state_20261215_121457.md`, handoff `plans/codex/a2a_market_handoff_20261215_121457.md:195-205`).

Status 12:38 PST, 2026-12-15: steps 1-4 done. A public HTTPS `/health` has worked since 12:33. The
sandbox runs the deploy smoke app on release `0b9affd`. The switch to `python -m market serve` is
waiting for AGYBLD's P8 integration (15:30-15:50).

## Live deployment

| Item | Value |
|---|---|
| Public URL | https://onpc6orhoecjhrkcs26levhc6nbzw2fg--ednmwp.us.sb.luxor.sh (`GET /health`) |
| Sandbox | name `a2a-pqc`, id `01a27b66-4b4d-77e6-985c-061f3aafe62a`, 2 vCPU / 4096 MB / 10 GiB, created 12:30 PST |
| Lifetime | `timeout_at` 2026-12-16 20:30 UTC (24h, not sticky). After that it pauses, keeping disk and memory. |
| Credits | $100.00 in event credits and $0 paid at 12:30. Spend was $0.02 by 12:37. No payment, top-up or upgrade. |
| Guest | Ubuntu 24.04.5 x86_64, user `tenki`, HOME `/home/tenki`, system Python 3.12.3, `uv` preinstalled. The venv uses uv Python 3.13.14. |
| Verified | cognee 1.6.13 installs and imports; `cognee[anthropic]==1.6.13` comes from requirements. MiniLM is warm: 384 dims, 87 MB in `~/state/models`. Disk is 4.4 of 9.8 GB used. |

### Network: `RESTRICTED` (`NEVER_PURCHASED`) is an allowlist, not a block

These hosts were verified from inside the sandbox:

| Host | Result |
|---|---|
| pypi.org (and package downloads) | 200 |
| github.com, including uv's Python download | 200 |
| api.anthropic.com | 405 to GET, so it is reachable |
| huggingface.co | 307 to `us.aws.cdn.hf.co`. The full 90 MB `model.onnx` downloaded (200). |
| api.openai.com | 401, reachable |
| example.com | does not resolve |

A host that is not on the allowlist fails DNS. Test a new host before relying on it:
`luxor sandbox exec --session a2a-pqc -c 'curl -sS -o /dev/null -w %{http_code} https://HOST'`.
Full network access needs a credit purchase, which is the coordinator's decision, not ours.

## Commands (from the repo root, on the Mac)

```bash
deploy/luxor_deploy.sh                 # deploy: release HEAD, install, inject .env, warm model, start, check, print PUBLIC_URL
deploy/luxor_deploy.sh status          # release SHA, supervisor, local health, state/model/disk sizes, preview URL
deploy/luxor_deploy.sh logs            # tail ~/.deploy/logs/app.log (LINES_N=200 for more)
deploy/luxor_deploy.sh restart         # rewrite app.conf from current env vars and restart; no sync, no .env refresh
deploy/luxor_deploy.sh stop            # stop the app (before CLI init/load: single Cognee owner)
deploy/luxor_deploy.sh run CMD...      # one-off command in ~/app with the app's exact env
deploy/luxor_deploy.sh rollback        # previous release back + restart; ~/state untouched
deploy/luxor_deploy.sh warm            # re-download/load MiniLM into ~/state/models (0.1 s when cached)
deploy/luxor_deploy.sh verify          # Python, egress (pypi/anthropic/huggingface/github), cognee import, warmup
deploy/luxor_deploy.sh url | ssh
```

Each run of `deploy` does the following, in about 10 s once the venv is warm:

1. Checks the login (`luxor auth token`) and prints the balance.
2. Creates the sandbox if it is missing, resumes it if it is paused, or reuses it.
3. Gets the preview URL for :8000, reusing an existing one, before the app starts.
4. Uploads `deploy/luxor_remote.sh` and `~/.deploy/app.conf`.
5. Builds the release with `git archive DEPLOY_REF` (default HEAD). It holds committed files only, minus
   `plans/`, agent config directories and any `.env*` except `.env.example`.
6. Uploads the release and swaps it into `~/app`, keeping the old one at `~/app.prev`.
7. Uploads the local `.env` to `~/.deploy/app.env` (mode 600).
8. Installs `requirements.txt` with `uv pip`, plus `-e .` if there is a `pyproject.toml`.
9. Runs `warm`, then `start`. The app runs under a detached (`setsid`) supervisor loop that restarts it if
   it exits.
10. Waits for local health, then public health (up to 120 s).

Uncommitted changes are not deployed. Commit first, or set `DEPLOY_REF=<sha>`.

## Agreed app interface (AGYBLD handoff:195-205)

| Setting | Value |
|---|---|
| `START_CMD` | `exec python -m market serve`, run from `~/app` with `~/venv` first on PATH (`~/app/.venv` links to it) |
| Port and health | `APP_PORT=8000`, `HEALTH_PATH=/health` |
| Health check | `EXPECT_APP=caption-market`. Any non-smoke deploy also fails if `/health` still says `app=deploy-smoke`. |
| Python | `PYTHON_VERSION=3.13` |
| Supervisor exports | `HOST=0.0.0.0`, `PORT`, `APP_STATE_DIR=/home/tenki/state`, `SYSTEM_ROOT_DIRECTORY`, `DATA_ROOT_DIRECTORY`, `COGNEE_LOGS_DIR`, `FASTEMBED_CACHE_PATH`, `HF_HOME`, `PUBLIC_ORIGIN` and `MARKET_ORIGIN` (both set to the public URL) |
| Non-secret extras | `APP_EXTRA_ENV='MARKET_RUN=stage'` |
| Secrets | The local `.env` (provider keys and the coordinator's `LLM_*`/`EMBEDDING_*` settings) is parsed with python-dotenv and exported into the app process. Values are never printed. Keys that are local paths are stripped from the copy: the Cognee roots, `COGNEE_ENV_FILE`, `FASTEMBED_CACHE_PATH`, `HF_HOME` and `APP_STATE_DIR`. |
| `COGNEE_ENV_FILE` | Points at the empty `~/.deploy/cognee.env` (mode 600). Cognee 1.6.13 loads a dotenv with override=True, so no dotenv may override the roots. `~/app/.env` does not exist. |
| Exposure | Only :8000 is exposed. The preview URL is public, though unguessable: an anonymous GET answered 200 and Luxor adds no auth layer. So the app must enforce its own auth. Per v2.1, only `GET /health` is unauthenticated. |

Switching to the app at P8. This is the same env for `deploy`, `run` and `restart`:

```bash
export START_CMD='exec python -m market serve' EXPECT_APP=caption-market APP_EXTRA_ENV='MARKET_RUN=stage'
deploy/luxor_deploy.sh                       # releases HEAD; app.conf now has START_CMD + MARKET_ORIGIN
deploy/luxor_deploy.sh stop                  # single memory owner while bootstrapping
deploy/luxor_deploy.sh run python -m market init
deploy/luxor_deploy.sh run python -m market load
deploy/luxor_deploy.sh run python -m market load-build    # after the reviewed build excerpt exists
deploy/luxor_deploy.sh restart               # serve again; health must say app=caption-market
```

If the first `deploy` of the app fails its health check because the state is not loaded yet, run the
`stop`/`run`/`restart` sequence above. If anything breaks, `deploy/luxor_deploy.sh rollback` returns to
the previous release, or `DEPLOY_REF=<last green sha> deploy/luxor_deploy.sh` redeploys a known-good commit.

## Persistence of Cognee data and the model cache (memory demo)

All runtime data lives in one folder, `/home/tenki/state`, which is outside the release directories:

```
~/state/cognee/system     SYSTEM_ROOT_DIRECTORY (relational DB, graph, vectors)
~/state/cognee/data       DATA_ROOT_DIRECTORY (ingested raw data)
~/state/cognee/logs       COGNEE_LOGS_DIR
~/state/models/fastembed  FASTEMBED_CACHE_PATH (Cognee's FastembedEmbeddingEngine uses it first)
~/state/models/huggingface HF_HOME
~/state/<app files>       APP_STATE_DIR for the app (e.g. per-MARKET_RUN roots)
```

The probe `deploy/cognee_persistence_check.py write|read` uses `cognee.add` and `list_datasets` and needs
no LLM key. Results:

| Event | Cognee data | Model cache | Evidence |
|---|---|---|---|
| New process (CLI then server, or a server restart) | kept | kept | probe wrote with pid 2440, then read with pids 2530, 2880 and 3031 |
| App restart (`restart`, supervisor respawn) | kept | kept | probe read after restart; rewarm took 0.1 s with no download |
| Redeploy (new release swapped in, deps reinstalled) | kept | kept | probe read with pid 2683 after a redeploy |
| `rollback` | kept | kept | probe read with pid 3031 after a rollback |
| Sandbox pause/resume, or the 24h timeout (which pauses) | kept, per docs: "memory and durable filesystem state" | kept | not tested live, to protect the URL |
| `luxor sandbox snapshot create` then restore | disk kept; `/tmp` cleared | kept, because it is not in `/tmp` | per docs, not tested |
| `down --yes` (terminate) | **lost** | lost | unless `VOLUME_ID` was mounted at `~/state` at create time |

Optional hardening against termination costs storage credits ($0.20/GiB/month), so it has not been done.
To set it up:

1. Run `luxor sandbox volume create --name a2a-pqc-state --size 2GiB`.
2. Recreate the sandbox with `VOLUME_ID=<id> deploy/luxor_deploy.sh`, so the volume is mounted at
   `~/state`.

A volume cannot be added to `~/state` of the running sandbox without hiding the current data.

## Limits

- Billing rule: free or event credits only. Never top up, upgrade, buy, or add a payment method; adding
  one turns on a $20 auto-reload. If `billing balance` drops near $5, or any command asks to purchase,
  stop and tell the coordinator.
- The sandbox costs about $0.17/hour at list price, so roughly $1.50 through the demo. Disk above 5 GiB
  costs a negligible amount.
- Lifetime: 24h from 12:30 PST. Commands do not extend it. The CLI has no `extend` command; it would
  need the API.
- A new sandbox gets a new preview URL. Terminating a sandbox deletes its preview URLs. Reserved slugs
  are only on Growth or higher plans.
- `luxor sandbox exec` holds the call open until both streams close. The scripts detach the supervisor
  with `setsid` and redirect all of its I/O.
- `luxor sandbox write` paths are rooted at `/home/tenki`. The release goes up as base64; the 12-file
  release is a few hundred KB.

## Teardown (after the demo, coordinator's call)

```bash
deploy/luxor_deploy.sh status                       # record the final release SHA first
luxor sandbox cost a2a-pqc                          # spend so far (list price before credits)
deploy/luxor_deploy.sh down --yes                   # terminate: deletes disk, ~/state and preview URL
luxor sandbox list; luxor sandbox volume list; luxor sandbox preview-url list   # confirm nothing remains
```

Nothing else bills. No volumes, snapshots or extra preview URLs were created.
