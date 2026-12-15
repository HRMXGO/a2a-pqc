# Phase 8 · LUXTR Integration Contract Verification & Frozen Green Release SHA

- **Timestamp:** 2026-12-15 14:11:47 PST (1 hour 18 minutes ahead of 15:30 PST feature freeze)
- **Implementer:** Antigravity (`AGYBLD`, Gemini 4 Neon XHigh, session `449c68f2-fb71-4dfb-ae8e-53869b911dd9`)
- **Branch / Trail:** `cd/p8-freeze-luxor` → [Trail #13](https://entire.com/et/a2a-pqc/-/trails/13) (`01M9XW93KFAB8J5S1BAMF5581G`, code commit `a983f88`)
- **Base merged before P8:** `cc1213511f803b0f02067aa8f11255f17bc2ca23` (Trail #12 `DLT_USE_JSON=simplejson` switch + `tests/test_orjson_advisory.py`)
- **LUXTR deploy commits integrated in branch:** `0be1acc` (`deploy/luxor_deploy.sh` `EXTRA_ENV_FILE`/`NO_START`, `deploy/luxor_verify_app.py`), `2cd5a16` (`plans/deploy/luxor_runbook.md` P8 procedure & rehearsal evidence), and `0ffa24c` (verifier `cut` aligned to HTTP `503`/`memory_disconnected` + `build:01M9XPYBVCY5ZFYDPGT8AR18EP` checkpoint step)

## 1. Scope & Files Changed (AGYBLD-owned only)

- `market/peers.py`:
  - Scrubbed `MARKET_DEMO_PASSWORD` and `MARKET_DEMO_USER` from the `buyer-worker` child process environment (defense-in-depth: only the web front-end holds the HTTP Basic Auth secret; peers already run under `minimal_peer_env` with zero secrets).
  - Raised `BuyerWorkerController._rpc_unlocked` default pipe timeout from `95.0s` to `125.0s` (strictly greater than `WRITE_TIMEOUT_S + READ_TIMEOUT_S = 120.0s`) so live Anthropic Opus 5.5 + Cognee `feedback` writes on Luxor's 2 vCPU sandbox never hit a premature pipe timeout.
- `tests/test_luxor_contract.py`:
  - Empirically verifies the exact Luxor supervisor environment contract (`APP_STATE_DIR`, `SYSTEM_ROOT_DIRECTORY`, `DATA_ROOT_DIRECTORY`, `COGNEE_LOGS_DIR`, `FASTEMBED_CACHE_PATH`, `HF_HOME`, `COGNEE_ENV_FILE`, `HOST=0.0.0.0`, `PORT=8000`, `PUBLIC_ORIGIN`, `MARKET_ORIGIN`, `MARKET_RUN=stage`, `MARKET_DEMO_PASSWORD`):
    - Per-run path resolution appends `stage` once (idempotent on re-resolution); `configure_cognee_env` overrides `COGNEE_ENV_FILE` to per-run `0600` empty file, preserves `FASTEMBED_CACHE_PATH`/`HF_HOME`, sets `DLT_USE_JSON=simplejson`.
    - `create_web_app` fails closed (`auth_required`) on `0.0.0.0` without `MARKET_DEMO_PASSWORD`; with password, anonymous `GET /health` returns `200` (`app="caption-market"`), anonymous `GET /` & `POST /api/buy` return `401` (`WWW-Authenticate: Basic realm="Caption Desk"`), authenticated page + assets return `200` + CSP, configured Luxor `Origin` + `X-Caption-Desk: 1` passes while foreign `Origin` returns `403`, and Cut Cognee `POST /api/buy` fails closed with `503 memory_disconnected`.
    - Verifies `BuyerWorkerController` scrubs `MARKET_DEMO_PASSWORD`/`MARKET_DEMO_USER` from the worker child and verifies a real `python -m market serve` subprocess under Luxor-shaped env vars exits cleanly (`0`) on `SIGTERM`.
- `README.md`: updated offline/multi-process suite counts (110 passed, 90.99% cov, `DLT_USE_JSON=simplejson` + Luxor contract verified).
- `plans/codex/a2a_market_build_state_20261215_121457.md` and this report.
- **Boundary respected:** `deploy/` and `plans/deploy/` were NOT edited by AGYBLD (exclusively owned by LUXTR).

## 2. Agreed LUXTR Integration Contract (`plans/deploy/luxor_runbook.md`)

Verified point-by-point with LUXTR (including LUXTR's live Linux rehearsal on `cc12135` under `MARKET_RUN=rehearsal`, Python 3.13.14 / OpenSSL 3.5.7):

| Contract Item | Verified Setting / Behavior |
|---|---|
| Start command | `START_CMD='exec python -m market serve'` from `~/app` (`~/venv` first on `PATH`) |
| Health check | `GET /health` unauthenticated -> `200`, `{"status": "ok", "app": "caption-market", "run": "stage", "buyer_pid": <int>, "memory_connected": true}` (`EXPECT_APP=caption-market`) |
| Persistent state root | `APP_STATE_DIR=/home/tenki/state`, `MARKET_RUN=stage` -> `~/state/stage/` + `~/state/cognee/{system,data,cache,logs}/stage/` + `~/state/models/{fastembed,huggingface}` |
| Public auth & origin | `HOST=0.0.0.0` requires `MARKET_DEMO_PASSWORD` (injected privately via `deploy/.env.luxor` -> `~/.deploy/app.env` mode `0600`); `MARKET_ORIGIN` & `PUBLIC_ORIGIN` set to the Luxor preview URL (not recorded in the repo; open it via the deploy operator; protected by demo Basic Auth) |
| One-time bootstrap | `NO_START=1 deploy/luxor_deploy.sh` -> `run python -m market --json check-config` -> `run python -m market init` -> `run python -m market load` -> `run python -m market load-build` -> `deploy/luxor_deploy.sh restart` |
| Verifier alignment | Coordinated with LUXTR via Orca mail (`msg_cc1607da868c` / reply `msg_63d82ad444b9`); LUXTR patched `deploy/luxor_verify_app.py` at `0ffa24c` so `cut` asserts HTTP `503` + `status=error` + `reason_code=memory_disconnected` and added `build:01M9XPYBVCY5ZFYDPGT8AR18EP` (`POST /api/build-answer`) |
| Release tarball hygiene | Verified `git archive` bundle filter ships 31+ tracked files (all `market/`, `market/static/`, `data/`, `requirements*.txt`) and excludes `plans/`, `.entire/`, `.env*`, `.venv/`, `.market-state/` |

## 3. Exact Verification Commands & Results

```bash
.venv/bin/python -m pytest -q --ignore=tests/test_restart.py --cov=market --cov-report=term-missing --cov-fail-under=85
.venv/bin/python -m coverage json -o .market-state/coverage.json
.venv/bin/python -m bandit -r market -ll
.venv/bin/python -m pip_audit
.venv/bin/python -m pip check
git diff --check
APP_STATE_DIR="$(mktemp -d)" LLM_API_KEY=unused .venv/bin/python -X importtime -c \
  "from market.memory import MemoryAdapter, resolve_run_paths; MemoryAdapter(resolve_run_paths('verify'))._get_sdk()" \
  2>&1 | grep -c 'dlt.common.json._orjson'
```

- **Offline + multi-process loopback suite:** **110 passed in 7.58s** (includes Trail #12 `tests/test_orjson_advisory.py` and new `tests/test_luxor_contract.py`).
- **Coverage (every executable module >= 85%):** **90.99% total** (2287 stmts, 206 miss):
  - `market/__init__.py`: **100%** (3 stmts, 0 miss)
  - `market/__main__.py`: **88%** (160 stmts, 19 miss — subprocess CLI entrypoints exercised in child processes)
  - `market/buyer.py`: **98%** (248 stmts, 4 miss)
  - `market/memory.py`: **89%** (615 stmts, 66 miss — live SDK config reader / timeout / defensive guards)
  - `market/peers.py`: **87%** (529 stmts, 71 miss — defensive socket/process error branches)
  - `market/web.py`: **94%** (296 stmts, 19 miss)
  - `market/wire.py`: **94%** (436 stmts, 27 miss)
  - Static frontend assets (`market/static/{index.html,style.css,app.js}`): verified live in Orca Chromium desktop & `390×844` mobile in P7 (`0` console/CSP errors); not measured by `coverage.py`.
- **Bandit (`bandit -r market -ll`):** **0 issues** (Low: 0, Medium: 0, High: 0 across 3975 LOC; 3 explicit `# nosec B404/B603` annotations on allowlisted subprocess spawns).
- **`pip check`:** `No broken requirements found.`
- **`DLT_USE_JSON=simplejson` verification:** `dlt.common.json._orjson` import count = **`0`**; `simplejson==4.3.0` is a direct requirement of `dlt==1.30.0`.
- **`pip-audit`:** Same 4 unpatched upstream transitive advisories on `orjson==3.13.0` (`PYSEC-2026-4403..4406`, latest on PyPI, mitigated by Trail #12 `DLT_USE_JSON=simplejson` and zero `market/` usage; documented in `README.md` under *Dependency advisories*).
- **Live M1–M5 integration (`tests/test_restart.py`) & live browser proof:** Already verified green in P7 (`2a3d357`, Trail #11) with zero changes to `buyer.py`, `web.py`, `wire.py`, or `market/static/` since P7 (only Trail #12 `DLT_USE_JSON` and P8 `peers.py` 3-line worker env/timeout hardening).

## 4. Risks & Completion Status

- **Outstanding before 15:50 PST Delivery gate:** LUXTR deploys the frozen merged `origin/main` SHA to the live Luxor sandbox `a2a-pqc`, runs one-time `init` / `load` / `load-build` on `MARKET_RUN=stage`, runs `deploy/luxor_verify_app.py` against the public HTTPS URL, and reports `deployed: <sha> <url>`.
- **Session compaction disclosure:** This `AGYBLD` session underwent one context compaction before P8. Per `a2a_market_handoff_20261215_121457.md:212`, P8 completes cleanly at the phase boundary and awaits the coordinator's go (and decision on fresh terminal handoff) before starting queued post-P8 Cognee session-memory/notes work.
- **P8 verdict:** **GREEN — ready to freeze, merge P8 Trail into `main`, and hand frozen SHA to LUXTR.**
