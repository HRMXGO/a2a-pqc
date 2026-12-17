# Phase 6 Implementation Report — Deploy Tooling, Docs, and Final Gates

- **Timestamp:** 2026-12-16 18:00:35 America/Los_Angeles (PST, UTC-8)
- **Repository:** A2A SS Marketplace (`HRMXGO/a2a-pqc`, own repository)
- **Worktree:** `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`
- **Branch:** `cd/grocery-agents` (base commit `6195cca`)
- **Plan Used:** `plans/grocery/claude/grocery_agents_20261216_130419_v2.1.md` (§5.14, §5.15, F4, SD7, C9, C14, §12, §15, §18)
- **Approved Scope:** Full selected plan (P1–P6) + lane close-out chain (deployment to Luxor and paid live calls remain separate user goes).

## Implementation Summary

Implemented the offline Luxor deploy tooling updates, runbook notes, README documentation, and verified all §12 release gates without performing any live deployment or paid external call:

- **`deploy/luxor_remote.sh` (SD7, I13):**
  - Updated `cmd_run_state` to inspect `data/groceries.txt`, `groceries_loading.json`, `grocery_offers_dataset_id`, `grocery_expected_rule_count`, and `grocery_orders.json` (`delivered`), include F3 (`grocery_expected_rule_count > 1`) in `corrected=`, and print `groceries_available`, `groceries_attempted`, `groceries`, `grocery_rules`, and `grocery_delivered` strictly **after** `checkpoint=` so all existing field-order assertions remain adjacent.
- **`deploy/luxor_deploy.sh` (SD7, I13):**
  - Updated `cmd_bootstrap_run` to pass `--grocery-seed demo` to `init` for runs in `PROTECTED_RUNS` (random seed otherwise) and run `load-groceries` when `groceries_available=1` (before `load-build`, preserving SD5/I26 dataset isolation check).
  - Updated `cmd_switch_run` to refuse protected runs with `corrected=1` (`"already holds a correction (F1, F2 or F3)"`) and refuse protected runs with `grocery_delivered>0` (preserving Week 1 demo replay, I13).
- **`deploy/luxor_verify_app.py` (F4, AC-7):**
  - Updated `shown_offers` to print `$total week=W` for grocery rows (zero `"cr"`).
  - Updated `search` and `chat` `scored` checks to recognize grocery quotes alongside credit scores.
  - Guarded `purchase:QUERY[:SELLER]` when the selected offer has `deliverable_kind == "grocery_basket"`: exits 3 before any `POST /api/buy` on protected runs (even with `--allow-writes`) and requires `--allow-writes` elsewhere; sends `week` and `total` from the row's quote when allowed. Caption and contract `purchase:` steps remain read-only.
  - Extended `feedback` step modes with `organic|any` (`"product": "groceries"`).
  - Updated docstring to document why grocery purchases are treated as write steps.
- **`plans/deploy/luxor_runbook.md`:** Documented `load-groceries`, `--grocery-seed demo` for protected runs, F3 / `grocery_delivered` switch guards, grocery purchase write guard, and added the read-only verification step `chat:Veggies and fruit for the week, under $60:Corner`.
- **`README.md` (§5.15, C9, C14):**
  - Added the **"Third Product: Grocery Delivery (same marketplace)"** section covering the four stores, deterministic USD decision order, 4-week static flyer and per-run seed, scoped directory, `F3` versioned rules and pins, tap + confirmed voice read-back purchasing (§18), and static SVG logos.
  - Updated `Rule history` (`F3`, `B3`, `grocery_expected_rule_count`), chat product choices (`groceries`, F10), local demo setup commands, and **Verified Test, Security & Performance Evidence** with real measured counts, coverage, scoped directory latencies, and 10-role cluster start/RSS figures.
