# Grocery selling agents: second audit of the v1 plan

- Author: Claude planner (Claude Opus 5.5, xhigh), feature-implementation skill, Orca dual-agent flow
- Written: 2026-12-16 12:42:41 PST (timezone: America/Los_Angeles)
- Repository: A2A SS Marketplace (`et/a2a-pqc` on Entire; GitHub `HRMXGO/a2a-pqc` is a mirror)
- Worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`, branch `cd/grocery-agents`
- Base commit: `6195cca5f1d68abaceb73a3fe7492fffd2165627`, equal to `origin/main` (re-checked with `git fetch` this session). The checkout is clean apart from `?? plans/grocery/`
- Subject: `plans/grocery/claude/grocery_agents_20261216_122623_v1.md` (v1)
- Inputs: `plans/grocery/BRIEF.md`, the first audit `grocery_agents_audit_20261216_120936.md`, handoffs `grocery_agents_handoff_20261216_122500.md` and `…_123144.md` (12 audit leads)
- Method: every lead and every v1 contract that names a `path:line` was read against the code at the base commit. The numbers below were measured with scratchpad scripts, and no repository file was changed.
- Exposure: an earlier session's search showed single lines of Antigravity's audit (lines 45, 53, 186, 201) and of its v1 (lines 17, 100, 107, 276, 333). Nothing under `plans/grocery/antigravity/` was opened for this audit.
- This is the one second audit the skill allows. v2 must answer each finding (§3).

## 1. Findings

Severity is the impact if v1 were implemented as written. **Medium** means a wrong purchase, wrong money, or a guard that fails open. **Low** means wrong text, a wrong test, or a wrong number.

### F1 (medium): `purchase` maps every non-contract kind to captions

- **Evidence.** `market/buyer.py:1362-1364`:
  `product = "contract_review" if kind == "contract_review" else "captions"`, then
  `memory = await (self._recall_contracts() if product == "contract_review" else self._recall_market())`.
  v1 §5.10 fixes only `_recall_for` (`:1304-1311`) and `_product_of` (`:763-764`). This third copy of the mapping
  is not mentioned.
- **Impact.** A grocery `offer_id` would be ranked against the caption decision (F1 rules, credits). Depending on
  where the grocery dispatch sits, it either fails with `conflicting_evidence` or applies a caption rule to a grocery
  basket. Either way the Buy tap after the week-1 search fails or decides against the wrong rule.
- **Correction.** `purchase` takes the product from `KIND_PRODUCTS[kind]` and recalls through the same
  product → recall map that `_recall_for` and `pins_truth` use. Then no code path keeps a two-product `if` for this
  mapping. Test: a grocery purchase recalls grocery memory only (spy on the adapter), and the caption and contract
  purchases recall what they recall today.

### F2 (medium): the price shown and the price bought can differ by a week

- **Evidence.**
  - In v1 §5.10, `purchase` reads the week from `read_grocery_orders` when the purchase runs, not when the search ran.
  - In the same tab this is safe: `showPurchase` calls `clearOffers()` (`market/static/app.js:878-895`), so a second
    Buy needs a new search.
  - A purchase from a second tab, or a direct `POST /api/buy` with an `offer_id` from an older search, runs after
    another delivery has advanced the week. The worker then prices week N+1, while the user saw week N.
- **Impact.** The user can be charged a total they were never shown (a different week's flyer). The seller check
  passes, because buyer and seller both price week N+1. The voice path has `expect` for this exact reason
  (`market/buyer.py:776-789`, `:1374`). The tap path has no equivalent for a grocery basket.
- **Correction.** The grocery purchase body and kwargs carry the shown `week` (strict int 1..4) and `total` (strict
  int 1..99). `purchase` recomputes the quote at the current week and refuses with `bad_request` "The prices changed
  since your search. Search again." when either differs. Nothing is sent to a seller. The page sends both from the
  selected row. The checks run in the worker, in the same op that writes the delivery, and the worker runs one op at
  a time (`market/peers.py:1073-1154`), so a check-then-act race is impossible. Tests: a stale week is refused with
  no seller traffic, and a stale total is refused.

### F3 (medium): the dollar budget does not reach `plan_chat`'s refine, conflict and range checks

- **Evidence.**
  - `refines` is computed from `intent.budget.status` before the product is known (`market/intent.py:817-823`).
  - The conflict and out-of-range clarify replies use credit wording (`market/intent.py:855-863`).
  - `_BUDGET_PATTERNS` treat "under N" as N-1 (`market/intent.py:244-264`), and `_END` accepts the end of a clause.
    So "Same list, plus avocados. Under 60." reads as 59 credits.
  - "under $60" matches no credits pattern today, because `$` breaks `\s*`. That is safe, but only by accident.
  - v1 §5.11 adds `parse_dollars` and says "for groceries: it uses `intent.dollars`". It does not say how `refines`,
    the conflict and range replies, or the clarify options change. Today all of them read only the credits budget.
- **Impact.** In a grocery conversation, "under 55" would refine with a credits budget of 54 rather than $55. A
  dollar amount out of range would be answered "… credits". A follow-up message with only a budget ("Under $50")
  would not count as a refinement, so the product would not carry over and the reply would ask which product.
- **Correction.**
  - `refines` counts `intent.budget.status != "none" or intent.dollars.status != "none"`.
  - Once the product is known, one helper picks the budget: `dollars` for groceries, `budget` otherwise. Conflict,
    `out_of_range`, `cap` and `mentioned` all read that helper.
  - The dollar wording is "Which budget did you mean: $55 or $60?" and "A grocery budget is a whole number of dollars
    from 1 to 99."
  - `parse_dollars` accepts `$N`, `N dollars|bucks|usd`, and a bare number after a max-word with the same `_END`
    rule. "under/below/less than" is inclusive. `$60.00` is 60, and any other fraction is `out_of_range`.
  - Tests: "Under 60." in a grocery conversation is $60. "Under $60" in a caption conversation does not set credits.
    A budget-only follow-up carries the grocery product. Both clarify texts are in dollars.

### F4 (medium): the deploy verifier's "read-only" `purchase:` step would advance the protected demo's week

- **Evidence.**
  - `deploy/luxor_verify_app.py:6-9` and `:30-31` list `purchase:QUERY[:SELLER]` as a read-only step that is safe
    on the demo run.
  - `WRITE_STEPS = {"feedback", "cut", "restore"}` (`:57`), and the protected-run refusal checks only `WRITE_STEPS`
    (`:168-174`).
  - In v1, a grocery purchase writes `grocery_orders.json` (`delivered + 1`, §5.8), and v1's own switch-run guard
    then treats that run as no longer fresh (§5.14, I13).
- **Impact.** Running `purchase:groceries` against the live demo, a natural smoke step after this feature, would put
  the demo on week 2 with no warning. The next presenter would see week-2 prices and a "same list" of the verifier's
  items. That breaks the approved script. The guard that exists to protect it (the protected-run list) would let the
  step through.
- **Correction.**
  - The verifier treats a `purchase:` step whose selected offer is a grocery offer (`deliverable_kind ==
    "grocery_basket"` on the row, checked before `/api/buy`) as a write. It is refused on protected runs and needs
    `--allow-writes` elsewhere. Caption and contract purchases stay read-only, as today.
  - The docstring and the runbook say why.
  - `deploy/luxor_remote.sh run` needs no change: the CLI `buy` command is caption-only (`market/__main__.py:93`).
  - Test in `tests/test_luxor_deploy_guards.py`: a grocery `purchase:` step on demo is refused before any POST to
    `/api/buy`.

### F5 (low): seller receipts and v1's seller-decline tests

- **Evidence.**
  - The seller's price check reads `order["credits"]` (`market/peers.py:305`), and both receipt paths pass
    `credits=order["credits"]`: the declined path at `:321-329` and the ok path at `:331-339`.
  - `execute_order` reads `selected_offer["credits"]` and compares `receipt["credits"]` (`:674`, `:771`).
  - v1 §5.6 describes the grocery branch but not that the **declined** receipt also needs it.
  - v1 §12 lists "week 5" and "a `credits` field" as seller declines. Neither reaches the seller: `make_order_body`
    raises at the buyer, and a raw sealed body fails `validate_order_body` inside `open_envelope`
    (`market/wire.py:709-711`). The broker relays the ciphertext, and the seller answers HTTP 400
    `invalid_order_body`, counted in `orders_rejected`.
- **Impact.** An implementer who follows §5.6 literally would crash with `KeyError` on the first grocery decline.
  The two tests as written would fail for the wrong reason, or be weakened to pass.
- **Correction.**
  - The grocery branch builds both receipts with `basket` and no `credits`.
  - `execute_order` compares `basket` for groceries and `credits` otherwise.
  - The test plan moves "week 5" and "credits field" to wire tests (`make_order_body` raises; a raw sealed body gets
    HTTP 400 `invalid_order_body`).
  - The seller-decline tests keep: total ±1 (`price_mismatch`), an out-of-stock item (`invalid_terms`), and a mode
    mismatch (`capability_unsupported`). Each sends a well-formed body.

### F6 (low): "I noted: groceries must be organic." has a lowercase "g" in the brief

- **Evidence.**
  - `spoken_confirmations` speaks the note's content as written (`market/voice.py:139-141`).
  - `tests/test_voice.py:212` asserts the caption form "I noted: Workshop captions must …" with a capital letter.
  - v1 A4 writes "I noted: Groceries must be organic." The brief writes "I noted: groceries must be organic."
- **Impact.** Nothing changes for the user: speech has no case, and the thread shows "New note: Groceries must be
  organic." Lowercasing the spoken text for every product would change the caption output and break `:212`, against
  the brief's "they should stay".
- **Correction.** v2 keeps the note sentence "Groceries must be organic." and says plainly that the spoken audio
  equals the brief's line. A test asserts the exact spoken text. No casing code is added.

### F7 (low): A1 says the stores appear when the page opens

- **Evidence.** The page lists sellers only after a search (`market/static/app.js:560-594`). Nothing on page open
  fetches `/directory` (no page or deploy caller, confirmed by search).
- **Correction.** A1 becomes: "Searches groceries (or asks in the chat). The four stores appear with their logos,
  distance and delivery fee." The scoped directory (§5.4) depends on this, so the page must not start fetching on
  open.

### F8 (low): page wording that v1 §5.13 misses

- **Evidence.**
  - The unscored branch of `showSearch` names captions or contracts (`market/static/app.js:572-578`).
  - The outcome sentence says "lowest price" (`:593`), and grocery ranking is list match, then delivered total.
  - `job.request_budget` is printed in credits (`:590-591`).
  - `restart()` reuses `lastQuery` (`:1023-1044`). v1 covers only `narrowing()` there.
- **Correction.**
  - The unscored grocery text is "Grocery memory isn't loaded, so these stores are listed but not scored."
  - The outcome is "best list match, then lowest delivered total".
  - The budget is in dollars.
  - `restart()` re-runs the grocery search with `lastQuery`, `items` and `line`.
  - All four go into the page-harness scenario.

### F9 (low): `_rank_matches` must branch to groceries before its `lowest` loop

- **Evidence.**
  - `_rank_matches` computes `lowest[kind]` from `tier["credits"]` for every match (`market/buyer.py:836`) before
    any product branch.
  - The timeline and `_rule_job` texts are product-specific (`:1110-1224`).
- **Impact.** Grocery rows have no `credits`, so the loop raises `KeyError` unless the grocery branch returns first.
  The decision timeline would describe a caption job.
- **Correction.** v2 states the order: `if product == "groceries": return _rank_groceries(…)` is the first statement
  of `_rank_matches`. `build_decision_timeline` and `_rule_job` gain grocery wording: "Grocery brief: conventional or
  organic, $60 a week, delivery included" and "Week 2 list: 8 items".

### F10 (low): Gemini contract test, README choices, and the word "budget"

- **Evidence.**
  - `tests/test_intent.py:402-412` asserts the exact product criteria set and that the word "budget" does not appear
    in `DECISION_QUESTIONS`. A model must never read budgets.
  - `README.md:83` lists the product choices.
  - v1 C5 names `tests/test_intent.py:404` but not the "budget" constraint.
- **Correction.** The new `groceries` criterion avoids "budget" (v1's wording already does: "Groceries for the week:
  fruit, vegetables or a shopping list delivered from a store, organic or not."). v2 names the constraint so a later
  edit does not add it. README:83 gains "groceries".

### F11 (low): "Never hire Corner for groceries." reads oddly

- **Evidence.** `compose_note` writes `Never hire {who} for {subject}.` (`market/chat_session.py:306-308`), and
  `_note_patterns` parses the same sentence back (`:371-372`).
- **Correction.** Keep the template, since pins and notes parse it back, and set
  `NOTE_SUBJECTS["groceries"] = "groceries"`. "Hire" is the marketplace's verb for every seller, and the user can read
  the sentence. Changing the verb for one product would need a second template, a second parse pattern and a
  second pin grammar, which is more code for no requirement. v2 records this as a decision (D10) so the reviewer sees
  it was considered.

### F12 (low): the A-table skips two lines of the brief's script

- **Evidence.** The brief has "Wait, none of this is organic." before the rule. v1 tests it only as a parser case
  (§12). v1 also never says what the search that follows A4 shows.
- **Impact.** Both messages refine the conversation, because `parse_line` reads "organic". So each reruns the search
  at the week the run is now on. After the week-1 delivery that is week 2, with the prior 7 items. The demo would
  show results the plan never stated.
- **Correction.** v2 adds rows A3b and A4 with the computed week-2, 7-item organic ranking:
  - Greenleaf organic: $46 + $3 = $49 (pick);
  - Harvest: $50 + $5 = $55;
  - Valley: $44 + $14 = $58.

  Corner and Greenleaf conventional show as "Not organic". "Wait, none of this is organic." makes no note (it is not
  lasting). It refines only the session. The demo table makes these sums deterministic, and a test asserts them.

### F13 (low): the second-degree consequences omit process count and memory

- **Evidence.** `PeerCluster` spawns one subprocess per role in `SELLER_OFFSETS ∩ manifest roles`
  (`market/peers.py:919-1012`). Measured: importing `market.peers` costs about 52 MB max RSS per process. The Luxor
  sandbox has `MEMORY_MB=4096` (`deploy/luxor_deploy.sh:55`). Measured cluster start with 6 roles: 0.18 s (3 runs).
- **Correction.** Add C14 to v2: 4 more peer processes, about +210 MB RSS and an estimated +0.1 s cluster start.
  Phase P2 measures both, and the README "Verified" section reports them. This is within the sandbox, and no design
  change is needed.

### F14 (low): test port blocks too small for 9 sellers

- **Evidence.**
  - `tests/test_luxor_contract.py:39-41`: `PORT_BLOCK = 8`, "with headroom so adding a seller cannot push a peer
    outside the reserved block". `serve` takes `base`, the broker `base + 1`, and the sellers `base + 2 …` (`:255-256`,
    `market/web.py:1269-1274`). Nine sellers reach `base + 10`.
  - Several full-cluster tests reserve 4 ports (`tests/test_peers_review_t6.py:68`, `:94`, `:112`;
    `tests/test_restart.py:135`). They already leave Cedar and Willow outside the block, and would leave 6 sellers
    outside.
- **Impact.** Flaky "port busy" failures under parallel worktree runs, which the comment at `:39-41` was written to
  prevent.
- **Correction.**
  - `PORT_BLOCK = len(TLS_LEAF_ROLES) + 3`: serve, plus each role, plus 2 headroom.
  - The full-cluster tests reserve `len(TLS_LEAF_ROLES)`, as `tests/test_peers.py:355` and `tests/test_web.py:448`
    already do.

### F15 (low): two v1 numbers replaced by measurements

- **Evidence and correction.**
  - **I18.** The filter context at the schema maximum (12 items, 9 excluded sellers, cap 99, line
    `not_mentioned`) measures **368** characters with the real format (`FILTERS_PREFIX` + compact sorted JSON,
    `market/chat_session.py:211-217`), not 374. The bound still holds with 32 to spare.
  - **§9 card and quote costs**, measured with a prototype of the v1 generator (n = 2,000 to 20,000):
    - building 5 flyers (240 SHA-256 hashes) takes 93.3 µs;
    - the `lru_cache` hit for 5 flyers takes 0.171 µs, 546x less;
    - comparing a two-tier flyer card takes 0.22 µs;
    - an 8-item quote takes 0.13 µs;
    - a two-tier flyer adds 407 JSON bytes per card.
  - **§9 scoped directory**, measured with real TLS 1.3 in-process sellers, 400 timed calls after 30 warm-ups:
    5 cards p50 0.702 ms, 3 cards 0.520 ms (1.35x), 2 cards 0.434 ms (1.62x). The caption target (p50 ≤ 0.60 ms) is
    met with today's cards. P2 re-measures with the grocery cards present.
  - §9 must cite the baseline script as it is reproduced in handoff `grocery_agents_handoff_20261216_123144.md`, not
    the scratchpad path, which can be cleared.

### F16 (low): phase P4 is too large for one review

- **Evidence.** v1 P4 spans `chat_session.py`, `intent.py`, `pins.py`, `voice.py` and `web.py` (about +230 lines of
  product code, per v1 §6.1) and ends with the whole demo script.
- **Correction.**
  - **P4a.** Chat, intent and pins: pure modules, unit-tested, with no web.
  - **P4b.** Voice and web, ending with A1-A9 through the web API.

  Each phase stays reviewable and has its own exit check.

## 2. Areas examined with no finding

| Area (lead) | What was checked | Result |
|---|---|---|
| Seller processes (1) | `PeerCluster` spawn set, `peer` role choices and per-seller port flags (`market/__main__.py:104-110`), deploy scripts | Grocery sellers start from `SELLER_OFFSETS` automatically. Nothing in `deploy/` lists sellers |
| Filter context (2) | Format and bound | Holds: 368 ≤ 400 (F15 corrects the number only) |
| Discover callers and telemetry (3) | `discover()` callers; `directory_hits` assertions `tests/test_directory.py:100-124` | Only `buyer._discover_matches` calls it in production. Unscoped calls keep today's counts |
| Card strictness (4) | Card params today | No bool or float in `params` (`required: True` is in `ext`), so `_strict_numbers` changes no current card |
| Order-state owner (5) | Worker process parent | The worker is a child of the web process (`BuyerWorkerController`), so both run as the same user. The voice-style owner and mode check (`market/voice.py:250`) is sound for `grocery_orders.json` |
| Signatures v1 cites (7) | `_recall_top_k`, `init_run_crypto(paths)`, `--rotate-tls`, `_correction_suffix`, `_validate_rule_history`, `Board.baselines`, `describe_pins`, `_note_patterns` `_CAP` | All exist as cited |
| Body bound (9) | `MAX_API_BODY_BYTES = 4096` against a 12-item body | About 300 bytes, which fits |
| Write atomicity (10) | `_atomic_write_json` (`market/memory.py:441-454`) | Atomic replace is enough with F2's week check |
| Manifest key | Readers of `crypto_manifest.json` | `run_tls_roles` reads `.get("roles")` and tolerates other keys. Rotation rewrites only leaves (`market/wire.py:188-220`; `tests/test_t5_fixes.py:127-138`) |
| Rule cap for F3 v1 | `note_permanent` (`market/buyer.py:1479-1481`) | A note without a cap takes the brief cap, so F3 v1 is organic within 60 as v1 states |
| Directory size (I9) | 9 cards at 2-digit prices | About 9-10.5 KB, under `MAX_WIRE_BYTES` 16 KiB |
| Pins greeting | `Board.baselines` (`market/pins.py:237-248`), `Pin.make` (`:119-124`) | v1's grocery-only cap fallback is needed and sufficient. Caption greetings do not change |
| Same-tab double buy | `showPurchase` → `clearOffers()` | Not possible (F2 covers other tabs) |
| One writer for the week (I15) | `BuyerWorkerController.call` lock and `memory_busy` (`market/peers.py:1389-1394`); timed-out worker SIGKILLed (`:1277-1290`) | v1's citation is correct. Because the write is atomic, a kill leaves the old or the new file. A kill between the verified receipt and the write leaves the week where it was, so the week can never advance without a verified receipt. v2 states this under I15 |

## 3. What v2 must contain

v2 is self-contained, with a "Changes from v1" section that maps each change to F1-F16. Every v1 decision that no
finding touches stays as it is. D5 (voice purchases of groceries: tap-only by default) stays the user's
security-relevant open decision.
