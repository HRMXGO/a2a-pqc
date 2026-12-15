# Caption Desk · Phase 2 Report (Offline Cognee Memory Adapter, Readiness Guards & Build Dataset)

- **Timestamp:** `2026-12-15 12:40:14 PST -0800`
- **Lane / Worktree:** `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` on branch `A2A_PQC`
- **Plan used:** `plans/codex/a2a_market_20261215_120859_v2.1.md` (`71da73c`) + `plans/codex/a2a_market_handoff_20261215_121457.md` (`9bb6ece`)
- **Approved scope:** P2 · single-owner Cognee SDK adapter, controlled private `COGNEE_ENV_FILE` & run-scoped roots, readiness manifest, reversible demo cutoff, feedback mutation safety, separate `caption_build_v1` dataset, and offline unit tests with injected SDK boundary.
- **Code Commit / Entire Checkpoint:** `e19bd6956689d607e668d0c2786f9afea7545bac` · `01M9XPYBVCY5ZFYDPGT8AR18EP`

## Implementation Summary

- Implemented `market/memory.py` (`MemoryAdapter`, `RunPaths`, `resolve_run_paths`, `configure_cognee_env`, `check_provider_config`, `parse_build_excerpt`):
  - Enforces strict run names (`^[a-z0-9]{1,24}$`), private `0700` directories, `0600` empty `cognee.env`, and single run-name append on `SYSTEM_ROOT_DIRECTORY`, `DATA_ROOT_DIRECTORY`, `CACHE_ROOT_DIRECTORY`, and `COGNEE_LOGS_DIR` (compatible with Luxor supervisor exports).
  - Configures coordinator-mandated Anthropic Opus 5.5 + FastEmbed MiniLM (384 dims), `TELEMETRY_DISABLED=1`, `CACHING=false`, `IMPROVE_AUTO_ENABLED=false`, and `COGNEE_ENV_FILE` BEFORE lazy `cognee` import; rejects `SSLKEYLOGFILE` and remote Cognee overrides; removes inherited `OPENAI_API_KEY`; never logs secrets or env values.
  - Implements `load_seeds` (validates `data/offers.txt` & `data/brief.txt`, calls blocking `remember(..., run_in_background=False, self_improvement=False)` per record, requires distinct offer/rule UUIDs, verifies full CHUNKS readback + graph evidence, writes `ready.json` atomically with `0600` and zero prices/terms/raw text).
  - Implements `recall_evidence` (scoped multi-UUID `SearchType.CHUNKS`, single warm-up marker retry, strict source/kind/dataset filtering, fail-closed completeness check via `buyer.decide_from_records`, plus separate sanitized graph link extraction from `GRAPH_COMPLETION` `only_context=True, include_references=True` or genuine graph-engine inspection — never fabricating edges).
  - Implements reversible `cutoff` toggle at the real adapter boundary (`memory_disconnected` with zero SDK calls, retaining store and `ready.json`) and async lock serialization (`memory_busy` on overlap).
  - Implements `record_feedback` (re-reads current facts, validates `speakers` + cap <= B1, treats identical F1 as verified no-op, rejects conflicting F1, removes `ready.json` before write, verifies full readback before atomic readiness write).
  - Implements isolated `caption_build_v1` dataset (`load_build_decision`, `ask_build_decision`) storing its UUID separately from routing UUIDs and enforcing `CHECKPOINT <ID>: <summary>` with secret-leak rejection.
- Implemented comprehensive offline tests in `tests/test_memory.py` using an injectable fake SDK and graph engine.

## Files Changed

- `market/memory.py` (`+1046 / -0` lines)
- `tests/test_memory.py` (`+679 / -0` lines)

## Configuration, Environment & Security Checks

- **Lines added / removed (`e19bd69`):** `+1,725 / -0` across 2 files (no paid API calls executed).
- **Bandit SAST:** `.venv/bin/python -m bandit -r market -ll` -> **0 issues** (Undefined: 0, Low: 0, Medium: 0, High: 0). Fixed an initial `B112` (`try/except/continue`) before committing.
- **Git hygiene:** Explicit pathspec commit; verified with `git diff-tree --no-commit-id --name-only -r HEAD` and `git diff --check`.

## Tests & Coverage Gate

Exact commands run:
- `.venv/bin/python -m pytest -q tests/test_memory.py tests/test_buyer.py --cov=market --cov-report=term-missing --cov-fail-under=85` -> **19 passed in 0.57s**
- `.venv/bin/python -m coverage json -o .market-state/coverage.json` -> exit 0
- `.venv/bin/python -m bandit -r market -ll` -> exit 0 (0 findings)
- `git diff --check` -> exit 0

Coverage gate (threshold `>= 85%` per file and overall): **PASS (91.17% overall; every module >= 89%)**

| File | Stmts | Miss | Cover | Notes on missing lines |
|---|---:|---:|---:|---|
| `market/__init__.py` | 0 | 0 | 100% | — |
| `market/buyer.py` | 158 | 3 | 98% | Defensive guards (`66, 141, 225`) |
| `market/memory.py` | 544 | 59 | 89% | Real lazy `import cognee` path (`_get_sdk` when `sdk=None`), real `get_graph_engine` import, and secondary defensive branches (live path exercised in P2L/P7) |
| **TOTAL** | **702** | **62** | **91.17%** | — |

## Performance & Latency

- Offline suite (19 tests including 120 Hypothesis examples and async concurrency/timeout tests) ran in `0.57s`. Live Cognee recall timing begins in P2L once authorized.

## Invariants Verified

1. **Readiness alone cannot authorize:** Missing `ready.json`, corrupted JSON, wrong run, provider drift, omitted `F1`, foreign dataset ID, wrong chunk kind/source, and double system marker all fail closed before any winner is returned.
2. **Write crash safety:** Failed `remember` during `record_feedback` leaves `ready.json` deleted so subsequent reads fail closed (`not_loaded`) instead of silently regressing to Mint.
3. **Domain isolation:** Identical offers/rules UUIDs fail closed on load; `caption_build_v1` UUID is distinct and never included in marketplace routing recall queries.
4. **Reversible cutoff:** `set_cutoff(True)` blocks both routing recall and build answers with zero SDK calls and leaves `ready.json` intact; `set_cutoff(False)` restores recall cleanly.
5. **Single-writer serialization:** Overlapping async calls fail fast with `memory_busy`.

## Risks & Follow-Up

- **Pending gate (P2L):** Live Anthropic Opus 5.5 + Cognee `remember`/`recall`/restart proof awaits explicit coordinator authorization for paid API calls.
- Real Cognee `metadata["evidence"]` graph-edge shape on the tiny synthetic records will be verified empirically in P2L (with genuine graph-engine inspection fallback already implemented).
  - **Correction (Trail #3 review fixes, 2026-12-15):** the graph-engine inspection fallback never ran in production and would have read the global graph with mis-scoped dataset labels. It has been removed. P2L must prove a real `graph_edge` (both node IDs and a relationship) in `metadata["evidence"]` for *each* of the offers and rules datasets; load and feedback now refuse readiness with `graph_unverified` otherwise. See `reviews/trail_3_fixes.md`.

## Completion Verdict

**COMPLETE (GREEN — OFFLINE)** — Ready for coordinator go on **P2L** live Cognee probe (and ready to proceed with P3–P6).