- **`tests/test_luxor_deploy_guards.py` & `tests/test_grocery_buyer.py`:**
  - Updated coupled assertions at lines 311 and 404 (`"(F1, F2 or F3)"`, SD7) while keeping lines 392 and 394 unchanged.
  - Added offline tests for `run-state` grocery fields after `checkpoint=`, F3 `corrected=1`, `switch-run` refusal on F3 and `grocery_delivered>0`, `bootstrap-run` `--grocery-seed demo` & `load-groceries` ordering, and verifier F4 / AC-7 grocery purchase write guard + `shown_offers`.
  - Added deterministic edge-case tests in `tests/test_grocery_buyer.py` for Harvest's zero-in-stock case (`("avocados",)`) and the distance tie-breaker (`("carrots", "oranges")`, Greenleaf 1.1 mi vs Harvest 2.5 mi at $15 each) to lock coverage deterministically above 95.27%.
  - Cleaned up 6 trailing EOF blank lines in previously modified test files so `git diff --check` passes cleanly.

## Files Changed

| File | Role | Lines Added / Removed |
|---|---|---:|
| `deploy/luxor_remote.sh` | `run-state` grocery fields after `checkpoint=`, F3 in `corrected` | +21 / -6 |
| `deploy/luxor_deploy.sh` | `bootstrap-run` `--grocery-seed demo` + `load-groceries`; `switch-run` F3 + `grocery_delivered>0` guards | +16 / -6 |
| `deploy/luxor_verify_app.py` | Grocery `shown_offers`, F4 `purchase:` write guard, `organic`/`any` feedback modes, docstring | +62 / -21 |
| `plans/deploy/luxor_runbook.md` | Grocery bootstrap, write-guard docs, and read-only chat verification step | +11 / -10 |
| `README.md` | Third Product: Grocery Delivery section, F10 chat choices, C9/C14 measured test/perf evidence | +31 / -7 |
| `tests/test_luxor_deploy_guards.py` | SD7 coupled updates + new SD7/I13/F4/AC-7 offline tests | +186 / -2 |
| `tests/test_grocery_buyer.py` | Deterministic zero-in-stock and distance tie-breaker tests | +13 / -0 |
| `tests/test_{chat_session,intent,pins,voice,voice_web,wire}.py` | Trailing EOF blank-line cleanup for `git diff --check` | +0 / -6 |

**Code size total (P6):** +141 / -50 deploy/doc lines; +199 / -8 test lines.

## Migration, Configuration, and Deployment Changes

Deploy tooling code and offline guards are updated and verified, with **zero live deployment, sandbox mutation, or paid API calls executed** (Luxor deployment remains a separate user go).

## Tests Run

1. **Targeted deploy guard suite:**
   ```sh
   /Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python -m pytest -v -p no:cacheprovider tests/test_luxor_deploy_guards.py
   ```
   Result: **30 passed**, 0 failed (3.51s).

2. **Full offline suite with coverage gate (§12):**
   ```sh
   /Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python -m pytest -q -p no:cacheprovider \
     --cov=market --cov-report=term-missing --cov-fail-under=85
   ```
   Result: **733 passed, 1 skipped**, 0 failed (28.46s).

3. **Security & hygiene gates (§12):**
   - `bandit -r market -ll`: **0 High, 0 Medium, 0 Low** across 10,712 LOC.
   - `pip check`: **`No broken requirements found.`**
   - `pip_audit --ignore-vuln PYSEC-2026-4403 --ignore-vuln PYSEC-2026-4404 --ignore-vuln PYSEC-2026-4405 --ignore-vuln PYSEC-2026-4406`: **`No known vulnerabilities found, 4 ignored`**.
   - `pytest -q -p no:cacheprovider tests/test_errors.py tests/test_no_personal_email.py`: **16 passed** (0.29s).
   - `git diff --check`: **clean** (exit 0, empty output).

## Coverage Gate

