# Phase 4b Implementation Report — Voice and Web (including §18 D5)

- **Timestamp:** 2026-12-16 17:42:01 America/Los_Angeles (PST, UTC-8)
- **Repository:** A2A SS Marketplace (`HRMXGO/a2a-pqc`, own repository)
- **Worktree:** `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`
- **Branch:** `cd/grocery-agents` (base commit `6195cca`)
- **Plan Used:** `plans/grocery/claude/grocery_agents_20261216_130419_v2.1.md` (§5.11, §18 D5 amendment, 9.45/10 selected plan)
- **Approved Scope:** Full selected plan (P1–P6) + lane close-out chain (deployment to Luxor and paid live calls remain separate user goes).

## Implementation Summary

Implemented grocery voice read-back/confirmation (§18 D5 ruling: tap or voice, always explicitly confirmed with mic muted, capped by the $60 USD grocery budget rule, keeping the 10-credit `VoiceLedger` / `voice_spend.json` credits-only and untouched) and web API wiring for grocery chat, notes, pins, purchase shown-price guard, and feedback:

- **`market/peers.py`:** Extended `narrowing_kwargs` to forward `items` and `line`, and `purchase_kwargs` to forward `week` and `total` to the buyer worker.
- **`market/voice.py`:** Added `"organic"` and `"conventional"` to `TIER_SPOKEN` and `TIER_WORDS`; added `say_dollars`; updated `spoken_reply` for grocery picks (`"{Company} fits best: {n} of {m} items, {say_number(total)} dollars delivered. Should I buy it?"`); renamed `Binding.credits` to `Binding.price` (keeping a read-only `.credits` property alias for compatibility) and added defaulted fields `currency="credits"`, `week=None`, `items=()`, `line=None`; localized `prompt`, `phrase`, `wrong_price`, and `receipt(..., currency="usd")` (`"Bought Greenleaf, 55 dollars delivered."`) for USD grocery purchases while leaving caption/contract wording and `spoken_confirmations` untouched (F6).
- **`market/web.py`:**
  - Extended `_search_query(..., purchase=False, quoted=False)` so `items` and `line` are allowed alongside `budget`/`exclude`, while `week` and `total` are accepted ONLY when `quoted=True` (`handle_buy`) and rejected with `bad_request` on `/api/ask` and `/api/voice/challenge` (SD9).
  - Updated `_narrow_kwargs` to validate `items`/`line` and `handle_buy` to validate `week`/`total` via `validate_shown_price` (F2).
  - Extended `RULE_WORDS`, `_RULE_KIND`, `_BRIEF_KIND`, `_permanent_confirmations`, and `_release` with grocery rule/brief wording and USD formatting via `money()`.
  - Updated `handle_chat` to pass `parse_items(joined)` and `usual = read_grocery_orders(paths)["last_items"] or USUAL_LIST` to `plan_chat`, and `handle_chat_resume` to carry `items` and `line`.
  - Updated `handle_voice_challenge` and `handle_voice_confirm` per §18.3: USD grocery challenges bind server-ranked `(seller_id, mode, total, week, items, line)`, skip `VoiceLedger` checks/reserves/adjusts (I8), omit `"credits"`/`"spent"`/`"cap"` from USD responses (AC-6), pass `expect={"seller_id", "mode", "total"}` plus `week`/`total`/`items`/`line` to `purchase` (I27), and return HTTP 409 `status="refused"` (or HTTP 400 on stale week/price) with zero orders sealed if rules or prices changed.
  - Added `"groceries": ("organic", "any")` to `handle_feedback`.
  - Deferred `STATIC_ALLOWLIST` SVG logo entries to P5 so allowlist paths land together with the SVG assets.

## Files Changed

| File | Role | Lines Added / Removed |
|---|---|---:|
| `market/peers.py` | P4b delta (`narrowing_kwargs`, `purchase_kwargs`) | +9 / -1 |
| `market/voice.py` | USD grocery `Binding`, `spoken_reply`, `match_confirmation`, `receipt` | +48 / -10 |
| `market/web.py` | Grocery chat/resume/buy/voice/pins/feedback endpoints (§5.11, §18.3, SD9) | +135 / -29 |
| `tests/test_voice.py` | Grocery binding, prompt, match/refusal, spoken reply, receipt unit tests | +34 / -0 |
| `tests/test_voice_web.py` | A9–A9f voice web API, I8 byte-identical ledger, SD9, I27 stale week & tightened rule | +147 / -0 |
| `tests/test_grocery_chat.py` | New end-to-end A1–A9e demo script over real web app + sealed TLS 1.3 grocery cluster | +231 / -0 |

