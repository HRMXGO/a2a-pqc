# Phase 2 Report: Sellers, wire, and directory (P2)

- **Timestamp:** 2026-12-16 17:21:02 PST (America/Los_Angeles)
- **Repository / Worktree:** A2A SS Marketplace (`/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`)
- **Branch / Base commit:** `cd/grocery-agents` / `6195cca5f1d68abaceb73a3fe7492fffd2165627`
- **Plan file & version:** `plans/grocery/claude/grocery_agents_20261216_130419_v2.1.md` (with §18 D5 amendment and V4 fix)
- **Approved scope:** P1–P6 (full selected plan)

## Implementation summary

- **`market/buyer.py`**: Changed `Tier.credits` to `int | None`, appended `corner`, `greenleaf`, `harvest`, and `valley` (`G1`–`G5`) to `SELLER_REGISTRY` after `willow`, added `KIND_PRODUCTS`, `GROCERY_OFFERS_DATASET`, `GROCERY_RULES_DATASET`, precomputed `_REGISTRY_TIER_TERMS` / `_registry_candidate_sellers` at import time, and wired `_discover_matches` to pre-match and call scoped `discover(sellers=candidates)` (returning `[]` with zero network calls on impossible queries).
- **`market/wire.py`**: Added `grocery_seed` (random 16-hex default, or `demo`, validated before touching disk) to `init_run_crypto` and `crypto_manifest.json`; added `grocery_basket` wire modes, payload names, `_PRICED_KINDS`, and strict order/receipt basket validation (no `credits`, exact key sets, strict ints, canonical item order, `total == sum(lines) + delivery`).
- **`market/peers.py`**: Added `_strict_numbers`, `run_grocery_seed`, grocery `store` and `flyer` on `_agent_card` / `_card_params`, seller pricing and both grocery receipt shapes (`ok` and `declined` with `basket`), broker scoped `GET /directory?sellers=...` (validating against `SELLER_REGISTRY`, narrowing only within pinned `ports`), client `discover(sellers=...)` with V4 sort key `("credits" not in row, row.get("credits", 0))`, and `execute_order` grocery verification + `receipt_text`.
- **`market/memory.py`**: Added private 0600 atomic grocery order-state helpers (`GROCERY_ORDERS_FILE`, `read_grocery_orders`, `record_grocery_delivery`) with `O_NOFOLLOW`, owner, and mode checks.
- **`market/__main__.py`**: Added `init --grocery-seed` mutually exclusive with `--rotate-tls`.
- **Coupled & new tests**: Added `tests/test_grocery_market.py`, extended `tests/test_wire.py`, added manual benchmark `tests/bench_directory.py`, updated port blocks (C15) and coupled tests (`tests/test_t5_fixes.py`, `tests/test_peers.py`, `tests/test_peers_review_t6.py`, `tests/test_restart.py`, `tests/test_luxor_contract.py`, `tests/test_contract_market.py`, `tests/test_matching.py`).

## Files changed

- `market/buyer.py` (+54 / −18)
- `market/wire.py` (+138 / −25)
- `market/peers.py` (+237 / −63)
- `market/memory.py` (+64 / −0)
- `market/__main__.py` (+12 / −2)
- `tests/test_grocery_market.py` (new, +524)
- `tests/bench_directory.py` (new, +150)
- `tests/test_wire.py` (+123 / −0)
- `tests/test_contract_market.py` (+25 / −9)
- `tests/test_luxor_contract.py` (+2 / −2)
- `tests/test_matching.py` (+16 / −5)
- `tests/test_peers.py` (+22 / −13)
- `tests/test_peers_review_t6.py` (+4 / −3)
- `tests/test_restart.py` (+2 / −1)
- `tests/test_t5_fixes.py` (+2 / −1)

## Migration, configuration and deployment changes

- `crypto/crypto_manifest.json` now stores `"grocery_seed"` (and `roles` grows from 6 to 10). Existing runs fail closed with `invalid_keys` and must be re-initialized (C1). No deployment performed.

## Tests run

- Targeted P2 tests (failing first, then green):
  `PY=/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python`
  `$PY -m pytest -q -p no:cacheprovider tests/test_grocery_market.py tests/test_wire.py tests/test_directory.py tests/test_peers.py tests/test_t5_fixes.py tests/test_contract_market.py tests/test_matching.py`
  -> **102 passed in 3.10s**
