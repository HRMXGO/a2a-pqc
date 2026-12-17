# Handoff: Claude planner, grocery selling agents (after one compaction)

- Written: 2026-12-16 12:25 PST (timezone: America/Los_Angeles, PST)
- Reason: the feature-implementation context rule. A session that has been compacted once hands off at the next step boundary. The previous Claude planner session was compacted while it wrote the first audit, and that audit is now done.
- For: a fresh Claude Opus 5.5 session at xhigh effort, in this same worktree.
- Repository: A2A SS Marketplace. Origin is Entire `et/a2a-pqc`; GitHub `HRMXGO/a2a-pqc` is a mirror. Use `GH_TOKEN=$(gh auth token --user HRMXGO)` and never ShinobiTx.
- Worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`
- Branch: `cd/grocery-agents`
- Base commit: `6195cca5f1d68abaceb73a3fe7492fffd2165627` (origin/main)

## The user's instruction (verbatim)

> "Read plans/grocery/BRIEF.md in this worktree in full and follow it. You are a planner: run the feature-implementation skill from Repository Profile and first audit through your own v2 plan, then cross-score per orca-dual-agent.md. Do not implement. Your folder: plans/grocery/claude/. Skill: ~/.claude/skills/feature-implementation/SKILL.md."

The user sent two messages during the work:

1. "New requirement from the user, appended to plans/grocery/BRIEF.md (Store logos): each grocery store gets its own original SVG logo in the app (offer cards, discovery list, receipts). Include it in your plan." The BRIEF quotes the user as saying: "make sure that the grocery stores have their own logo, so they aren't plain letters".
2. "antigravity v2 done: plans/grocery/antigravity/grocery_agents_20261216_120823_v2.md"

**Do not read `plans/grocery/antigravity/` until your own v2 exists** (BRIEF and orca-dual-agent.md).

## State

| Step | Status | File |
|---|---|---|
| Repository Profile and first audit | Done | `plans/grocery/claude/grocery_agents_audit_20261216_120936.md`. Read it first. It holds every `path:line` citation, the invariants I1-I13, the consequences C1-C9, and the decision points D1-D7 with defaults |
| v1 plan | Next | `plans/grocery/claude/grocery_agents_<YYYYMMDD_HHMMSS>_v1.md` |
| Second audit (exactly one) | Pending | `grocery_agents_second_audit_<ts>.md` |
| v2 plan (self-contained, with "Changes from v1" mapped to findings) | Pending | `grocery_agents_<ts>_v2.md` |
| Cross-score of Antigravity's v2 | Pending | `plans/grocery/claude/score_antigravity_v2_0_<ts>.md`, computed from 10.00 minus weighted deductions with evidence, two decimals |
| Notify Antigravity | Pending | Use `orca` at `/Applications/Orca.app/Contents/Resources/bin/orca`. `$ORCA_CLI_COMMAND` is not set in this shell. Run `orca terminal list --worktree current --json`, then `orca terminal send --terminal <antigravity handle> --text "<step> done: <score> <path>" --enter --json`. Also tell the user the score line |
| Revise if Antigravity scores my plan under 9.00 | Possible | v2.1, then v2.2 and v2.3 at most |
| Implementation | **Never.** The user said "Do not implement" | Stop and report the selection |

Baseline measured today with `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python -m pytest -q -p no:cacheprovider --cov=market --cov-report=term --cov-fail-under=85`: 656 passed, 1 skipped, 95.19% coverage, 20.23 s. The worktree has no `.venv` of its own.

## The user's decisions (BRIEF, approved demo script, 2026-12-16)

These are in the user's words where quoted.

- **Product.** The A2A SS Marketplace, "where buying and selling agents trade securely, whether your business is open or closed." 💡House is the buying agent.
- **Four grocery SELLING agents.** Each is a real A2A service: its own Agent Card, hybrid PQ TLS, and the sealed envelope. The stores:

  | Store | Produce | Distance | Delivery |
  |---|---|---|---|
  | Corner Fresh | conventional only | 4.2 mi | $7 |
  | Greenleaf Market | conventional and organic | 1.1 mi | $3 |
  | Harvest Co-op | organic only, no avocados | 2.5 mi | $5 |
  | Valley Organics | organic only, cheapest groceries | 9.8 mi | $14 |

- **Budget.** In USD, not credits: $60 per week, covering groceries plus delivery. "distance and cost also compounds in the selection".
- **Decision order.** Rules first (budget; organic once taught), then list match (items supplied), then delivered total.
- **Week 1.** The user says: "Veggies and fruit for the week, under $60". The list is 7 items: spinach, carrots, broccoli, tomatoes, apples, bananas, strawberries.
  - Corner Fresh supplies 7/7, $38+$7=$45, and wins.
  - Greenleaf conventional: $46+$3=$49.
  - Harvest: $52+$5=$57.
  - Valley: $44+$14=$58.
- **Teaching after delivery.** The user says "Wait, none of this is organic." Then, by chat or voice: "From now on, my groceries need to be organic."
  - 💡House replies with the session note "I noted: groceries must be organic."
  - The user chooses Make this a permanent rule, and 💡House replies "Pinned."
  - Cognee keeps the user's words, using the existing versioned-rule machinery (as for F1 and F2).
- **Week 2, a new conversation.** The user says: "Same list, plus avocados. Under $60." 💡House opens with: "I remember: organic produce, $60 budget."
  - Corner is excluded (no organic).
  - Valley supplies 8/8, $49+$14=$63, and is over budget.
  - Harvest supplies 7/8 (no avocados), $50+$5=$55.
  - Greenleaf organic supplies 8/8, $52+$3=$55, and wins.
- **Prices.** Stock and prices VARY per run (the user chose "stock that varies"). A fixed demo seed replays exactly the outcomes above.
- **What stays.** Keep the captions and NDA agents ("they should stay"). Chat and voice only: no preference forms. The latest rule replaces the old one and history is kept, unless the user says it applies only this time.
- **Constraints.** "Deployment to Luxor is a separate go. Never print secrets; repo is public; sample data only; never weaken security."
- **Store logos.** Each store gets an original, simple SVG logo, shown wherever the store appears (offer cards, Agent Card and discovery list, receipts). Keep it minimal: static SVG assets and no new dependency.

## Design direction for v1

This was worked out before the handoff. It is grounded in the audit: build on it, and change it only with a reason.

1. **New module `market/groceries.py`**, about 250 lines and patterned on `contract_review.py`. It holds:
   - the stores;
   - the items vocabulary, with the 8 demo items plus a few extra, 12 at most, kept in a fixed order;
   - the seeded flyer and basket pricing;
   - the ranking key;
   - the deterministic item and line parser.
2. **Offer ids.** G1 is Corner conventional; G2 is Greenleaf conventional; G3 is Greenleaf organic; G4 is Harvest organic; G5 is Valley organic.
   - The sellers `corner`, `greenleaf`, `harvest` and `valley` are appended after `willow`. That gives ports +6..+9, and existing ports do not move (I2).
   - `deliverable_kind` is `"grocery_basket"`, and the mode is the produce line, `conventional` or `organic`.
3. **Weekly prices (D1).** Each card's extension params carry `store`. Its fields:
   - `distance_tenths`, for example 42;
   - `delivery_cents`, for example 700;
   - `items`, the vocabulary order;
   - `flyer`: for each offer id, 4 weeks × items, each a price in cents or `null`.
   
   The card stays static per epoch (I3), and the exact-card check keeps working: `_agent_card` and `_card_params` take the run's grocery seed, read from `<run>/grocery_market.json`. `init` writes that file with a random 16-hex seed, or the seed `demo` when given `init --grocery-seed demo` (D4). `--rotate-tls` keeps it.
   
   The current week is 1 + the number of delivered grocery orders. That count lives in the buyer-owned `<run>/grocery_orders.json`, which is private (0600), written by atomic replace, and holds `{delivered, last_items}`. Weeks above 4 cycle through the flyer.
   
   Generate the flyer with `hashlib.sha256`, never `hash()` (I10).
4. **Demo flyer**, in whole dollars stored as cents. The item order is spinach, carrots, broccoli, tomatoes, apples, bananas, strawberries, avocados.

   | Offer | Week 1 prices (sp, ca, br, to, ap, ba, st, av) | 7-item total | Week 2 prices | Week 2 total |
   |---|---|---|---|---|
   | G1 Corner | 6, 3, 5, 6, 7, 3, 8, av 4 | 38 | 6, 3, 5, 6, 7, 3, 8, av 4 | 42 for 8 items. Excluded in week 2 (not organic) |
   | G2 Greenleaf conventional | 7, 4, 6, 7, 8, 4, 10, av 5 | 46 | 6, 3, 5, 6, 7, 3, 9, av 4 | 43 for 8 items. Excluded in week 2 |
   | G3 Greenleaf organic | 8, 5, 7, 8, 9, 5, 10, av 6 | 52, delivered $55 | 7, 4, 6, 7, 8, 4, 10, av 6 | 52, delivered **$55, wins** |
   | G4 Harvest | 8, 4, 7, 9, 9, 5, 10, av null | 52 | 8, 4, 7, 8, 9, 5, 9, av null | 50, 7/8 items |
   | G5 Valley | 7, 4, 6, 6, 8, 4, 9, av 5 | 44 | same as week 1 | 49, delivered $63, over budget |

   Week 1 delivered totals: G1 $45 < G2 $49 < G3 $55 < G4 $57 < G5 $58, so G1 wins. Week 2 under the organic rule: G3 and G4 are both $55, and G3 wins on 8/8 against 7/8.
5. **Ranking.** The key is `(not eligible, -items_supplied, delivered_cents, seller_id, offer_id)`, which gives a unique minimum (I12).
   - An offer is eligible when four things hold: the line passes the rule (an organic rule requires `organic`); `total_cents <= cap*100` (an inclusive cap, D3); the seller is not excluded; and at least one item is supplied.
   - Reason labels: "Not organic", "Over budget: $63 > $60", "7/8 items: no avocados".
   - `_product_of` is fixed for the third kind (I5).
6. **Wire (D2).** A grocery order body is `{offer_id, revision, mode, format:"grocery_basket", basket:{week, items, subtotal_cents, delivery_cents, total_cents}}`, with **no credits field**. The key sets differ per kind. The receipt basket is `{week, lines:[[item, cents]...], delivery_cents, total_cents}`, or `null` when declined.
   - The seller re-prices from its own flyer. A total mismatch gets `price_mismatch`; an out-of-stock item or a bad week gets `invalid_terms`.
   - The buyer re-derives the receipt basket from the card, the way it re-runs a contract review today.
   - All amounts are strict integers with bounds. `discover` gets a sort key that does not depend on credits (C4).
7. **Cognee.** The datasets are `grocery_offers_v1` and `grocery_rules_v1`, loaded by `load-groceries` from `data/groceries.txt`. That file holds G1-G5 as static traits plus B3: "Harbor needs groceries within 60 dollars a week, delivery included, conventional or organic", with the usual 7-item list.
   - **F3 grammar:** `F3 vN Harbor requires organic groceries within N dollars for B3, replacing vN-1, saved <ts>Z, from note <uuid>.` The mode `any` reads "conventional or organic groceries".
   - It reuses `_correction_suffix`, since the cap is at most the brief's $60, inside 1..99 (I4).
   - Readiness keys are all-or-nothing, as `_CONTRACT_KEYS` are.
   - Add `"F3"` to the reasons allowlist at `memory.py:1241` (I6), and add groceries to `rule_state` and `pins_truth`.
8. **Chat and intent.**
   - `PRODUCTS` gains `groceries`.
   - `FilterState` gains `items`, a tuple of at most 12 entries in vocabulary order, and `line`, one of `organic`, `any` or None. `cap` is whole dollars for groceries. A product-aware money formatter prints "$60" or "5 credits".
   - The intent product choice gains "groceries", with a `_GROCERY_RE` keyword fallback. A dollar budget parser reads `$N`, `N dollars` and "under $N", where under means at most (D3).
   - A deterministic item parser handles "same list", "usual" and "veggies and fruit" as the base list. The base is the last delivered list, or else the brief list (D6). "plus" and "add" add items; "without" and "no" remove them.
   - `NOTE_HEADS` gains `("groceries","rule","organic"): "Groceries must be organic"` and its siblings, so the reply is "I noted: groceries must be organic." `CORRECTION_MODES` gains the grocery modes.
   - Pins `MODE_KEYS` gains groceries. `describe_pins` produces "organic produce, $60 budget".
   - Test the seller-name collisions: "corner store", "harvest season" (C7).
9. **Voice (D5).** `TIER_SPOKEN` gains organic and conventional groceries. A new `say_dollars` speaks a delivered total, which fits `say_number` because the total is at most the cap, at most $99. Confirmation accepts "fifty five dollars", "55 dollars" and "$55". A separate USD ledger key holds a cap of $60 per conversation, kept apart from the 10-credit cap (I8).
10. **Web and page.**
    - Add 4 logo entries (`image/svg+xml`) to `STATIC_ALLOWLIST`. The CSP stays as it is.
    - Feedback modes gain groceries, with "grocery rule" wording.
    - Discover rows carry `logo` from the registry, which is a server constant and not taken from the card.
    - `companyCard` shows an `<img>` logo, with `alt=""` because the name sits beside it, in place of the letter initial (`app.js:254-256`). The logo also appears in the Agent Card panel and on the receipt.
    - A grocery `tierRow` reads like "Organic · 8/8 items · $52 + $3 delivery = $55 · 1.1 mi".
    - A grocery receipt view lists the lines, the delivery fee and the total.
    - Wording changes in `index.html` cover the placeholders and "Budget per week".
11. **Logos (D7).** Four original SVGs in `market/static/logos/`, each 1.5 KB at most with viewBox 0 0 48 48:
    - `corner.svg`: a storefront awning;
    - `greenleaf.svg`: a leaf;
    - `harvest.svg`: a wheat sheaf in a basket;
    - `valley.svg`: hills and a sun.

    A test parses each file and allowlists its elements and attributes: no `script`, no `on*` handlers, no `href`, no `foreignObject`, no external `url()`.
12. **Deploy code only; deploying is a separate go.**
    - `bootstrap-run` runs `load-groceries` when `data/groceries.txt` ships, and `init --grocery-seed demo` for protected runs.
    - `run-state` reports groceries, and `corrected` includes F3 (C2).
    - `luxor_verify_app.py` gets a grocery chat step.
13. **Tests, failing first.** Each of these is written to fail before its code exists:
    - an exact replay of the demo script for week 1, teaching, pinning and week 2, using `FakeCogneeSDK` and the in-process cluster;
    - catalog determinism across `PYTHONHASHSEED` values, checked in a subprocess;
    - hypothesis properties: the winner is unique; it is under the cap; organic never picks conventional; total = sum + delivery;
    - the directory fits 16 KiB at the schema maximum (I9);
    - strict wire bodies, and the seller declines;
    - F3 and its reasons;
    - parsers and notes;
    - the SVG allowlist;
    - page-harness rendering of the logo `<img>`;
    - an update to `tests/test_contract_market.py:64-65` (C3).
14. **Phases.**
    - P1: the `groceries.py` core and data.
    - P2: registry, wire, peers, the `init` seed and the CLI.
    - P3: memory, F3, buyer search and purchase, the order-state file.
    - P4: chat, intent, pins, voice, web.
    - P5: page and logos.
    - P6: deploy tooling, README, full gates.

## Open questions

D1-D7 in the audit each carry a recommended default. The planner did not ask the user, because the BRIEF settles scope. Put them in the v1 "Open decisions" section with their defaults. The security-relevant one is **D5, the voice USD cap**: say so in the report to the user.

## Next step

1. Read the skill: `~/.claude/skills/feature-implementation/SKILL.md` and `references/orca-dual-agent.md`.
2. Read `plans/grocery/BRIEF.md` and this audit.
3. Re-read only the code you need to confirm citations.
4. Write v1, then the second audit, then v2.
5. Score Antigravity's v2 and notify. Do not implement.
