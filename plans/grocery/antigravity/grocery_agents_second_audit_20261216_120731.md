# Second Audit of V1 Plan: Grocery Selling Agents in the A2A SS Marketplace

- **Timestamp:** `2026-12-16 12:07:31 PST (-0800)`
- **Planner:** Antigravity (`Gemini 4 Neon (XHigh)`)
- **Repository:** `entire://aws-us-east-2.entire.io/et/a2a-pqc/a2a-pqc`
- **Worktree:** `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`
- **Branch:** `cd/grocery-agents`
- **Base commit:** `origin/main` @ `6195cca` (verified unchanged since first audit)
- **V1 plan audited:** `plans/grocery/antigravity/grocery_agents_20261216_120354_v1.md`

---

## 1. Findings Against V1 Plan

### F1 — HIGH: `_search_query`, `Binding`, `handle_chat_resume`, and `narrowing()` lacked `items` forwarding
- **Evidence:** `market/web.py:262-292` (`_search_query` rejects any body key outside `keys | {"budget", "exclude"}`), `market/web.py:761-768` (`handle_chat_resume` only sends `query`, `budget`, `exclude`), `market/voice.py:170-183` (`Binding` has no `items` field), `market/web.py:1004-1014,1080` (`handle_voice_challenge`/`handle_voice_confirm`), `market/static/app.js:742-743,836-837,864-868`.
- **Impact:** Sending `items` on `/api/ask`, `/api/buy`, `/api/voice/challenge`, or resuming a Week 2 conversation would fail with `400 bad_request` or silently drop `"avocados"` and fail voice purchase with `409 offer_changed` (`$50 != $55`).
- **Correction for V2:** Allow optional `"items"` (and `"quality"`, see F14) in `_search_query`, validate strictly in `_narrow_kwargs` (`validate_items`, `validate_quality`), forward through `narrowing_kwargs` (`market/peers.py:1056`) and `Binding` (`market/voice.py:170`), emit `"items"` in `plan_chat` and `handle_chat_resume`, and track `searchedItems` in `app.js` while preserving exact substring `"searchedBudget ? { budget: searchedBudget } : {}"` (`tests/test_chat_web.py:323`) and `...narrowing()` (`tests/test_web_t7_fixes.py:295`).

### F2 — HIGH: `MarketplaceClient.execute_order` signature must stay backward-compatible
- **Evidence:** `market/buyer.py:1380` calls `self.client.execute_order(selected, required_mode=selected["mode"])`; `tests/test_chat_web.py:51-54` mocks `lambda tier, required_mode: ...`; `tests/test_contract_market.py:142` asserts `kwargs == {"required_mode": "full"}`; `tests/test_matching.py:99` asserts `assert_awaited_once_with(decision["selected"], required_mode=mode)`.
- **Impact:** Adding a new keyword argument to `execute_order` would break existing unit/chat/contract tests.
- **Correction for V2:** Attach the evaluated `"grocery_order"` dict directly onto `selected` inside `_rank_matches`, keeping `execute_order(selected_offer, *, required_mode)` signature 100% unchanged.