**Code size total (P4b):** +192 / -40 product lines; +412 / -0 test lines.

## Migration, Configuration, and Deployment Changes

None in P4b. (`voice_spend.json` schema and permissions remain strictly unchanged and credits-only.)

## Tests Run

1. **Targeted P4b suite (failing first before implementation, then green):**
   ```sh
   /Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python -m pytest -q -p no:cacheprovider \
     tests/test_voice.py tests/test_voice_web.py tests/test_grocery_chat.py \
     tests/test_web.py tests/test_chat_web.py tests/test_pins_web.py
   ```
   Result: **78 passed**, 0 failed (3.34s).

2. **Full test suite with coverage gate:**
   ```sh
   /Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python -m pytest -q -p no:cacheprovider \
     --cov=market --cov-report=term-missing --cov-fail-under=85
   ```
   Result: **724 passed, 1 skipped**, 0 failed (25.94s).

3. **Security static analysis (`bandit`):**
   ```sh
   /Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python -m bandit -r market -ll
   ```
   Result: **0 High, 0 Medium, 0 Low** across 10,708 lines of code.

## Coverage Gate

- **Command:** `pytest -q -p no:cacheprovider --cov=market --cov-report=term-missing --cov-fail-under=85`
- **Total coverage:** **95.24%** (gate: ≥ 95.19% baseline and ≥ 85% floor) — **PASS**.
- **Per-changed-module coverage (gate ≥ 90%):**
  - `market/voice.py`: **99%** (257 stmts, 1 miss: line 212) — **PASS**.
  - `market/web.py`: **94%** (775 stmts, 43 miss; new USD voice challenge/confirm/refused paths 100% covered) — **PASS**.
  - `market/peers.py`: **92%** (876 stmts, 68 miss; `narrowing_kwargs`/`purchase_kwargs` 100% covered) — **PASS**.
  - `market/groceries.py`: **100%** (163 stmts, 0 miss) — **PASS**.

## Performance and Latency

- **Method:** 10,000-iteration `time.perf_counter()` microbenchmark on the new USD voice confirmation and speech paths (`match_confirmation` + `spoken_reply` + `receipt`).
- **Results:**
  - `match_confirmation` (USD 8-item grocery binding): **16.12 µs / call**.
  - `spoken_reply` + `receipt` (USD grocery): **0.51 µs / call**.
- **Regression check:** Pure in-memory regex/string paths, sub-20 µs, zero I/O or lock overhead added to the credit ledger path (USD voice skips `VoiceLedger` file I/O completely). No regression.

## Invariants Verified

- **I8 (credit voice ledger stays credits-only):** Verified by `test_grocery_voice_purchase_a9_to_a9f_ledger_untouched_and_i27` (`voice_spend.json` pre-seeded with a 4-credit spend is byte-identical before and after USD grocery voice challenges, rejections, confirmed purchase, and refusals) and `test_full_demo_script_a1_through_a9_with_real_sealed_grocery_cluster`.
- **I27 (voice grocery order sealed only if seller, quality, total, and week match read-back):** Verified in `tests/test_voice_web.py` (stale week between challenge and confirm refused with HTTP 400 and 0 orders sealed; tightened rule between challenge and confirm refused with HTTP 409 and 0 orders sealed) plus `tests/test_grocery_buyer.py` `offer_changed` tests.
- **SD9 (`week`/`total` refused on `/api/voice/challenge` and `/api/ask`, accepted only on `/api/buy`):** Verified in `tests/test_voice_web.py` and `tests/test_grocery_chat.py` (HTTP 400 `bad_request`).
- **AC-6 (zero `"credit"` in any grocery response, spoken line, card, or receipt):** Asserted via recursive JSON dump check across every response of the A1–A9e demo script in `tests/test_grocery_chat.py` and all grocery voice endpoints in `tests/test_voice_web.py`.
- **D5 (explicit read-back confirmation, bare `"yes"` refused):** Verified across `bare_yes`, `wrong_seller`, `wrong_tier`, `wrong_price`, `negated`, and `echo` in `tests/test_voice.py`, `tests/test_voice_web.py`, and `tests/test_grocery_chat.py`.
- **F6 (caption spoken confirmations unchanged):** `tests/test_voice.py:212` and all existing voice/chat tests pass unchanged.

## Known Risks and Follow-Up Items

- `STATIC_ALLOWLIST` logo paths and `market/static/app.js` / `index.html` / `style.css` voice & receipt UI updates (including watch-items V2 and V3) are scheduled in **P5**.
- `deploy/luxor_*.sh`, `deploy/luxor_verify_app.py`, `README.md`, and final §12 verification gates are scheduled in **P6**.

## Status

**Phase 4b is complete.**