- Full suite:
  `$PY -m pytest -q -p no:cacheprovider --cov=market --cov-report=term-missing --cov-fail-under=85`
  -> **707 passed, 1 skipped in 24.72s**
- Security lint:
  `$PY -m bandit -r market -ll` -> **No issues identified (0 High, 0 Medium, 0 Low)**

## Coverage gate

- Command: `$PY -m pytest -q -p no:cacheprovider --cov=market --cov-report=term-missing --cov-fail-under=85`
- Changed modules: `market/buyer.py` **98%**, `market/wire.py` **94%**, `market/peers.py` **92%**, `market/memory.py` **91%**, `market/__main__.py` **91%** — all ≥ 90%.
- Total coverage: **95.26%** — passes ≥ 95.19% gate.

## Performance and latency

Method: `PYTHONPATH=. $PY tests/bench_directory.py` (400 calls after 30 warm-ups over real in-process TLS 1.3 with all 9 sellers provisioned; 20,000 pure calls; 3 real 10-role `PeerCluster.start` runs).

| Path | Baseline (§9) | Measured | Factor |
|---|---|---|---|
| Unscoped directory (9 sellers) | ≈ 1.06 ms est. | p50 1.257 ms, p95 1.361 ms | avoided by scoping |
| Captions search directory (3 sellers) | 0.702 ms (5 cards) | p50 0.560 ms, p95 0.589 ms | **1.25× faster** than baseline (**2.24×** vs unscoped 9) |
| Contracts search directory (2 sellers) | 0.702 ms (5 cards) | p50 0.467 ms, p95 0.498 ms | **1.50× faster** than baseline (**2.69×** vs unscoped 9) |
| Groceries search directory (4 sellers) | 0.702 ms (5 cards) / 1.257 ms (9) | p50 0.786 ms, p95 0.826 ms | **1.60× faster** than unscoped 9 |
| Unmatched search (registry pre-match) | 0.702 ms (1 round trip) | **1.948 µs** (0 network calls) | **360× faster** (exceeds 100× target and ≤ 7 µs) |
| Card check (`_card_params`, 2-tier flyer) | 1.77 µs (caption card) | 20.17 µs (cached flyer + `_strict_numbers`) | bounded by 2×48 int list copy + recursive type check |
| 8-item `quote()` | n/a | 1.707 µs | n/a |
| `PeerCluster.start` (10 roles) | 0.180 s (6 roles) | **0.197, 0.194, 0.194 s** | +14 ms (+4 processes, C14) |
| Peer process max RSS (`import market.peers`) | 52 MB | **52.2 MB** (~522 MB / 10 roles) | inside Luxor 4096 MB |

## Code size

- Lines added: **+1,359** (product +505, tests +854 including `bench_directory.py`)
- Lines removed: **−111** (product −108, tests −3 net across modified lines)

## Invariants checked

- **I1 (unique offer ids):** Verified all 12 ids (`M1..G5`) unique.
- **I2 (existing ports unchanged):** Pinned `mint..willow` at 1..5 and `corner..valley` at 6..9.
- **I3 (changed flyer drops seller):** Verified mutated flyer drops `corner` from `/directory`.
- **I9 (directory < 16 KiB at schema maximum):** Verified all 9 cards with all-20 two-digit flyers serialize under `MAX_WIRE_BYTES`.
- **I11 & I14 (strict ints & receipt total arithmetic):** Verified on grocery order/receipt wire tests.
- **I19 (card numbers strict ints):** Verified `_strict_numbers` rejects floats/bools in flyer, store, and credits.
- **I20 (registry pre-match ≡ live match):** Proven by Hypothesis property over 100 random queries from the registry vocabulary.
- **C6 (disjoint product queries):** Verified canonical queries never cross products.
- **V4 (discovery sort key):** Verified priced rows keep exact order before `G1`–`G5`.

## Known risks and follow-up items

- `BuyerService` still needs grocery memory recall, `_rank_groceries`, shown-price validation, and `load-groceries` CLI — delivered next in P3.

## Status

**Complete.**
