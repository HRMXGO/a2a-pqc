# Phase 4a Report: Chat, intent, and pins (P4a)

- **Timestamp:** 2026-12-16 17:32:06 PST (America/Los_Angeles)
- **Repository / Worktree:** A2A SS Marketplace (`/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`)
- **Branch / Base commit:** `cd/grocery-agents` / `6195cca5f1d68abaceb73a3fe7492fffd2165627`
- **Plan file & version:** `plans/grocery/claude/grocery_agents_20261216_130419_v2.1.md` (with §18 D5 amendment and V1 fix)
- **Approved scope:** P1–P6 (full selected plan)

## Implementation summary

- **`market/chat_session.py`**:
  - Added `"groceries"` to `PRODUCTS`, `GROCERY_LINES`, `KEY_FIELD` (SD4), `CANONICAL_QUERIES`, `NOTE_HEADS`, `NOTE_SUBJECTS`, `CORRECTION_MODES`, and `money(product, amount)`.
  - Added defaulted `line` and `items` to `FilterState` with per-product key sets in `to_dict`/`from_dict` (6 keys for captions/contracts, 8 keys for groceries — SD3/I24), updated `describe()`, unified `compose_note` / `NoteFilters` via `KEY_FIELD`, and made `_note_patterns` currency-aware (`within $N` for groceries).
- **`market/intent.py`**:
  - Added `"groceries"` to `PRODUCTS`, `DECISION_QUESTIONS["product"]["criteria"]` (without mentioning `"budget"`, F10), `_INPUT_PREFIX`, `_CLARIFY["product"]`, `not_offered` wording, and `_GROCERY_RE`.
  - Applied **V1**: added defaulted `dollars: Budget = Budget(None, "none")` and `line: str | None = None` to `Intent`, populated both in `IntentReader.read`, emitted both in `to_dict()`, and read `intent.line` in `plan_chat`.
  - Added `parse_dollars` (inclusive `under`/`below`/`less than`, `$60.00`, non-zero fraction rejection, bounds 1..99, conflict detection) and `_budget_of(product, intent)` helper with dollar clarify texts (F3).
  - Extended `_SELLER_LIST` and `_INCLUDE_RE` `ok` branch with `fresh|market|co-?op|organics` (SD8).
  - Added `items: ItemEdit | None` and `usual` merging in `plan_chat` and grocery `describe_filters`.
- **`market/pins.py`**:
  - Added `"groceries"` to `MODE_KEYS`, rule-pin cap inheritance in `Board.baselines()`, grocery branch in `describe_pins` ("I remember: organic produce, $60 budget."), and per-product rule-pin uniqueness check in `PinStore.read` (SD1/I7).
- **Tests**: Added grocery test suites in `tests/test_chat_session.py`, `tests/test_intent.py`, and `tests/test_pins.py`; updated coupled assertions (`tests/test_pins.py:43-83`, `tests/test_intent.py:404`, `tests/test_chat_web.py:200`). `tests/test_pins.py:329-337` and `tests/test_pins_web.py:59-62` passed unchanged.

## Files changed

- `market/chat_session.py` (+87 / −28)
- `market/intent.py` (+195 / −19)
- `market/pins.py` (+16 / −1)
- `tests/test_chat_session.py` (+74 / −0)
- `tests/test_intent.py` (+94 / −2)
- `tests/test_pins.py` (+52 / −6)
- `tests/test_chat_web.py` (+3 / −1)

## Migration, configuration and deployment changes

None.

## Tests run

- Targeted P4a tests (failing first, then green):
  `PY=/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python`
  `$PY -m pytest -q -p no:cacheprovider tests/test_chat_session.py tests/test_intent.py tests/test_pins.py tests/test_pins_web.py tests/test_chat_web.py`
  -> **181 passed in 3.00s**
- Full suite:
  `$PY -m pytest -q -p no:cacheprovider --cov=market --cov-report=term-missing --cov-fail-under=85`
  -> **721 passed, 1 skipped in 22.50s**
- Security lint:
  `$PY -m bandit -r market -ll` -> **No issues identified (0 High, 0 Medium, 0 Low)**

## Coverage gate

- Command: `$PY -m pytest -q -p no:cacheprovider --cov=market --cov-report=term-missing --cov-fail-under=85`
- Changed modules: `market/chat_session.py` **99%**, `market/intent.py` **99%**, `market/pins.py` **99%** — all ≥ 90%.
- Total coverage: **95.21%** — passes ≥ 95.19% gate.

## Performance and latency

Method: `time.perf_counter()` over 5,000 calls on `"Same list, plus avocados. Under $60."`.

| Path | Result |
|---|---|
| `parse_dollars` | **5.38 µs** |
| `plan_chat` + `parse_seller_filter` + `parse_items` | **11.42 µs** |

No existing path regressed.

## Code size

- Lines added: **+521** (product +298, tests +223)
- Lines removed: **−57** (product −48, tests −9)

## Invariants checked

- **I7 / SD1 (≤ 1 rule pin per product on read):** 3 products with 1 rule pin each accepted; 2 caption rule pins refused (`tests/test_pins.py:329-337` unchanged and green).
- **I18 (filter context ≤ 400 chars at schema max):** Verified 12 items + 9 excluded + cap 99 + `not_mentioned` fits within 400 chars and round-trips.
- **I24 / SD3 (6-key caption/contract, 8-key grocery `FilterState`):** Verified mismatches rejected and `tests/test_pins_web.py:59-62` unchanged and green.
- **I25 / SD4 (every note Harbor words parses back identically):** Exhaustive round-trip across all 3 products (`KEY_FIELD`), including `"Groceries must be organic, within $60."` and `"Never hire Corner for groceries."` (D10).
- **F3, F10, C7, SD8, V1:** All verified with targeted unit tests.

## Known risks and follow-up items

- `voice.py`, `web.py`, and `peers.py` kwargs wiring + full demo script A1–A9e through the web API (including §18 D5 voice grocery purchases) land next in P4b.

## Status

**Complete.**
