# Phase 1 Report: Grocery core (P1)

- **Timestamp:** 2026-12-16 17:11:19 PST (America/Los_Angeles)
- **Repository / Worktree:** A2A SS Marketplace (`/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`)
- **Branch / Base commit:** `cd/grocery-agents` / `6195cca5f1d68abaceb73a3fe7492fffd2165627`
- **Plan file & version:** `plans/grocery/claude/grocery_agents_20261216_130419_v2.1.md` (with §18 D5 amendment)
- **Approved scope:** P1–P6 (full selected plan)

## Implementation summary

- Added pure, zero-internal-import module `market/groceries.py` implementing the grocery catalog (`STORES`, `GROCERY_SELLERS`, `ITEMS`, `USUAL_LIST`, `NEVER_STOCKED`, `LINE_LABELS`, `SEED_RE`), fixed demo weeks 1–2 plus SHA-256 deterministic 4-week flyer generator cached with `functools.lru_cache(maxsize=32)`, `week_of`, `canonical_items`, `quote` (`Quote.to_dict()`), `price_order`, `render_receipt_text`, and deterministic `parse_items` / `parse_line` parsers.
- Added `data/groceries.txt` with the 5 offer records (`G1`–`G5`) and brief `B3` ($60/week, delivery included).
- Wrote failing tests first in `tests/test_groceries.py`, then implemented and verified all demo sums, parser cases, receipt rendering (AC-6), and Hypothesis/subprocess invariants.

## Files changed

- `market/groceries.py` (new, +377 lines)
- `data/groceries.txt` (new, +6 lines)
- `tests/test_groceries.py` (new, +373 lines)

## Migration, configuration and deployment changes

None.

## Tests run

- Targeted (failing first, then green):
  `PY=/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python`
  `$PY -m pytest -q -p no:cacheprovider --cov=market.groceries --cov-report=term-missing tests/test_groceries.py`
  -> **42 passed in 0.28s**
- Full suite:
  `$PY -m pytest -q -p no:cacheprovider --cov=market --cov-report=term-missing --cov-fail-under=85`
  -> **698 passed, 1 skipped in 25.18s**
- Security lint:
  `$PY -m bandit -r market -ll` -> **No issues identified**

## Coverage gate

- Command: `$PY -m pytest -q -p no:cacheprovider --cov=market --cov-report=term-missing --cov-fail-under=85`
- `market/groceries.py`: **100%** (163 stmts, 0 miss) — passes ≥ 95% gate.
- Total coverage: **95.33%** (up from 95.19% baseline) — passes ≥ 95.19% gate.

## Performance and latency

Method: `time.perf_counter()` over 200 cold 5-offer flyer builds (cache cleared) vs 50,000 cached 5-offer reads and 50,000 8-item `quote()` calls on `demo` / `G3` week 2.

| Path | Baseline / Cold | Result / Cached | Factor |
|---|---|---|---|
| 5-offer flyer build (240 SHA-256 hashes) | 138.17 µs | 0.344 µs (`lru_cache` hit) | **401.6x faster** (meets 100x target) |
| 8-item `quote()` (validation + canonicalize + quote) | n/a (new) | 1.875 µs | n/a (well below 10 µs) |

No existing request path was modified; no regression.

## Code size

- Lines added: **+756** (product +383, tests +373)
- Lines removed: **0**

## Invariants checked

- **I10 (seeded catalog identical across `PYTHONHASHSEED`):** Proven by subprocess test comparing `PYTHONHASHSEED=0` vs `1` across `demo` and a hex seed.
- **I12 (unique winner total order):** Proven by Hypothesis property over 120 examples (unique sort keys, ≤ 1 winner).
- **I14 (`total == sum(lines) + delivery`):** Proven by Hypothesis property over 120 examples on `quote()`.
- **I16 (organic never selects conventional):** Proven by Hypothesis property over 120 examples.
- **I17 (`total <= cap`):** Proven by Hypothesis property over 120 examples.
- **I21 (Valley ≤ other organic stores per item):** Proven by Hypothesis property over 120 random + demo seeds.
- **I22 (delivery grows with distance):** Proven by finite enumeration over `STORES`.
- **AC-6 (no "credit" in grocery text):** Verified on `render_receipt_text` and `data/groceries.txt`.

## Known risks and follow-up items

- Pure ranking invariants I12/I16/I17 will be re-verified directly against `_rank_groceries` in P3 once ranking is wired into `market/buyer.py`.

## Status

**Complete.**
