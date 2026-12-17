# Score of Antigravity's v2.1 plan (round 1)

- Scorer: Claude planner (Claude Opus 5.5, xhigh), per `~/.claude/skills/feature-implementation/references/orca-dual-agent.md` §2
- Written: 2026-12-16 13:15:03 PST (timezone: America/Los_Angeles)
- Subject: `plans/grocery/antigravity/grocery_agents_20261216_130703_v2.1.md` (540 lines, written 13:09 PST)
- Previous round: `plans/grocery/claude/score_antigravity_v2_0_20261216_125743.md` (7.75/10)
- Checked against: worktree `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`, branch
  `cd/grocery-agents`, base `6195cca` (`origin/main` adds only `plans/future/`).

## Score

**9.35/10** (passes the 9.00 bar)

## Method

Same as round 0: start at 10.00 and subtract each defect once, at its class's fixed weight. The result is not
rounded. Classes: Critical 0.40, Major 0.25, Moderate 0.15, Minor 0.10, Trivial 0.05. Every `path:line` below was
read at the base commit. The discovery order was computed with the repository's interpreter (Python 3.14.3).

## Round-0 deductions: all 16 resolved

The v2.1 resolves every round-0 deduction, and I checked each one:

- **Tap-only voice for groceries (was Critical).** The plan adds a grocery branch before the `TIER_SPOKEN` check
  (`market/web.py:1000`). It reuses the existing `"tap"` status, which the page already handles at
  `market/static/app.js:998`. `VOICE_CAP_CREDITS` and the voice ledger are unchanged, and the change is listed as
  open decision D1.
- **Exact card check (was Major).** `card == registered[sid]` (`market/peers.py:474`) and `card != _agent_card(...)`
  (`market/peers.py:187`) both stay exact. The card carries the whole 4-week flyer, built from the write-once
  manifest seed.
- **Shown-price binding (was Major).** `week` and `total_usd` are accepted only by `/api/buy`, and the worker checks
  them before sealing.
- **Verifier (was Major).** A grocery `purchase:` step counts as a write, and `switch-run` refuses a protected run
  that has `grocery_delivered>0`.
- **Discovery latency (was Major).** Discovery is scoped with `/directory?sellers=` after a registry pre-match.
- **No credits on grocery rows (both Moderates).** Grocery cards, rows, wire bodies and receipts carry no `credits`
  key. `make_order_body` and `make_receipt_body` are keyword-only (`market/wire.py:487-494`, `:545-555`), so
  defaulting `credits` breaks no caller.
- **Minor and Trivial items.**
  - Prices come from a SHA-256 integer instead of `random.Random`.
  - Graph recall stays sequential.
  - The class is named `Seller`.
  - `parse_dollars` treats "under $60" as up to and including $60.
  - The seed is stored in the manifest.
  - The Valley price ordering is proved, and the sums check out: Week 1 is 38/46/47/52/44; Week 2 with avocados is
    GL2 52+3, HC1 50+5, VO1 49+14; the per-item `VO1 ≤ GL2, HC1` holds for every item and both demo weeks.
  - The directory size is measured.
  - The 400-character bound is kept.
  - Weeks 3 and 4 are defined.
- **Citations.** The cited lines hold: `voice.py:248-251`, `pins.py:393-400`, `chat_session.py:217`,
  `voice.py:63-69` and `peers.py:1389-1394`. The decline codes it reuses are in `_DECLINE_CODES`
  (`market/wire.py:41-46`). Batched multi-dataset recall has a precedent: one call with two UUIDs, split by dataset
  id (`market/memory.py:1053-1060`). `market/web.py` already imports `market.memory` (`:34`), so the web process
  can read `grocery_orders.json` without loading Cognee.

## Deductions (0.65)

| # | Class | Weight | Defect |
|---|---|---|---|
| A1 | Moderate | 0.15 | The Week 2 greeting is not specified in `describe_pins`; as written it says "contract reviews, max 60 credits" |
| A2 | Moderate | 0.15 | Phase 1 cannot pass the plan's own every-phase full-suite gate |
| A3 | Minor | 0.10 | The new `discover()` sort key reorders existing caption and contract rows, and the plan says they are unchanged |
| A4 | Minor | 0.10 | `restart()` sends `narrowing()` after `clearDecision()` has reset it, so groceries re-query with `{}` |
| A5 | Minor | 0.10 | A grocery order leaves "Download .vtt" visible; its handler downloads `undefined` |
| A6 | Trivial | 0.05 | The page's not-offered text still names only captions and contract review |

### A1 (Moderate, 0.15): the Week 2 greeting

- **What the plan says.** §4.6 (plan line 323) says that `Board.baselines()` falls back to `rule_pin.rule[1]`,
  "so `describe_pins` emits exact `I remember: organic produce, $60 budget.`". AC-4 and the brief
  (`BRIEF.md:24`) require that line.
- **What the code does.** `describe_pins` (`market/pins.py:251-271`) has a branch for `captions` and a catch-all
  `else` that writes contract wording, `{"full_review": ..., "quick_scan": ...}.get(state.depth, "contract reviews")`.
  It always renders the cap as `f"max {credits(state.cap)}"` (`:266-267`).
- **The gap.** The plan never changes `describe_pins`: it is named once, at line 323, and only as the place the
  output appears.