- **Command:** `pytest -q -p no:cacheprovider --cov=market --cov-report=term-missing --cov-fail-under=85`
- **Total coverage:** **95.27%** (gate: ≥ 95.19% baseline and ≥ 85% floor) — **PASS**.
- **Per-module coverage (all ≥ 90%; `market/groceries.py` ≥ 95%):**
  - `market/__init__.py`: **100%**
  - `market/groceries.py`: **100%** (163 stmts, 0 miss)
  - `market/chat_session.py`: **99%**
  - `market/contract_review.py`: **99%**
  - `market/intent.py`: **99%**
  - `market/pins.py`: **99%**
  - `market/session_memory.py`: **99%**
  - `market/voice.py`: **99%**
  - `market/buyer.py`: **98%**
  - `market/web.py`: **94%**
  - `market/wire.py`: **94%**
  - `market/peers.py`: **92%**
  - `market/__main__.py`: **91%**
  - `market/memory.py`: **91%**

## Performance and Latency

- **Method:** Re-ran `PYTHONPATH=. $PY tests/bench_directory.py` on the final P6 working tree (9 sellers provisioned, 400 calls after 30 warm-ups, 3× `PeerCluster.start` for 10 roles).
- **Results vs §9 baseline (`0.702 ms` 5-card directory, `0.180 s` 6-role cluster start):**
  - Unscoped 9 cards: p50 **1.211 ms** (p95 **1.327 ms**).
  - Scoped `captions` (3 cards): p50 **0.545 ms** (p95 **0.591 ms**, **1.29× faster** than baseline, **2.22× faster** than unscoped 9).
  - Scoped `contract review` (2 cards): p50 **0.450 ms** (p95 **0.494 ms**, **1.56× faster** than baseline, **2.69× faster** than unscoped 9).
  - Scoped `groceries` (4 cards): p50 **0.772 ms** (p95 **0.831 ms**, **1.57× faster** than unscoped 9).
  - Unmatched query registry pre-match: **1.891 µs** (**371× faster** than 0.702 ms baseline; exceeds 100× target).
  - Pure card check: **19.638 µs**; 8-item `quote()`: **1.699 µs**.
  - 10-role `PeerCluster.start`: **0.193, 0.192, 0.192 s** (median **0.192 s**); **52.4 MB** max RSS per peer (~**524.0 MB** across 10 processes, inside Luxor's 4096 MB sandbox).
- **Regression check:** Zero regression on any existing request path.

## Invariants Verified

- **I13 (fresh demo replay protected):** `bootstrap-run` passes `--grocery-seed demo` on protected runs, `run-state` tracks `grocery_delivered` and `F3` (`corrected=1`), and `switch-run` refuses protected runs with `corrected=1` or `grocery_delivered>0`.
- **SD7 (`run-state` field order & switch-run message):** Grocery fields follow `checkpoint=`; `tests/test_luxor_deploy_guards.py:392, 394` pass unchanged; `:311, 404` updated to `(F1, F2 or F3)`.
- **F4 / AC-7 (verifier grocery write guard):** Verified in `tests/test_luxor_deploy_guards.py` — `purchase:groceries:Corner` exits 3 with zero `POST /api/buy` on protected runs (even with `--allow-writes`) and on unprotected runs without `--allow-writes`, sends `week`/`total` when `--allow-writes` is passed on an unprotected run, and keeps caption `purchase:` and grocery `chat:` read-only.
- **All §15 Definition of Done items:** A1–A10 (including A3b and §18 A9–A9f), AC-1..AC-7, I1–I27, all coupled tests C17, all §12 gates green.

## Known Risks and Follow-Up Items

- Deploying to Luxor (`bootstrap-run` on a new protected run + `switch-run`), running live paid E2E (`MARKET_LIVE_E2E=1`), and live Cognee/Gemini verification all require the user's separate go.
- Proceeding directly to the Lane close-out chain (`references/close-out.md`: commit, push, PR, clean-mergeability test with full suites, and merge).

## Status

**Phase 6 is complete.**
