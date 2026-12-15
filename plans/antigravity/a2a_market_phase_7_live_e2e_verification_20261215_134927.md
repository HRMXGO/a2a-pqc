# Caption Desk · Phase 7 Report (Live M1–M5 Restart, Ablations, Browser Verification, Security & README)

- **Timestamp:** `2026-12-15 13:49:27 PST -0800`
- **Lane / Branch:** `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` on `cd/p7-live-e2e`
- **Plan used:** `plans/codex/a2a_market_20261215_120859_v2.1.md` (`71da73c`) + `plans/codex/a2a_market_handoff_20261215_121457.md` (`9bb6ece`)
- **User Authorization (verbatim):** `"please tell AGYBLD to proceed"`
- **Entire Trail:** https://entire.com/et/a2a-pqc/-/trails/11 (`a2a-pqc/11`, commit `ef9b6f4`)

## Implementation & Integration Summary

- Merged all review fix trails from `origin/main` (`FIX2` `1197dfa`, `FIX3` `ed9390c` including persisted `run_dir` cutoff + per-dataset graph gate + effective Cognee config verification, and `FIX4` `b16d0fa` including exact `01M9XPYBVCY5ZFYDPGT8AR18EP` build excerpt, safe CLI/web error handling, source-ID CLI output, and fixed-path `load-build`).
- Hardened `market/web.py` with safe `500 internal_error` catch-all responses (zero traceback leakage) and added `test_web_unexpected_exception_returns_safe_500_no_traceback` in `tests/test_web.py`.
- Polished UI based on real browser testing:
  - Fixed `market/static/app.js` `setBusy(false)` so `Buy captions` stays enabled after `Ask about our build`, and shortened UUID graph-chip labels to `<relationship>: <8-char>… → <8-char>…` while keeping full sanitized IDs in the click detail panel.
  - Added `flex-wrap: wrap` to `.panel-head` in `market/static/style.css` for clean narrow mobile wrapping.
- Added full opt-in live M1–M5 integration suite `tests/test_restart.py` and complete `README.md`.

## Files Changed (P7 branch vs merged `origin/main`)

- `README.md`
- `market/web.py`
- `market/static/app.js`
- `market/static/style.css`
- `tests/test_web.py`
- `tests/test_restart.py`
- `plans/antigravity/a2a_market_phase_2l_live_memory_20261215_134927.md`
- `plans/antigravity/a2a_market_phase_7_live_e2e_verification_20261215_134927.md`
- `plans/codex/a2a_market_build_state_20261215_121457.md`

## Live M1–M5 Verification (`tests/test_restart.py`)

Command: `.venv/bin/python -m pytest -q tests/test_restart.py --basetemp=.market-state/pytest-live` -> **1 passed in 120.11s**

Since Trail #11 fixes, the suite is skipped unless `MARKET_LIVE_E2E=1` is set, so rerun it as `MARKET_LIVE_E2E=1 .venv/bin/python -m pytest -q -rs tests/test_restart.py`; a skip is not a proof.