- **Consequence.** As written, the grocery pin renders as `I remember: contract reviews, max 60 credits.` That is
  the wrong product, and the word "credits" breaks AC-6's rule that no grocery text contains "credit".
- **Fix.** Add a grocery branch with head `{"organic": "organic produce"}.get(state.quality, "groceries")` and the
  cap written as `f"${cap} budget"`. Add a test that asserts the exact brief line.

### A2 (Moderate, 0.15): Phase 1 cannot pass its own gate

- **The full suite runs every phase.** §11 says the full verification commands, `pytest -q --cov=market
  --cov-fail-under=85` and the rest, run at "every phase & final close-out".
- **Phase 1 grows the role list.** Phase 1 appends the four grocery sellers, with `credits=None`, to
  `SELLER_REGISTRY` (`market/buyer.py`). `VALID_SELLERS = tuple(SELLER_REGISTRY)` (`market/buyer.py:66`) feeds
  `TLS_LEAF_ROLES = ("broker", *VALID_SELLERS)` (`market/wire.py:34`), so Phase 1 alone makes 10 TLS roles.
- **What then fails in Phase 1:**
  - `tests/test_t5_fixes.py:47,134` still expects the 6-role `ROLES`.
  - The unchanged `_agent_card` emits `"credits": None` (`market/peers.py:149`), and the unchanged `_card_params`
    rejects it, because `type(tier["credits"]) is not int` at `market/peers.py:190` raises `invalid_card` for every
    grocery card.
  - The unchanged `discover()` sorts on `row["credits"]` (`market/peers.py:660`), which raises `TypeError` once
    rows include `None`.
  - `tests/test_peers.py:566` reserves too few ports.
- **The fixes land too late.** Every one of these fixes is scheduled for Phase 2.
- **Consequence.** The tree is red between Phase 1 and Phase 2, and Phase 1's own gate fails.
- **Fix.** Either move the registry append into Phase 2 with the peer and card changes, or move the coupled test
  and peer updates into Phase 1.

### A3 (Minor, 0.10): discovery order of existing rows

- **What the plan says.** §4.1 (line 151) and §4.3 (line 218) set the sort key to `(row.get("credits") or 0,
  row["seller_id"], row["record_id"])`. Line 151 says caption and contract rows are kept unchanged. §11 item 3 only
  says to update `tests/test_peers.py:375-376` "to include `CF1, GL1, GL2, HC1, VO1`".
- **What the code does.** Today's key is `row["credits"]`, and Python's sort is stable (`market/peers.py:660`). The
  test asserts this order and states the rule: "equal prices keep registry order" (`tests/test_peers.py:374-376`).
- **Computed with the repository's registry:**
  - today: `M1, P2, C1, P1, O1, W1, C2`;
  - under the v2.1 key: `M1, C1, P2, P1, O1, W1, C2`. Pine and Cedar both charge 3 credits, so the alphabetical
    seller tie-break puts Cedar first.
  - `or 0` also sorts every grocery row before Mint.
- **Consequence.** An existing order changes and the plan doesn't say so. The test update it describes is not the
  one the code will need.
- **Fix.** Use a key that keeps registry order on ties and places rows without credits last, for example
  `("credits" not in row, row.get("credits", 0))`. Then the test only appends the five grocery ids.

### A4 (Minor, 0.10): `restart()` loses the grocery filters

- **What the plan says.** §4.8 (line 371) says `restart()` "re-queries `/api/ask` with `searched || "groceries"` and
  `narrowing()`".
- **Why that fails.** `restart()` calls `clearDecision()` (`market/static/app.js:1027`) before it queries.
  `clearDecision()` calls `clearOffers()` (`:489-490`), which resets `searched`, `searchedBudget` and
  `searchedExclude` (`:176-187`). `narrowing()` builds its result from exactly those variables (`:864-868`).
- **Consequence.** Called after the reset, `narrowing()` returns `{}`, and the grocery list, quality and cap are
  dropped from the re-query. The existing code avoids the same problem for the query by capturing `lastQuery`
  first (`:1025`).
- **Fix.** Capture `narrowing()` and the product before `clearDecision()`. Antigravity deducted this same defect
  from Claude's v2.1 (its V2).

### A5 (Minor, 0.10): the download button on a grocery order

- **What the code does.**
  - `showOrder` sets the label to `order?.review ? "Download review" : "Download .vtt"` and shows `#btn-download`
    for every order (`market/static/app.js:396-397`).
  - The click handler branches only on `lastOrder.review_text`; otherwise it builds
    `new Blob([lastOrder.vtt], ...)` and names the file `.vtt` (`:1251-1266`).
- **What the plan says.** §4.8 (line 363) adds a "Download receipt (`.txt` via `order.receipt_text`)". It does not
  change that label or handler, and does not hide `#btn-download` for groceries.
- **Consequence.** A grocery order shows "Download .vtt", which downloads the text `undefined`.
- **Fix.** Branch the label and the handler on `receipt_text`, or reuse `#btn-download` for the receipt.

### A6 (Trivial, 0.05): the page's not-offered text

`market/static/app.js:830` hardcodes `"💡House can buy workshop captions or a contract review."`. §4.6 updates the
server's `not_offered` reply but not this text, so the page still names only the two old products.

## Summary

| | |
|---|---|
| Start | 10.00 |
| Moderate ×2 | −0.30 |
| Minor ×3 | −0.30 |
| Trivial ×1 | −0.05 |
| **Final** | **9.35/10** |
