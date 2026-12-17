# Phase 3 Report: Memory and decisions (P3)

- **Timestamp:** 2026-12-16 17:26:43 PST (America/Los_Angeles)
- **Repository / Worktree:** A2A SS Marketplace (`/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`)
- **Branch / Base commit:** `cd/grocery-agents` / `6195cca5f1d68abaceb73a3fe7492fffd2165627`
- **Plan file & version:** `plans/grocery/claude/grocery_agents_20261216_130419_v2.1.md` (with §18 D5 amendment)
- **Approved scope:** P1–P6 (full selected plan)

## Implementation summary

- **`market/buyer.py`**:
  - Added grocery memory grammars (`GroceryOfferRecord`, `parse_grocery_offer_record`, `parse_grocery_rule_record`, `format_grocery_feedback_sentence`, `validate_grocery_evidence_set`, `decide_grocery_from_records`) supporting `G1`–`G5`, `B3`, and versioned `F3 vN` (`organic` / `any`, cap ≤ brief).
  - Updated `_product_of` to map through `KIND_PRODUCTS` and refuse mixed grocery queries (`bad_request`).
  - Added `validate_items`, `validate_line`, `validate_shown_price`, and two-form `validate_expect` (`credits` or `total`, §18.3).
  - Added `_rank_groceries` with first-statement dispatch in `_rank_matches` (F9) before reading `credits`, plus grocery wording in `build_decision_timeline` and `_rule_job` (zero `"credit"` text, AC-6).
  - Unified product recall via `_RECALLS` across `_recall_for`, `purchase`, and `pins_truth` (F1/I5), added shown-price guard (F2/I23) and post-verified-receipt delivery recording (I15) in `purchase`, added `load_groceries` and `"groceries"` in `feedback`.
- **`market/memory.py`**:
  - Added `_GROCERY_KEYS`, `GROCERY_LOADING_MARKER_NAME`, and unified `_dataset_ids(ready)` checked in `read_readiness`, `load_contracts`, `load_groceries`, and `load_build_decision` (SD5/I26).
  - Added `F3` to `_read_reasons` (I6), unified `rule_state` via `_recall_for_product`, and implemented `load_groceries`, `_grocery_ready`, `_recall_grocery_unlocked`, `recall_grocery_evidence`, and `record_grocery_feedback`.
- **`market/__main__.py`**:
  - Added `load-groceries`, extended `feedback` choices with `organic` / `any` (exit 0 on `"recalled"`), and branched `_print_result` for grocery offers without `"credits"` (C11).

## Files changed

- `market/buyer.py` (+547 / −61)
- `market/memory.py` (+220 / −22)
- `market/__main__.py` (+34 / −8)
- `tests/test_grocery_memory.py` (new, +290)
- `tests/test_grocery_buyer.py` (new, +381)

## Migration, configuration and deployment changes

None.

## Tests run

- Targeted P3 tests (failing first, then green):
  `PY=/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python`
  `$PY -m pytest -q -p no:cacheprovider tests/test_grocery_memory.py tests/test_grocery_buyer.py tests/test_contract_memory.py tests/test_rule_reasons.py tests/test_errors.py`
  -> **48 passed in 1.79s**
- Full suite:
  `$PY -m pytest -q -p no:cacheprovider --cov=market --cov-report=term-missing --cov-fail-under=85`
  -> **718 passed, 1 skipped in 22.73s**
- Security lint:
  `$PY -m bandit -r market -ll` -> **No issues identified (0 High, 0 Medium, 0 Low)**

## Coverage gate

- Command: `$PY -m pytest -q -p no:cacheprovider --cov=market --cov-report=term-missing --cov-fail-under=85`
- Changed modules: `market/buyer.py` **97%**, `market/memory.py` **91%**, `market/__main__.py` **91%** — all ≥ 90%.
- Total coverage: **95.23%** — passes ≥ 95.19% gate.

## Performance and latency

Method: `time.perf_counter()` over 10,000 `_rank_groceries` calls for 5 offers and 8 items (Week 2, organic, budget $60).

| Path | Target (§9) | Measured |
|---|---|---|
| `_rank_groceries` (5 offers, 8 items, bulletin check + quote + sort + reasons) | < 50 µs (< 0.05 ms) | **17.40 µs** (0.017 ms) |

No existing request path regressed.

## Code size

- Lines added: **+1,472** (product +801, tests +671)
- Lines removed: **−91** (product −91)

## Invariants checked

- **I4 (rule cap ≤ brief cap ≤ 99):** Tested formatter rejection (61) and recall rejection (`invalid_rule_cap` for 70).
- **I5 / F1 (product recall isolation):** Adapter spy verifies each product's `purchase` recalls only its own dataset.
- **I6 (F3 rule reasons kept):** Verified `RULE_REASONS_SESSION` keeps and reattaches the user's words for F3.
- **I12, I16, I17 (`_rank_groceries` properties):** Hypothesis over 100 random seeds/weeks/lists/caps/rules/exclusions.
- **I15 (week advances only after verified receipt):** Verified declined/failed `execute_order` leaves `delivered` unchanged; verified delivery advances week.
- **I23 / F2 (total bought == total shown):** Verified stale week refused before recall/discovery and stale total refused before sealing with zero seller orders.
- **I26 / SD5 (dataset isolation across all loaders including `load-build`):** Verified collision with contract or grocery UUIDs fails closed with `dataset_isolation_error`.
- **§18.4 (`validate_expect` & `offer_changed`):** Verified two-form `expect` validation, cross-product rejection, and `offer_changed` on total mismatch.
- **AC-6 (no "credit" in grocery payloads):** Verified across decision, timeline, job, purchase, and CLI output.

## Known risks and follow-up items

- `chat_session.py`, `intent.py`, and `pins.py` will now be extended for groceries in P4a.

## Status

**Complete.**
