# Caption Desk · Phase 3 Report (Buyer Service, CLI, WebVTT Validation & Build Decision Story)

- **Timestamp:** `2026-12-15 12:44:55 PST -0800`
- **Lane / Branch:** `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` on `cd/p3-buyer-cli`
- **Plan used:** `plans/codex/a2a_market_20261215_120859_v2.1.md` (`71da73c`) + `plans/codex/a2a_market_handoff_20261215_121457.md` (`9bb6ece`)
- **Approved scope:** P3 · shared `BuyerService` & canonical UI/CLI response shape, decision timeline, WebVTT renderer/validator, `python -m market` CLI (`load`, `ask`, `feedback`, `load-build`, `ask-build`, `check-config`), reviewed build decision excerpt, and offline CLI/service tests.
- **Code Commit / Entire Checkpoint:** `7c161a2f6e63e8bb6a8ae768ee58d5099840c5ee` · `01M9XQ6XW2CWKAF21HM58BFR6C` (Antigravity `gemini-4-neon-xhigh`)
- **Entire Trail:** https://entire.com/et/a2a-pqc/-/trails/4 (`a2a-pqc/4`)

## Implementation Summary

- Extended `market/buyer.py` with:
  - Canonical `error_http_status` / `error_payload` mapping (`400`, `409`, `502`, `503`, `504`) with safe reason codes only.
  - Strict WebVTT formatter and validator (`expected_cue_lines`, `render_webvtt`, `validate_webvtt`) checking `WEBVTT` header, exact timestamps, `Ana:` / `Bo:` speaker prefixes in speaker mode, basic anonymous text in basic mode, and rejecting extra/altered cues.
  - Plain-language decision timeline builder (`build_decision_timeline`: "Checked memory" -> "Found the rule" -> "Best match / Hired / No hire") and shared `format_decision_response`.
  - Shared `BuyerService` controller wrapping `MemoryAdapter` for both CLI and upcoming web routes.
- Implemented `market/__main__.py` (`run_cli`) supporting `load`, `ask`, `feedback speakers --cap <N>`, `load-build`, `ask-build`, `check-config`, plus clean placeholders for `init`, `buy`, `peer`, and `serve`.
- Added reviewed build decision excerpt `data/build_decision.txt` citing verified Antigravity checkpoint `01M9XPZNB47866NTK3HW3EGTJF` (`COGNEE_ENV_FILE` overwrite guard, readiness deletion before mutation, and fail-closed `F1` completeness).
- Extended `tests/test_buyer.py` with WebVTT negative/positive checks, HTTP status mapping checks, full offline CLI flow (`load`, `ask`, `feedback`, `load-build`, `ask-build`, `check-config`), refusal exit code `2` on cap 3, and `data/build_decision.txt` parser verification.

## Files Changed

- `market/buyer.py` (`+228 / -0`)
- `market/__main__.py` (`+162 / -0`)
- `tests/test_buyer.py` (`+142 / -0`)
- `data/build_decision.txt` (`+1 / -0`)

## Tests & Coverage Gate

Exact commands run:
- `.venv/bin/python -m pytest -q tests/test_memory.py tests/test_buyer.py --cov=market --cov-report=term-missing --cov-fail-under=85` -> **21 passed in 0.59s**
- `.venv/bin/python -m coverage json -o .market-state/coverage.json` -> exit 0
- `.venv/bin/python -m bandit -r market -ll` -> exit 0 (0 issues across Low/Medium/High)
- `.venv/bin/python -m market --json check-config` -> exit 0 (`has_llm_api_key: true`, `anthropic/claude-opus-5-5`, `fastembed`, `384`, zero secrets printed)
- `git diff --check` -> exit 0

Coverage gate (threshold `>= 85%` per file and overall): **PASS (92.10% overall; every module >= 89%)**

| File | Stmts | Miss | Cover |
|---|---:|---:|---:|
| `market/__init__.py` | 0 | 0 | 100% |
| `market/__main__.py` | 99 | 5 | 95% |
| `market/buyer.py` | 230 | 5 | 98% |
| `market/memory.py` | 544 | 59 | 89% |
| **TOTAL** | **873** | **69** | **92.10%** |

## Performance & Latency

- Full offline suite (21 tests including 120 Hypothesis cases) ran in `0.59s`. Live recall timings await coordinator go for P2L.

## Invariants Verified

1. **Shared CLI/Web contract:** CLI `ask` / `feedback` return identical canonical decision, timeline, evidence, and refusal structures; ineligible cap (`3`) exits non-zero (`2`) with `no_eligible_seller`.
2. **Strict WebVTT acceptance:** Basic captions fail validation when speaker mode is required; extra cues or non-string payloads raise `EvidenceError("invalid_vtt")`.
3. **Zero-secret config probe:** `python -m market --json check-config` reports only boolean key presence and public model/embedding identifiers.

## Risks & Follow-Up

- **Pending gate (P2L):** Still awaiting coordinator go for paid Anthropic Opus 5.5 calls (`load`, `ask`, `feedback`, `load-build`, `ask-build`, and restart proof).
- Next offline phase: **P4** (`market/wire.py` + `tests/test_wire.py` — per-run keys, TLS 1.3 with connection-bound group metadata observer, AES-256-GCM envelopes, safe ciphertext preview, and Hypothesis tamper tests).

## Completion Verdict

**COMPLETE (GREEN — OFFLINE)** — Ready to merge Trail and continue to P2L (once authorized) / P4.