### F3 — HIGH: `Board.baselines()` dropped `$60` cap when grocery rule note omitted an explicit budget
- **Evidence:** `market/pins.py:237-248` computes `cap = next((p.filters.cap for p in mine if p.filters.cap is not None), None)`. In the approved Week 1 flow (`plans/grocery/BRIEF.md:23`), the user teaches `"From now on, my groceries need to be organic."` (no budget mentioned), so `compose_note` writes `"Groceries must be organic."` (`p.filters.cap is None`), while `p.rule == ("organic", 60)` (inheriting `B3`'s `$60` cap). `describe_pins(board.baselines())` (`market/pins.py:251-271`) only sees `FilterState`, so it would output `"I remember: organic produce."` and miss `"$60 budget"` (`plans/grocery/BRIEF.md:24`).
- **Impact:** Fails the approved Week 2 greeting `"I remember: organic produce, $60 budget."`.
- **Correction for V2:** In `Board.baselines()`, when `product == "groceries"` and `cap is None` and a grocery `rule_pin` exists, use `rule_pin.rule[1]` (while leaving `"captions"` and `"contract_review"` unchanged so `tests/test_pins.py:198` and `tests/test_pins_web.py:49` stay green).

### F4 — HIGH: `CANONICAL_QUERIES[("groceries", "organic")]` must NOT filter Corner Fresh out of `_discover_matches`
- **Evidence:** `market/buyer.py:750-756` (`_matches_query`) drops any tier whose tags/description lack a search term; `plans/grocery/BRIEF.md:24` explicitly requires Week 2 to show `"Corner excluded (no organic)"` alongside Valley (over budget), Harvest (`7/8`), and Greenleaf (`8/8`).
- **Impact:** If `CANONICAL_QUERIES[("groceries", "organic")]` were `"organic groceries"`, Corner Fresh (`CF1`, conventional only) would vanish before `_rank_matches` ran, hiding the visible `"Rejected · Conventional only"` explanation.
- **Correction for V2:** Map ALL grocery canonical queries in `CANONICAL_QUERIES` to `"groceries"` so all 4 stores (5 tiers) enter `_rank_matches`, where Cognee's `F3` rule (or pre-pinning session `quality="organic"`, see F14) visibly marks conventional tiers `Rejected · Conventional only`.

### F5 — HIGH: Pre-pinning session-only `"organic"` request needs a tightening `quality` narrowing kwarg
- **Evidence:** Between teaching `"From now on, my groceries need to be organic."` and clicking **Make this a permanent rule**, Cognee's `B3` rule still says `mode = "any"`. With `query = "groceries"` (F4), `_rank_matches` would still pick Corner Fresh (`$45` conventional) unless the session's `quality = "organic"` narrows the search.
- **Impact:** Immediately after saying `"From now on, my groceries need to be organic."`, the live search would fail to switch from Corner Fresh to Greenleaf organic until after pinning.
- **Correction for V2:** Add optional `quality: str | None = None` narrowing kwarg (`validate_quality`: `"organic"` only; can tighten `any -> organic`, never loosen an `F3` `"organic"` rule back to `"any"`) through `_search_query`/`_narrow_kwargs`, `narrowing_kwargs`, `BuyerService.search`/`purchase`, `_rank_matches`, `Binding`, and `app.js` `narrowing()`.

### F6 — HIGH: `"Wait, none of this is organic."` must not be misclassified as `conventional`
- **Evidence:** `plans/grocery/BRIEF.md:23`: *"Groceries arrive; user: 'Wait, none of this is organic.' User teaches by chat or voice: 'From now on, my groceries need to be organic.'"*
- **Impact:** Naive negation regexes (`not/no/none ... organic`) in `keyword_slots` would misread `"Wait, none of this is organic."` as requesting `conventional` groceries instead of complaining that organic is missing.
- **Correction for V2:** Restrict `_GROCERY_CONV_RE` to explicit conventional intent (`\bconventional\b`, `\bnon[\s-]?organic\b`, `\bregular\s+(?:produce|groceries)\b`, `\b(?:don't|do\s+not|dont)\s+need\s+organic\b`, `\borganic\s+is\s+(?:not\s+needed|optional)\b`). Add `"Wait, none of this is organic."` as an explicit test case in `tests/test_groceries_chat.py`.

### F7 — HIGH: `market/web.py` hardcoded `credits(...)` in `_permanent_confirmations` and `_release`
- **Evidence:** `market/web.py:320,323,340` (`_permanent_confirmations`) and `market/web.py:919` (`_release`) unconditionally format rule caps with `credits(...)`, which would print `"organic groceries required within 60 credits"` on permanent grocery rules and unpins. Also `market/buyer.py:878-902`, `1118-1134`, `market/__main__.py:140`, and `market/static/app.js:315,332,407,512,591,779,875,891,1041` hardcode `credits`.
- **Impact:** Violates `BRIEF.md:20` ("Budget in USD, not credits") in thread confirmations, rule history, timeline, CLI, and UI.
- **Correction for V2:** Introduce a single shared `format_amount(amount: int, product_or_currency: str) -> str` helper (`"$60"` for groceries/`usd`, `"5 credits"` otherwise) used across `chat_session.py`, `buyer.py`, `web.py`, `__main__.py`, and `formatPrice(amount, currency)` in `app.js`, plus a regression test asserting `"credit"` never appears in any grocery API/UI/voice string.

### F8 — MEDIUM-HIGH: `market/memory.py:1587,1740-1747` dataset UUID isolation checks miss cross-product pairs
- **Evidence:** `load_build_decision` (`market/memory.py:1740-1747`) only checks collision against `offers_dataset_id` and `rules_dataset_id` (missing contract & grocery UUIDs); `load_contracts` (`1587`) checks captions + build (missing grocery UUIDs if `load-groceries` ran first).
- **Impact:** A mocked/buggy Cognee returning a duplicate UUID between `build`, `contract`, and `grocery` datasets would bypass isolation checks if loaded in non-default order.
- **Correction for V2:** Add a single `_all_dataset_ids(ready)` helper in `market/memory.py` used by `read_readiness`, `load_contracts`, `load_groceries`, and `load_build_decision` so every dataset UUID is proven pairwise distinct regardless of load order.

### F9 — MEDIUM-HIGH: `market/static/app.js:1023-1044` (`restart()`) lacked `"groceries"` branch
- **Evidence:** `app.js:1024-1039` checks only `const contract = product === "contract_review";`, falling through to captions (`data.recalled`, `"the workshop brief"`, `credits(rule.cap)`) whenever `product === "groceries"`.
- **Impact:** Clicking **Restart 💡House** while viewing groceries would overwrite the memory panel with caption rules (`B1`) and `"credits"`.
- **Correction for V2:** Handle `product === "groceries"` in `restart()` by recalling `/api/ask` with `{ query: searched || "groceries", ...narrowing() }`, labeling `"your grocery brief"`, and formatting with `$60`.

### F10 — MEDIUM-HIGH: `market/static/app.js:964-965` (`voiceTurn`) breaks short spoken store names
- **Evidence:** `app.js:964-965` checks `!text.toLowerCase().includes(voiceChallenge.seller.toLowerCase())`. If `voiceChallenge.seller` is `"Corner Fresh"` and the user says `"buy Corner, conventional groceries, forty five dollars"`, `includes("corner fresh")` is `false`, falsely classifying the confirmation as `movedOn` and routing it to `/api/chat` instead of `/api/voice/confirm`.
- **Impact:** Spoken voice confirmation using the store's short name (`"Corner"`, `"Greenleaf"`, `"Harvest"`, `"Valley"`) would fail client-side before reaching `match_confirmation`.
- **Correction for V2:** Match `voiceChallenge.seller.toLowerCase().split(" ")[0]` in `app.js:965` so both short (`"Corner"`) and full (`"Corner Fresh"`) names stay in the confirmation flow.

### F11 — MEDIUM: `app.js:231-237` (`tierRow`) hardcoded caption/contract score text ("Each extra credit costs 2 points")
- **Evidence:** `market/static/app.js:231-237` renders `${fit} ${points.style}/40 · Within budget ${points.budget}/40 · Price ${points.price}/20. The lowest price earns 20 points. Each extra credit costs 2 points.`
- **Impact:** Grocery tiers would display inaccurate credit math and hide list-match (`7/7`, `8/8`, `7/8 — missing avocados`) and distance/delivery breakdown (`$38 + $7 delivery · 4.2 mi`).
- **Correction for V2:** Add a dedicated `tier.deliverable_kind === "groceries"` branch in `tierRow` rendering `matched_count/requested_count items`, subtotal + delivery + distance, missing items callout, and `Rules (quality & budget) / List match / Delivered total` breakdown while keeping `tier.breakdown` intact (`tests/test_web.py:177`).

### F12 — MEDIUM: `FakeCogneeSDK` & `pins_truth` multi-product batching edge cases
- **Evidence:** Inspected `tests/test_memory.py:116-160` and `tests/test_pins_web.py:160-317`. `FakeCogneeSDK.recall` supports multi-UUID `CHUNKS` queries natively, and no test asserts multiple recall calls during `pins_truth`. However, V1 didn't specify what happens if one product's rules dataset is corrupt while others are healthy, or if `ready.json` does not exist yet.
- **Impact:** A single unhandled exception in batched recall could break per-product isolation in `pins_truth` (where `reconcile` expects `rules[product] = {"error": code}` for a failing product and `{"brief": None, "effective": None}` when `not_loaded`).
- **Correction for V2:** Specify exact per-product partition & error isolation inside `MemoryAdapter.recall_all_rules()` (returns `not_loaded` as `{"brief": None, "effective": None}` when `ready.json` or optional product keys are missing; partitions returned chunks by `dataset_id` and validates each product's rule history independently inside per-product `try/except`; runs `_read_reasons()` once across all linked versions).

### F13 — MEDIUM: `tests/test_web.py:123` & `tests/test_web_t7_fixes.py:208-211,283-296` fragile JS/HTML checks
- **Evidence:** `tests/test_web.py:123` asserts exact placeholder `'placeholder="Workshop captions or contract review"'`; `tests/test_web.py:180-181` asserts seller names are absent from HTML/JS; `tests/test_web_t7_fixes.py:285-296` splits `app.js` on exact function headers (`async function loadState()`, `async function search()`, `function showFailure(action, error)`, `function controls()`).
- **Impact:** Renaming those JS functions or leaving grocery store names in static HTML/JS would fail existing tests.
- **Correction for V2:** Explicitly specify preserving those exact function headers in `app.js`, keeping all 9 seller names out of static HTML/JS (extend `test_web.py:180` to verify grocery store names are absent too!), and updating `tests/test_web.py:123` to the new placeholder.

### F14 — LOW-MEDIUM: Grocery stock caching in `create_seller_app` + `grocery_state.json` concurrency/mode safety
- **Evidence:** V1 mentioned reading `grocery_state.json` from seller peers on `handle_agent_card` and `handle_a2a`, without specifying caching or `O_NOFOLLOW`/permission checks.
- **Impact:** Without `O_NOFOLLOW`/mode `0600` checks, a symlinked or group-readable `grocery_state.json` would be weaker than `PinStore`/`VoiceLedger`; without `(st_mtime_ns, st_size)` caching, every `/directory` fan-out would parse JSON 4× unnecessarily.
- **Correction for V2:** Use the exact `O_RDONLY | O_NOFOLLOW` + owner/mode `0600` validation pattern from `PinStore.read` (`market/pins.py:393-400`) and cache parsed `(seed, week)` per `(st_mtime_ns, st_size)` in `create_seller_app`.

---

## 2. Areas Examined With No Findings

- **`market/__init__.py` & `orjson` SCA mitigation (`DLT_USE_JSON=simplejson`):** No new dependencies introduced; `dlt` switch and 4-ID `pip-audit` exception remain untouched (`tests/test_orjson_advisory.py`).
- **TLS 1.3 & hybrid PQC handshake probe (`market/wire.py:94-392`):** `init_run_crypto`, `rotate_run_tls`, `check_tls_leaves`, `build_server_ssl_context`, `build_client_ssl_context`, and `probe_tls13_group_bio` already iterate `TLS_LEAF_ROLES` dynamically (`market/wire.py:34,171,205,255`) — adding 4 grocery sellers to `SELLER_REGISTRY` provisions all 10 TLS leaves and all 9 independent AES-256-GCM key pairs automatically.
- **HTTP Basic Auth, Origin/CSRF middleware, CSP header, 4 KiB API body bound (`market/web.py:59,71-80,428-484`):** No relaxation needed; grocery chat/search/buy payloads fit well inside `MAX_API_BODY_BYTES = 4096`.
- **`market/session_memory.py` (`CogneeSessionStore`):** Completely product-agnostic (`QAEntry`, `apply_candidate_updates`, `apply_served_context_ratings`, `improve`); requires zero edits.
- **`market/static/lighthouse.js` & `market/static/voice.js`:** Product-agnostic (`harbor-state` pose events and Web Speech turn-taking loop); require zero edits (also preserves `tests/test_voice_js.py:32` `# pass 16` untouched).
- **`deploy/luxor_remote.sh` & `deploy/luxor_deploy.sh` secret scrubbing:** `GEMINI_API_KEY` isolation (`intent.env`) and `PROTECTED_RUNS` guard logic remain intact; appending `groceries_*` tokens after `checkpoint=` in `run-state` preserves `tests/test_luxor_deploy_guards.py:392,394`.

---

## 3. Decision Questions

None — every finding is an internal engineering correction grounded in `plans/grocery/BRIEF.md` and existing repository contracts. Proceeding directly to the self-contained V2 Plan.
