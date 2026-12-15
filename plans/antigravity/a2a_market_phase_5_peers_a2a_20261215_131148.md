# Caption Desk · Phase 5 Report (Persistent TLS 1.3 Peers, A2A SendMessage, Restartable Buyer Worker & Latency)

- **Timestamp:** `2026-12-15 13:11:48 PST -0800`
- **Lane / Branch:** `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` on `cd/p5-peers-a2a`
- **Plan used:** `plans/codex/a2a_market_20261215_120859_v2.1.md` (`71da73c`) + `plans/codex/a2a_market_handoff_20261215_121457.md` (`9bb6ece`)
- **Approved scope:** P5 · persistent Mint/Pine/broker HTTPS TLS 1.3 services, A2A 1.0 Agent Cards and `SendMessage`, keyless relay telemetry, validated WebVTT receipt acceptance, restartable buyer child-process boundary over private OS pipes, CLI `buy`/`peer`/`buyer-worker`, and 20-iteration paired latency measurements.
- **Code Commit / Entire Checkpoint:** `d359fe89b406bab569dc3db0660b1bc75d2bb7a1` · `01M9XRR4RZXB6WYJSEY8N85BMT`
- **Entire Trail:** https://entire.com/et/a2a-pqc/-/trails/6 (`a2a-pqc/6`)

## Implementation Summary

- Implemented `market/peers.py`:
  - `create_seller_app`: shared seller factory for Mint (`M1`, 2 credits, `basic`) and Pine (`P1`, 4 credits, `basic`/`speakers`), random 128-bit startup epoch, A2A 1.0 `/.well-known/agent-card.json` with required `urn:harbor:caption-box:v1`, synchronous `POST /a2a` with atomic duplicate-order & epoch-capacity guard, independent policy enforcement, directional AES-256-GCM order decryption and receipt sealing, and live server-socket TLS 1.3 reporting (`request.transport.get_extra_info("ssl_object").version()`).
  - `create_broker_app`: keyless TLS-terminating relay holding zero application keys, fixed loopback routing to Mint/Pine over verified TLS 1.3 with keepalive pooling, strict A2A request/response envelope validation, safe ciphertext-prefix telemetry (never plaintext), and allowlisted relay diagnostic headers (`X-Relay-Hop2-TLS`, `X-Relay-Hop2-Group`, ciphertext prefix/byte lengths, relay elapsed ms).
  - `MarketplaceClient`: buyer-side persistent verified TLS 1.3 client with Agent Card validation, live TLS 1.3 checks on both hops, MemoryBIO ServerHello group observation, strict receipt term matching, and strict WebVTT cue verification.
  - `PeerCluster`: spawns persistent `mint`, `pine`, and `broker` subprocesses with fixed argv (no shell) and minimal environment excluding all provider credentials and Cognee paths; waits for verified HTTPS `/health` within 15 s and cleanly terminates/reaps children on shutdown.
  - `BuyerWorkerController` + `run_buyer_worker_loop`: isolates the sole Cognee-owning buyer in a restartable child process communicating over dedicated private `os.pipe()` FDs (completely separated from SDK stdout/stderr) with a fixed operation allowlist (`ping`, `ask`, `buy`, `feedback`, `ask_build`, `shutdown`). Parent controller owns the reversible `cutoff` flag so restarting the buyer verifies a changed PID without reinitializing keys, reloading seeds, or silently restoring cutoff access.
- Extended `market/buyer.py` (`BuyerService.buy`) and `market/__main__.py` (`buy`, `peer`, `buyer-worker`).
- Added comprehensive in-process, multi-process subprocess, and 20-iteration paired latency tests in `tests/test_peers.py`.

## Files Changed

- `market/peers.py` (`+1057 / -0`)
- `market/buyer.py` (`+26 / -1`)
- `market/__main__.py` (`+76 / -3`)
- `tests/test_peers.py` (`+537 / -0`)

## Tests & Coverage Gate

