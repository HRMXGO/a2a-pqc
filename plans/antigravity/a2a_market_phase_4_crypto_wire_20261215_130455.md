# Caption Desk · Phase 4 Report (Per-Run Keys, Verified TLS 1.3 + Group Observer & Sealed A2A Envelopes)

- **Timestamp:** `2026-12-15 13:04:55 PST -0800`
- **Lane / Branch:** `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` on `cd/p4-crypto-wire`
- **Plan used:** `plans/codex/a2a_market_20261215_120859_v2.1.md` (`71da73c`) + `plans/codex/a2a_market_handoff_20261215_121457.md` (`9bb6ece`)
- **Approved scope:** P4 · `python -m market init`, per-role key/cert provisioning, TLS 1.3-only verified contexts, pure-Python RFC 8446 ServerHello group observer, AES-256-GCM directional envelopes with canonical AAD, safe ciphertext preview, strict A2A 1.0 JSON-RPC wrapping, and Hypothesis tamper/fuzz suites.
- **Code Commit / Entire Checkpoint:** `85c338d76e94efb7e1e1ceb3b8dc2e45fbedbf71` · `01M9XRBFVPNAFKNTDAZNKKFD8N` (Antigravity `gemini-4-neon-xhigh`)
- **Entire Trail:** https://entire.com/et/a2a-pqc/-/trails/5 (`a2a-pqc/5`)

## Implementation Summary

- Implemented `market/wire.py`:
  - `init_run_crypto(paths)` provisions `0700` `<run>/crypto/` with `0600` role-separated bundles (`buyer_keys.json`, `mint_keys.json`, `pine_keys.json`, zero application keys for broker), four distinct random 256-bit directional AES-256-GCM keys, and three in-process P-256 ECDSA self-signed TLS leaves (`broker`, `mint`, `pine`) with `IP:127.0.0.1` SAN, `CA:FALSE`, `digitalSignature`, and `serverAuth`. Refuses overwrite (`already_initialized`).
  - `build_server_ssl_context` / `build_client_ssl_context` enforce TLS 1.3 strictly (`minimum_version = maximum_version = TLSv1_3`), `CERT_REQUIRED`, `check_hostname=True`, trusting only the target peer's provisioned leaf.
  - Pure-Python RFC 8446 §4.2.8 `parse_tls13_server_hello_group` + `probe_tls13_group_bio` (`ssl.MemoryBIO` with full leaf verification, zero `subprocess`, retaining zero handshake bytes) observed real `{'tls_version': 'TLSv1.3', 'cipher': 'TLS_AES_256_GCM_SHA384', 'group': 'X25519MLKEM768', 'group_available': True}` on macOS Python 3.14.3 / OpenSSL 3.6.2 (returns `"Group unavailable"` honestly if absent; adds nothing post-quantum beyond OpenSSL defaults per coordinator ruling).
  - Strict `strict_loads_json` (16 KiB limit, strict UTF-8, duplicate-key rejection, object-only), `seal_envelope` / `open_envelope` (12-byte `os.urandom` nonce, canonical sorted-JSON AAD bound to `{v, buyer, seller, epoch, order_id, direction, suite, extension}`, nonce-reuse guard per epoch, strict order/receipt schema), `ciphertext_preview` (safe 24-char base64 prefix + byte counts only), and strict A2A 1.0 JSON-RPC `SendMessage` wrappers/validators.
- Wired `python -m market init` into `market/__main__.py`.
- Added unit, real loopback TLS 1.3 / TLS 1.2 / wrong-cert tests, and two Hypothesis suites (110 AEAD tamper examples + 100 strict-JSON fuzz examples) in `tests/test_wire.py`.

## Files Changed

- `market/wire.py` (`+714 / -0`)
- `market/__main__.py` (`+5 / -1`)
- `tests/test_wire.py` (`+595 / -0`)

## Tests & Coverage Gate

Exact commands run:
- `.venv/bin/python -m pytest -q tests/test_wire.py tests/test_memory.py tests/test_buyer.py --cov=market --cov-report=term-missing --cov-fail-under=85` -> **29 passed in 0.69s**
- `.venv/bin/python -m coverage json -o .market-state/coverage.json` -> exit 0
- `.venv/bin/python -m bandit -r market -ll` -> exit 0 (0 issues across Low/Medium/High)
- `git diff --check` -> exit 0

Coverage gate (threshold `>= 85%` per file and overall): **PASS (92.69% overall; every module >= 89%)**

| File | Stmts | Miss | Cover |
|---|---:|---:|---:|
| `market/__init__.py` | 0 | 0 | 100% |
| `market/__main__.py` | 103 | 5 | 95% |
| `market/buyer.py` | 230 | 5 | 98% |
| `market/memory.py` | 544 | 59 | 89% |
| `market/wire.py` | 436 | 27 | 94% |
| **TOTAL** | **1313** | **96** | **92.69%** |

## Performance & Latency

- All 29 tests (including 210 Hypothesis cases + real TLS 1.3/1.2 handshakes + MemoryBIO group probe) ran in `0.69s`. Paired transport latency measurements (persistent vs per-order peer) run in P5.

## Invariants Verified

1. **Key isolation:** Broker has no `broker_keys.json`; Mint bundle contains no Pine keys; Pine bundle contains no Mint keys; all 4 directional keys are independent 32-byte random keys; wrong seller or wrong direction key fails authentication (`auth_failed`).
2. **Replay & tamper resistance (110 Hypothesis examples + unit negatives):** Nonce reuse fails (`replayed_nonce`), stale epoch fails (`epoch_mismatch`), cross-order receipt fails (`order_mismatch`), any 1-byte ciphertext or AAD field tamper fails (`auth_failed`), duplicate JSON keys and extra A2A parts fail closed.
3. **TLS 1.3 enforcement:** Verified loopback TLS 1.3 succeeds and observes `X25519MLKEM768` (`TLS_AES_256_GCM_SHA384`); TLS 1.2 client is rejected (`ssl.SSLError`); wrong pinned leaf cert fails (`SSLCertVerificationError`).
4. **Ciphertext preview safety:** Preview contains only 24-char prefix + byte lengths; plaintext never appears in sealed envelope or preview.

## Risks & Follow-Up

- **Pending gate (P2L):** Still awaiting coordinator go for paid Anthropic Opus 5.5 calls.
- Next offline phase: **P5** (`market/peers.py` + `tests/test_peers.py` — persistent Mint/Pine/broker HTTPS peers, A2A Agent Cards + `SendMessage`, restartable buyer worker process boundary, CLI `buy`/`peer`, and paired latency benchmark).

## Completion Verdict

**COMPLETE (GREEN — OFFLINE)** — Ready to merge Trail #5 and begin P5.