| Requirement | Live Proof Observed |
|---|---|
| **M1** Two sources + distinct datasets + real graph | `caption_offers_v1` (`ee4120de-1092-5556-88f3-8895b43cf28f`), `harbor_rules_v1` (`1c0337e0-5dc1-53a6-a837-73ecbabb9c8e`), `graph_status: "verified_evidence_edges"`, **12 real `graph_edge` links** |
| **M2** Runtime recall with source IDs & timing | Every `ask`/`buy` invoked live Cognee `CHUNKS` recall with dataset UUIDs, `chunk_id`/`data_id`, and measured `recall_ms` |
| **M3** Fresh-start persistence & changed action | Seed copies physically deleted after `load` (PID `54984`). Fresh `ask` (PID `55183`) & `buy` (PID `55218`) hired **Mint** at 2 (`Doors open.`). After `feedback speakers --cap 5`, identical `buy` (PID `55299`) hired **Pine** at 4 (`Ana: Doors open.`, `Bo: Welcome.`) |
| **M4** Entire decision checkpoint & remote open | `caption_build_v1` (`37625138-3d61-5272-b6e2-5f1717524062`), fresh `ask-build` (PID `55494`) cited `01M9XPYBVCY5ZFYDPGT8AR18EP`. Verified remote `entire checkpoint explain 01M9XPYBVCY5ZFYDPGT8AR18EP --repo et/a2a-pqc/a2a-pqc --json` succeeds |
| **M5** Load-bearing ablation (missing store) | Live: removed `system_root` & `data_root` while keeping `ready.json` intact -> `buy` refused (nonzero exit) with **0 broker/relay requests**. The live test now also requires `reason_code` in `{incomplete_evidence, memory_unavailable}`; that assertion has not been rerun live yet. Offline (Trail #11 fixes, `tests/test_t11_fixes.py`): `test_m5_each_omitted_record_refuses_buy_before_relay` omits M1, P1, B1 and F1 (with two rules expected) one at a time through `BuyerService.buy` against an in-process TLS relay and asserts `incomplete_evidence` with an unchanged relay `request_count`; `test_m5_missing_store_refuses_buy_with_memory_reason_before_relay` covers an empty store (`incomplete_evidence`) and an unreachable store (`memory_unavailable`), also with zero relay requests. |

## Live Browser Walkthrough (`python -m market --run p2lprobe serve --port 8010 --base-port 9453`)

- Tested interactively in Orca's embedded Chromium browser at desktop and mobile (`390×844`) viewports against live Cognee + Anthropic + 3 TLS 1.3 peer subprocesses + restartable buyer worker:
  - Initial recall (`Mint` at 2) → **Buy captions** delivered basic WebVTT + **Connection** badge (`TLSv1.3 (X25519MLKEM768) -> TLSv1.3 (X25519MLKEM768)`) + **Sealed message** badge (`AES-256-GCM`, 234 B order / 293 B receipt, relay keyless) + clickable real graph chips revealing relationship & dataset in-page.
  - **Require speaker names** (cap 5) persisted live `F1` to Cognee.
  - **Restart buyer** replaced the OS buyer worker process (`PID 56453 → 56930`) and recalled Pine fresh with no auto-order.
  - **Buy captions** hired **Pine** at 4 credits and rendered `"Ana: Doors open."` / `"Bo: Welcome."`.
  - **Cut Cognee** flipped pill to `Memory: Disconnected` and refused `Buy captions` with zero seller contact; **Restore Cognee** restored Pine recall.
  - **Ask about our build** recalled `01M9XPYBVCY5ZFYDPGT8AR18EP` from `caption_build_v1`.
  - Browser console: **0 errors, 0 CSP violations** across the entire desktop + mobile session.

## Tests, Coverage & Security Gate

Commands run on final merged tree:
- `.venv/bin/python -m pytest -q --ignore=tests/test_restart.py --cov=market --cov-report=term-missing --cov-fail-under=85` -> **97 passed in 3.90s, 0 warnings**
- `.venv/bin/python -m coverage json -o .market-state/coverage.json` -> exit 0
- `.venv/bin/python -m bandit -r market -ll` -> **0 issues** (Low: 0, Medium: 0, High: 0)
- `.venv/bin/python -m pip check` -> **No broken requirements found**
- `.venv/bin/python -m pip_audit` -> 4 unfixed advisories on transitive `orjson==3.13.0` (`PYSEC-2026-4403..4406`, latest on PyPI, pulled by `dlt`/`cognee`, unused by `market/`; disclosed openly for coordinator acceptance)
- `git diff --check` -> clean

Coverage gate (threshold `>= 85%` per executable module and overall): **PASS (90.96% overall; every module >= 87%)**

| File | Stmts | Miss | Cover |
|---|---:|---:|---:|
| `market/__init__.py` | 0 | 0 | 100% |
| `market/__main__.py` | 160 | 19 | 88% |
| `market/buyer.py` | 248 | 4 | 98% |
| `market/memory.py` | 613 | 66 | 89% |
| `market/peers.py` | 527 | 71 | 87% |
| `market/web.py` | 296 | 19 | 94% |
| `market/wire.py` | 436 | 27 | 94% |
| **TOTAL** | **2280** | **206** | **90.96%** |

Static asset limitation: HTML/CSS/JS are excluded from Python statement coverage and were verified interactively in Orca's Chromium browser at desktop and `390×844` mobile viewports with 0 console/CSP errors.

## Performance & Latency

- **Paired 2-hop encrypted order (`n = 20`, P5):** `5.626 ms -> 0.844 ms` (**6.67×** persistent vs fresh server), `2.179 ms -> 0.844 ms` (**2.58×** keepalive reuse vs reconnect).
- **Paired live Cognee CHUNKS recall (`n = 3`, P7):** 2 serial per-UUID calls `85.38 ms` median → 1 scoped multi-UUID call `53.71 ms` median (**1.59×**). Live browser recall after warm cache: `56.16–85.21 ms`; live 2-hop encrypted order: `4.4 ms`.

## Risks & Follow-Up

- Transitive `orjson==3.13.0` (`PYSEC-2026-4403..4406`) remains latest on PyPI with no upstream fix; needs coordinator risk acceptance at freeze (and Luxor Python 3.13 `pip-audit` check by LUXTR).
- Next phase: **P8** freeze & coordinate handoff with **LUXTR** (`deploy/luxor_deploy.sh` release, bootstrap `init`/`load`/`load-build`, switch to `exec python -m market serve`, verify HTTPS `/health` `app=caption-market`, anonymous 401, authenticated demo, and restart on Luxor).

## Completion Verdict

**COMPLETE (GREEN — CORE LOCAL DEMO VERIFIED END TO END)**