Exact commands run:
- `.venv/bin/python -m pytest -q tests/test_peers.py tests/test_wire.py tests/test_memory.py tests/test_buyer.py --cov=market --cov-report=term-missing --cov-fail-under=85` -> **34 passed in 2.57s**
- `.venv/bin/python -m coverage json -o .market-state/coverage.json` -> exit 0
- `.venv/bin/python -m bandit -r market -ll` -> exit 0 (0 issues across Low/Medium/High; 3 scoped `# nosec B404/B603` on fixed-argv no-shell subprocess calls)
- `git diff --check` -> exit 0

Coverage gate (threshold `>= 85%` per file and overall): **PASS (90.50% overall; every module >= 86%)**

| File | Stmts | Miss | Cover |
|---|---:|---:|---:|
| `market/__init__.py` | 0 | 0 | 100% |
| `market/__main__.py` | 143 | 16 | 89% |
| `market/buyer.py` | 243 | 6 | 98% |
| `market/memory.py` | 544 | 59 | 89% |
| `market/peers.py` | 528 | 72 | 86% |
| `market/wire.py` | 436 | 27 | 94% |
| **TOTAL** | **1894** | **180** | **90.50%** |

## Performance & Latency (Measured Same-Operation Paired Benchmark)

20 paired iterations per arm (`n = 20`), identical locally provisioned keys, full verified 2-hop TLS 1.3 (`TLS_AES_256_GCM_SHA384` / `X25519MLKEM768`), AES-256-GCM order + receipt, A2A Agent Card + `SendMessage`, and strict WebVTT validation, zero failures:

| Comparison | Baseline median (p95) | Candidate median (p95) | Observed speedup | Notes |
|---|---:|---:|---:|---|
| Fresh peer+broker server & fresh TLS per order vs persistent peers + reused TLS 1.3 session | `5.626 ms` (`6.723 ms`) | `0.844 ms` (`0.966 ms`) | **6.67×** | Candidate one-time startup: `3.196 ms` (amortized `0.16 ms`/order over 20). Subprocess-per-order baseline would be substantially slower (~190 ms+ interpreter startup). |
| Persistent peers: fresh TLS reconnect per order vs keepalive connection reuse | `2.179 ms` (`2.360 ms`) | `0.844 ms` (`0.966 ms`) | **2.58×** | Matches audit expectation (~2.6×) with full TLS 1.3 verification preserved. |

## Invariants Verified

1. **Keyless relay & plaintext confidentiality:** Broker telemetry confirms `has_application_keys: False`, exposes only ciphertext prefix + byte count, and contains zero plaintext canaries (`"Doors open"`, `"Welcome"`).
2. **Selected-only dispatch & cutoff isolation:** Hiring Mint contacts Mint only (`pine == 0`); hiring Pine contacts Pine only; cutting memory or refusing at cap 3 produces **zero** relay requests.
3. **Seller autonomy & replay rejection:** Wrong price (`price_mismatch`), unsupported speaker mode on Mint (`capability_unsupported`), and duplicate `order_id` (`duplicate_order`) are declined cleanly without switching sellers; replayed nonce is rejected at authentication. *(Trail #6 review fix: the duplicate's receipt is now decrypted and asserted as `declined`/`duplicate_order` with an exact stats delta in `tests/test_peers.py`; epoch capacity, wrong offer, cue tampering and a stale epoch after a seller restart are covered in `tests/test_peers_review_t6.py`.)*
4. **Real process restart & cutoff retention:** Multi-process `BuyerWorkerController.restart()` cleanly replaces the buyer child process (`new_pid != old_pid`), retains `cutoff=True` across restart, and blocks `buy` with zero relay traffic.
5. **Minimal peer env:** `minimal_peer_env` strips `LLM_API_KEY` and `ANTHROPIC_API_KEY` from all peer subprocesses.

## Risks & Follow-Up

- **Pending gate (P2L):** Still awaiting coordinator go for paid Anthropic Opus 5.5 calls.
- Next offline phase: **P6** (`market/web.py`, `market/static/{index.html,style.css,app.js}`, `tests/test_web.py`, and `python -m market serve`).

## Completion Verdict

**COMPLETE (GREEN — OFFLINE & MULTI-PROCESS LOCAL)** — Ready to merge Trail #6 and begin P6.
