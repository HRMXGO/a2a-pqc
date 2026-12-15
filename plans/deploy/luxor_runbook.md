# Luxor sandbox deployment runbook (A2A_PQC)

Owner: LUXTR (deployment). Scope: `deploy/` and `plans/deploy/` only. Implementer: AGYBLD (Caption Desk,
`plans/codex/a2a_market_build_state_20261215_121457.md`, handoff `plans/codex/a2a_market_handoff_20261215_121457.md:195-205`).

Status 14:32 PST, 2026-12-15: **P8 deployed and verified.** The sandbox serves the final frozen green SHA
`4fb01392217850d374e5ba9fd12cdd437ac36224` (Trail #19, FIX5/6/7/11/12 included) as `python -m market serve`
on `MARKET_RUN=stage`. Every public-URL check passed; see "P8 final results" below.

## Live deployment

| Item | Value |
|---|---|
| Public URL | https://onpc6orhoecjhrkcs26levhc6nbzw2fg--ednmwp.us.sb.luxor.sh (`GET /health` is open; the page and API need demo Basic Auth) |
| Release | `4fb01392217850d374e5ba9fd12cdd437ac36224` (final frozen green, Trail #19), `MARKET_RUN=stage` |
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

### Demo login (HTTP Basic Auth)

`market serve` refuses to bind `0.0.0.0` without `MARKET_DEMO_PASSWORD`. The local `.env` has only the six
provider keys, so the deploy appends a second private file, `deploy/.env.luxor`. It is mode 600, gitignored
by `.env.*`, and generated with `secrets.token_urlsafe(18)`. It holds `MARKET_DEMO_USER=producer` and
`MARKET_DEMO_PASSWORD`. Only `GET /health` is anonymous. To read the password locally, without it reaching
any log, run `grep MARKET_DEMO_PASSWORD deploy/.env.luxor` yourself. Through the Luxor edge (HTTP/2), an
anonymous request gets `401` with `www-authenticate: Basic realm="Caption Desk"`, so browsers show a login
prompt.

### P8 switch procedure (the app needs `init` before `serve`: `not_initialized: Missing trust leaf`)

```bash
export START_CMD='exec python -m market serve' EXPECT_APP=caption-market APP_EXTRA_ENV='MARKET_RUN=stage'
export DEPLOY_REF=<frozen green sha>
NO_START=1 deploy/luxor_deploy.sh            # release + deps + .env/.env.luxor + MiniLM warm; app left stopped
deploy/luxor_deploy.sh run python -m market --json check-config   # booleans only
deploy/luxor_deploy.sh run python -m market init                  # keys + TLS leaves for broker/mint/pine
deploy/luxor_deploy.sh run python -m market load                  # ONCE: live Cognee writes (Anthropic)
deploy/luxor_deploy.sh run python -m market load-build            # reviewed build excerpt
deploy/luxor_deploy.sh restart               # serve; public /health must say app=caption-market
python3 -I deploy/luxor_verify_app.py "$(deploy/luxor_deploy.sh url)" anon page buy feedback buy:Pine \
  restart-buyer buy:Pine cut restore buy:Pine build:01M9XPYBVCY5ZFYDPGT8AR18EP
```

The `cut` step expects fail-closed `HTTP 503`, `status=error`, `reason_code=memory_disconnected`; `409/refused`
is reserved for `no_eligible_seller` (v2.1:150; corrected with AGYBLD at P8).

`deploy/luxor_verify_app.py` reads the Basic Auth credentials from `deploy/.env.luxor`, never prints them,
and sends `Origin: <public URL>` and `X-Caption-Desk: 1` on API writes, as the browser does. If anything
breaks, `deploy/luxor_deploy.sh rollback` returns to the previous release, and
`DEPLOY_REF=<last green sha> deploy/luxor_deploy.sh` redeploys a known-good commit.

### P8 log

| PST | Event |
|---|---|
| 14:14 | AGYBLD named `fa6f4c8` (Trail #13) as the frozen green SHA. `NO_START=1` deploy of `fa6f4c8`: 33 files, MiniLM warm from cache in 0.3 s. `check-config` OK; `init` gave `stage` initialized. |
| 14:15:05 | `market load` started on `stage`. |
| 14:15:32 | HOLD from AGYBLD, relaying the coordinator: FIX5/6/7/11/12 merge around 14:50 and the final SHA must wait for them. |
| ~14:16 | Load killed before it finished; `load-build` never ran. The partial `stage` state was moved aside, not deleted, as `~/state/stage.aborted-fa6f4c8-221612` and `~/state/cognee/{system,data,cache,logs}/stage.aborted-fa6f4c8-221612`. The URL serves `fa6f4c8` on `MARKET_RUN=rehearsal` (never loaded) until the final SHA. |
| 14:28 | AGYBLD named the final frozen green SHA `4fb0139` (Trail #19). `NO_START=1` deploy: 39 files, deps unchanged, MiniLM warm in 0.3 s. `stage` was confirmed empty before `init`. |
| 14:29 | `check-config` OK, with all booleans true and no values printed. `init` gave `stage` initialized (broker/mint/pine). |
| 14:29-14:30 | The single live `load` took 38 s, exit 0 (`status loaded`, offers `c1ce90bf…`, rules `9714f544…`, verified evidence edges). `load-build` took 21 s: `caption_build_v1` `53a6a2e7…`, checkpoint `01M9XPYBVCY5ZFYDPGT8AR18EP`. |
| 14:30:35 | `restart`: public `/health` returned `app=caption-market`, `run=stage`, `buyer_pid 5502`. |
| 14:30-14:32 | Public-URL verifier: every step PASS (table below). |

### P8 final results (public URL, release `4fb0139`, `MARKET_RUN=stage`)

Verifier: `python3 -I deploy/luxor_verify_app.py <url> ...`. It ran locally against
https://onpc6orhoecjhrkcs26levhc6nbzw2fg--ednmwp.us.sb.luxor.sh, and every step passed.

| Check | Result |
|---|---|
| Anonymous access | `/health` 200 `app=caption-market`; `GET /` 401 with a Basic challenge; `POST /api/buy` 401 |
| HTTPS page | Authenticated `GET /` 200 in 104-139 ms, title "Caption Desk", CSP present, `style.css` and `app.js` 200 |
| Purchase before the correction | `POST /api/buy` hired **Mint**, 200 in 14.4 s (first, cold recall). Badges `hop1_group=X25519MLKEM768`, `hop2_group=X25519MLKEM768`, `group_source=handshake_probe`. |
| Producer correction | `POST /api/feedback {"mode":"speakers","cap":5}` returned 200 in 8.5 s (live F1 write) |
| Purchase after the correction | Hired **Pine**, 200 in 0.9 s, both hops X25519MLKEM768 |
| Restart buyer (button API) | Buyer PID **5502 -> 5834**; the fresh recall picks Pine; the next purchase hired **Pine** in 1.0 s |
| Real full-server restart | The supervisor process group was killed and respawned: server PID **5495 -> 6052**, buyer 6059. No `load` was run. `/health` was OK within seconds and the page loads. The purchase hired **Pine** (14.6 s, cold), so memory survived. |
| Cut Cognee | `cognee-access {connected:false}` returned 200, then the purchase returned **HTTP 503 `memory_disconnected`** in 111 ms (fails closed, no order) |
| Restore Cognee | `cognee-access {connected:true}` returned 200; the purchase hired **Pine** in 1.0 s |
| Ask about our build | `POST /api/build-answer` returned 200 in 2.9 s with `checkpoint_id=01M9XPYBVCY5ZFYDPGT8AR18EP` |
| No orphaned processes (FIX7) | After the restart, every app process is in the supervisor's single process group 6042: serve, three peers, buyer-worker and multiprocessing helpers |
| SCA gate (Python 3.13, sandbox) | `uv pip freeze` of the app venv gave 170 packages. `pip-audit 2.10.1 -r frozen --no-deps --disable-pip` with the documented 4 `--ignore-vuln` returned "No known vulnerabilities found, 4 ignored", exit 0. The control run without the flags finds only `orjson 3.13.0` PYSEC-2026-4403/4404/4405/4406. `uv pip check`: all compatible. |
| dlt JSON backend (Linux) | The app memory path imports `dlt.common.json._orjson` 0 times and `_simplejson` once |
| Footprint | Disk 4.4 of 9.8 GB used; Cognee `stage` 9.7 MB; models 88 MB. Credits $99.66 left, $0 paid, $0.33 spent. |

**TLS leaf rotation (FIX5).** TLS leaves live 48 h. `serve` refuses to start, with `tls_leaf_expired`, once
any leaf has less than 1 h left. The `stage` leaves were issued at 14:29 PST and expire around 14:29 PST on
Dec 17, after the sandbox's 24 h timeout. If they ever need rotating:
`deploy/luxor_deploy.sh stop && deploy/luxor_deploy.sh run python -m market init --rotate-tls && deploy/luxor_deploy.sh restart`.

**Leftovers, kept on purpose and safe to delete after the demo:**
- `~/state/*/stage.aborted-fa6f4c8-221612`, the load aborted on hold
- the `rehearsal` run (never loaded)
- `~/.deploy/auditvenv`, the SCA tooling, kept out of the app venv

### App compatibility with the supervisor env (checked against `market/memory.py` and `market/web.py`)

- `resolve_run_paths` appends `MARKET_RUN` once to our roots. With `MARKET_RUN=stage`, Cognee lands in
  `~/state/cognee/{system,data,cache,logs}/stage` and the run dir is `~/state/stage`. All of it is persistent.
- `configure_cognee_env` replaces our `COGNEE_ENV_FILE` with its own empty 0600 per-run file. It sets
  `DLT_USE_JSON=simplejson` itself (Trail #12).
- The env guard rejects `DB_*`, `VECTOR_DB_*`, `GRAPH_DATABASE_*`, `LLM_ENDPOINT`, `SSLKEYLOGFILE` and
  similar keys. The supervisor exports none of them.
- The POST origin check accepts `MARKET_ORIGIN`/`PUBLIC_ORIGIN`. The supervisor sets both to the preview URL.

### Rehearsal on `cc12135` (14:07-14:12 PST, `MARKET_RUN=rehearsal`, no `load`, so no Anthropic calls)

| Check | Result |
|---|---|
| First `deploy` with `START_CMD` | The supervisor restart-looped with `not_initialized`, so `NO_START` was added |
| `check-config` | `status ok`, `llm_provider anthropic`, `llm_model anthropic/claude-opus-5-5`, `has_llm_api_key true` |
| `init` | `{"roles": ["broker","mint","pine"], "status": "initialized"}` |
| `restart` | Public `/health` returned `app=caption-market`, `run=rehearsal`, `buyer_pid 4011`, `memory_connected true` within 4 s |
| `anon` | `/health` 200, anonymous `GET /` 401 with a Basic challenge, anonymous `POST /api/buy` 401 |
| `page` | Authenticated `GET /` 200 in 130 ms with title and CSP; `/static/style.css` and `/static/app.js` 200 |
| TLS stack | uv Python 3.13.14 links OpenSSL 3.5.7. Its default TLS 1.3 groups include X25519MLKEM768, but Python 3.13 cannot set groups explicitly. The negotiated group shows on the order badge. |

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
