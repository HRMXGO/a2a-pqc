# Grocery selling agents: Repository Profile and first audit

- Author: Claude planner (Claude Opus 5.5, xhigh), feature-implementation skill, Orca dual-agent flow
- Written: 2026-12-16 12:09:36 PST (timezone: America/Los_Angeles, PST)
- Repository: A2A SS Marketplace (`et/a2a-pqc` on Entire; GitHub `HRMXGO/a2a-pqc` is a mirror)
- Worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`
- Branch: `cd/grocery-agents`
- Base commit: `6195cca5f1d68abaceb73a3fe7492fffd2165627` (equal to `origin/main`, fetched 12:09 PST)
- Brief: `plans/grocery/BRIEF.md`, including "Store logos (user, added 2026-12-16)"
- Scope: planning only. The user said "Do not implement".

## 1. Repository Profile

| Item | Value |
|---|---|
| Ownership | Own repository. There is no upstream contribution flow. Origin is `entire://aws-us-east-2.entire.io/et/a2a-pqc/a2a-pqc`. To mirror to GitHub, use `GH_TOKEN=$(gh auth token --user HRMXGO)`, never ShinobiTx |
| Default branch | `main`. The lane is `cd/grocery-agents` from `origin/main` 6195cca |
| Other lanes (overlap check) | Running `git diff --name-only origin/main...HEAD` in each lane gave empty output for all three: `A2A_PQC` (main checkout), `chat-intent` and the scratch `wt-deploy`. None of them holds unmerged work, so no files overlap with this lane |
| Toolchain | Python 3.14 locally and 3.13 on Luxor (README). Node v25.9.0 runs the JS tests through pytest. The worktree has no `.venv`; the baseline used `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv` |
| Runtime dependencies | `cognee[anthropic]==1.6.13`, `cryptography==50.0.2`, `aiohttp==3.14.5`, `google-genai==3.10.0`. The feature adds none |
| Dev dependencies | pytest 9.2.0, pytest-cov 7.1.0, hypothesis 6.175.0, bandit 1.9.4, pip-audit 2.10.1 |
| CI | None. There is no `.github/workflows`, so every gate is local and listed in the README "Verified Test" section |
| Planning folder | `plans/grocery/`, untracked. Claude writes only to `claude/` and Antigravity only to `antigravity/` |

### 1.1 Commands and their status

| Command | Status |
|---|---|
| `python -m pytest -q -p no:cacheprovider --cov=market --cov-report=term --cov-fail-under=85` | **Ran OK** on 2026-12-16 at about 12:05 PST: 656 passed, 1 skipped, total coverage 95.19%, 20.23 s (21.36 s wall). Per module: `__main__` 90, `buyer` 98, `chat_session` 100, `contract_review` 99, `intent` 99, `memory` 91, `peers` 92, `pins` 99, `session_memory` 98, `voice` 100, `web` 94, `wire` 94 |
| Node tests (`tests/js/voice_loop.test.mjs`, `tests/page_harness.mjs`) | Ran OK inside the suite above, through `tests/test_voice_js.py` and the page tests |
| `python -m bandit -r market -ll` | Not yet run. It runs at the implementation gate |
| `python -m pip_audit --ignore-vuln PYSEC-2026-4403 … 4406`, `python -m pip check`, `git diff --check` | Not yet run. They run at the implementation gate |
| `MARKET_LIVE_E2E=1 python -m pytest -q -rs tests/test_restart.py` | Not run. It makes paid live calls and needs the user's go |
| Demo bootstrap: `init`, `load`, `load-contracts`, `load-build`, `serve` | Not run. It writes to Cognee live, with LLM calls |

### 1.2 Gates

- Coverage: the repository gate is 85% total (`--cov-fail-under=85`). The README practice is every module at 90% or more. For this feature: at least 90% on each new or changed module, total coverage not below 95.19%, and the new module itself above 95%.
- Security: bandit `-ll` must stay clean, pip-audit must stay clean apart from the listed advisories, and the strict CSP stays unchanged. No secrets may be printed, the repository is public, only sample data is used, and security is never weakened (BRIEF).
- Live actions that need a separate go: deploying to Luxor, any paid Gemini or Cognee call, and bootstrapping a new protected run.

### 1.3 Repository invariants that bind this feature

- **Two encryption layers.** Both hops use TLS 1.3 with pinned per-role leaves. On top of that, orders and receipts travel in an AES-256-GCM sealed envelope with per-seller directional keys. The broker holds no application keys (`market/peers.py:363-368`, `market/wire.py`).
- **Exact Agent Cards.** A card is accepted only if it equals the card rebuilt for the same seller, broker port and epoch (`market/peers.py:175-193`). The directory serves a card only while it still equals the copy that was published (`market/peers.py:467-476`, `:478-487`).
- **Fail-closed memory.** The Cognee recall must return the whole rule history (brief plus v1..vN), or the decision is refused (`market/buyer.py:311-360`, `market/memory.py:1130-1213`).
- **Deterministic decisions.** No LLM output selects a seller, a price or a cap. Gemini answers only multiple-choice slots (`market/intent.py:82-159`). Budgets and seller exclusions are parsed deterministically (`market/intent.py:245-330`).
- **Same-origin page.** No `innerHTML` and no `localStorage`. The CSP allows `img-src 'self' data:` (`market/web.py:71-80`), and static files are served only from `STATIC_ALLOWLIST` (`market/web.py:63-69`, `:540-547`).

## 2. First audit

### 2.1 Core logic and data: the closest template is the contract-review product

`market/contract_review.py` added a second product with these parts:

- a seller table (`CONTRACT_SELLERS`) and the companies;
- a deterministic deliverable that the buyer re-runs to verify the receipt (`market/peers.py:313-317`, `:780`);
- its own Cognee datasets, readiness keys and correction (F2).

Groceries fit the same pattern only partly. Five things differ in kind:

1. **The price is a basket, not a tier.** In `Tier` (`market/buyer.py:20-34`) every tier has one fixed `credits: int`. The seller declines when `order["credits"] != tier.credits` (`market/peers.py:302-310`). A grocery price is the sum over the items the store has in stock, plus a delivery fee that depends on distance.
2. **Prices vary within a run.** Week 1 Harvest is $52 for the 7 items, and week 2 Harvest is $50 for the same 7 items (BRIEF line 22 and line 24). So prices change per week, not only per run. A single price list per run cannot replay the brief exactly.
3. **Agent Cards are frozen for the life of a seller process.** The card is built once in `create_seller_app` (`market/peers.py:211`). The broker re-fetches it live on every `/directory` call and drops any card that differs from the published copy (`market/peers.py:467-476`). The only way to publish a new card is a new process: a new proof and a new epoch (`market/peers.py:215-216`, `:445-460`). **Consequence:** weekly prices must either all be on the static card (a multi-week flyer) or come from a new quote message. They cannot be re-published in place.
4. **The unit is USD, not credits.** "Credits" are integers from 1 to 99 throughout the code:
   - wire, order and receipt (`market/wire.py:515-516`, `:596-597`);
   - card tiers (`market/peers.py:189`);
   - `validate_budget` (`market/buyer.py:767`);
   - `MIN_BUDGET, MAX_BUDGET = 1, 99` (`market/chat_session.py:48`);
   - the note grammar `within N credits` (`market/chat_session.py:366`);
   - the budget parser unit `credits|cr` (`market/intent.py:245`, `:264`);
   - correction suffixes, cap 1..99 and cap ≤ brief cap (`market/buyer.py:271-286`);
   - voice: `say_number` 0..99, `say_credits`, `VOICE_CAP_CREDITS = 10` (`market/voice.py:38`, `:63-73`);
   - the page's `credits()` formatter (`market/static/app.js:193`, `:221-223`, `:315`, `:332`).
5. **The ranking order is different.** Today's score is style 40 + budget 40 + price max(0, 20 − 2·Δ) (`market/buyer.py:443`, `:657`), with the winner chosen by minimum credits (`market/buyer.py:495`, `:697`). The brief instead orders by **rules first (budget, organic) → items supplied → delivered total**. Week 2 needs the list match to break a tie: Harvest 7/8 at $55 against Greenleaf 8/8 at $55.

Data today:

- `data/offers.txt` holds M1 and P1, and `data/brief.txt` holds B1 (5 credits).
- `data/contracts.txt` holds C1, C2, W1 and B2 (6 credits).
- `data/build_decision.txt` holds the checkpoint.

No grocery data exists yet.

### 2.2 Interfaces

**Closed product lists.** Each of these must be extended. None of them is driven by data.

| Where | What is closed |
|---|---|
| `market/chat_session.py:45` | `PRODUCTS = ("captions", "contract_review")`, plus `NOTE_HEADS`/`NOTE_SUBJECTS` (`:265-279`) and `CORRECTION_MODES` (`:438-443`) |
| `market/intent.py:68`, `:82-92`, `:150-159` | Product slot choices, the Gemini input prefix ("captions or contract reviews"), and the `not_offered` reply (`:837`): "Harbor can buy workshop captions or a contract review." |
| `market/pins.py:61-64`, `:251-272` | `MODE_KEYS` and `describe_pins` wording per product |
| `market/web.py:1122` | `handle_feedback` modes; "caption rule"/"contract rule" wording (`:318`, `:901`) |
| `market/__main__.py:71` | `feedback` mode choices `speakers, basic, full, scan` |
| `market/memory.py:1241` | Rule reasons accept only `("F1", "F2")`. **An F3 reason, meaning the user's own words, would be dropped.** |
| `market/memory.py:1518` | `rule_state(product)` covers captions and contract only. `pins_truth` (`market/buyer.py:1543`) loops over the same two |
| `market/buyer.py:763-764` | `_product_of` returns `"captions"` for any kind that is not contract. **A grocery match list would be ranked as captions.** |
| `market/wire.py:475-477` | `_KIND_MODES`, `_ORDER_PAYLOAD`, `_RECEIPT_PAYLOAD` per kind. `credits` is mandatory on every order and receipt (`:508-516`, `:570-597`) |
| `market/peers.py:658` | `discover` sorts rows by `row["credits"]`. A row without credits raises `KeyError` |

**Other interface gaps.**

- **Chat state.** `FilterState` keys are exactly `{product, style, depth, cap, exclude, lasting}` (`market/chat_session.py:153-234`). It has no item list and no produce-line slot, so "Same list, plus avocados" has nowhere to live.
- **Seller names.** `SELLER_NAMES` takes the first word of the company (`market/chat_session.py:49`), which gives Corner, Greenleaf, Harvest and Valley. `_NAME_RE`/`_EXCLUDE_RE` (`market/intent.py:313-330`) would then match ordinary words: "the corner store", "harvest season", "no valley". This needs tests (see consequence C7).
- **Voice.** `TIER_SPOKEN` is keyed by caption and contract modes (`market/voice.py:45-51`). `Binding.prompt` speaks credits (`:185-191`). `VoiceLedger` keeps one integer per conversation in credits (`:236-275`). A $55 grocery total compared with the 10-credit cap is a unit error (see invariant I8).
- **Page.**
  - A company shows a single **letter initial** (`market/static/app.js:254-256`, colors at `market/static/style.css:151-152`). This is the "plain letters" the user asked to replace with store logos.
  - The search placeholders and memory labels name only captions and contracts (`market/static/index.html:102`, `:119`, `:207-208`).
  - `tierRow` prints "Style 40 · Within budget 40 · Price 20" (`market/static/app.js:233`).
  - Orders show cues or a review only (`market/static/app.js:386-470`).
- **Static files.** `STATIC_ALLOWLIST` (`market/web.py:63-69`) lists exactly 5 paths, and `handle_static` serves only those (`:540-547`). New SVG files need entries. The CSP already allows `img-src 'self'`.

### 2.3 Runtime

- `SELLER_OFFSETS` follows registry order (`market/peers.py:62`). Grocery sellers appended after `willow` get offsets +6..+9 (9449..9452 on base 9443), and the caption and contract ports stay where they are.
- `TLS_LEAF_ROLES = ("broker", *VALID_SELLERS)`, and `run_tls_roles` requires the manifest roles to equal it exactly (`market/wire.py:824-836`). **Every existing run must be re-initialised** (`init`). This happened before when contracts were added.
- The buyer worker runs the allowlisted ops `ping, ask, buy, search, purchase, feedback, ask_build, shutdown, session_read, session_write, note_rate, note_permanent, pins_truth` (`market/peers.py:1043-1053`). Groceries can reuse `search`, `purchase`, `feedback`, `note_permanent` and `pins_truth` with a `product` field, so no new mutating op is needed.
- Sellers run in their own processes and share only the run directory. Any per-run catalog seed must therefore be a file that the seller, broker and buyer all read.

### 2.4 Quality and operations

- The tests that assume today's seller set:
  - `tests/test_contract_market.py:64-65` asserts `set(SELLER_REGISTRY) - {mint, pine, oak} == CONTRACT_IDS`. It **will fail** when grocery sellers are added, and must be updated rather than deleted.
  - `tests/test_web.py:445-449` sizes its port block from `TLS_LEAF_ROLES`, so it adapts by itself.
  - `tests/test_errors.py` requires every raised error code to be mapped in `_ERROR_STATUS_MAP` (`market/buyer.py:929-1023`).
- Deploy tooling:
  - `bootstrap-run` loads contracts only when `data/contracts.txt` ships (`deploy/luxor_deploy.sh:253-255`).
  - `run-state` reports `corrected` from F1/F2 only (`deploy/luxor_remote.sh:112-135`).
  - `switch-run` refuses a protected run with `corrected=1` (`deploy/luxor_deploy.sh:267-269`). **Second-degree consequence:** a protected run that already holds an organic rule (F3) would pass as uncorrected and open on week 2 behaviour. F3 must be added to that check.
- The README "Verified Test" section records pass counts and latencies, so it needs an update after implementation.

### 2.5 Performance and latency baseline (measured or recorded)

| Path | Baseline | Source |
|---|---|---|
| Encrypted order, fresh / reused connection | 5.626 ms / 0.844 ms | README |
| Cognee CHUNKS recall (scoped) | 53.71 ms | README |
| Pins read / POST pins | 0.037 ms median / 0.3 ms | README |
| Session recall | 1.5 ms | README |
| First chat message / refinement | 4.7 s / 0.4 s (Gemini cold 630.8 ms) | README |
| Make permanent (improve) / Unpin | 32.8 s / 6.0 s | README |
| Directory payload, 5 cards | 4,331 bytes against the 16 KiB bound (`market/wire.py:32`, `market/peers.py:88-100`) | Measured today |
| Offline suite | 20.23 s | Measured today |

What this means for groceries: discovery fetches every card live on each search (`market/peers.py:470-472`), Cognee recall is about 54 ms, and ranking is pure in-memory work in microseconds. Ranking and pricing will not be the bottleneck. The decision path is dominated by Cognee recall and Gemini, which this feature does not change.

The 100x target applies to the new code:

- **Pricing.** Precompute each store's weekly price table once, when the card is built, so a basket costs O(items) dictionary lookups.
- **No extra round trip.** Search uses no quote messages, because prices travel on the card that discovery already fetches.
- **State reads.** Reading the week and the last list should cost no more than a pins read.

Existing paths must not regress.

### 2.6 Implicit invariants (proven or refuted)

| # | Invariant | Verdict and argument |
|---|---|---|
| I1 | Offer ids are unique across sellers | **Holds today.** Enumerating the registry gives {M1, P2, P1, O1, C1, C2, W1} (`market/buyer.py:39-72`). New grocery ids must not reuse a prefix. Proposed: G1..G5. A property test should assert `len(VALID_OFFER_IDS) == total tiers` |
| I2 | Existing seller ports do not move | **Holds** while new sellers are appended. Offsets come from `enumerate(SELLER_REGISTRY)` (`market/peers.py:62`) and dict order is insertion order. A test should pin the first five offsets |
| I3 | A seller can change its prices while running | **Refuted.** Counterexample: change the card after publication and `/directory` drops the seller (`market/peers.py:472-474`), while `/agents/{sid}/card` returns 502 (`:485-486`). Weekly prices must be on the static card or travel in messages |
| I4 | Rule caps never exceed the brief cap | **Holds.** Every writer goes through `_correction_suffix` (`market/buyer.py:271-286`) or `_validate_rule_history` (`:311-360`), both of which enforce cap ≤ brief cap. With a $60 brief, every grocery rule cap is in 1..60, inside the existing 1..99 integer range. So **whole-dollar grocery caps reuse the rule machinery unchanged** |
| I5 | The product is derived correctly from the matches | **Refuted for a third kind.** `_product_of` maps any kind other than contract to captions (`market/buyer.py:763-764`) |
| I6 | The user's words are kept for every taught rule | **Refuted for F3.** `_read_reasons` drops any link whose rule is not F1 or F2 (`market/memory.py:1241`) |
| I7 | A pins file holds at most one rule pin per product | **Holds.** The check is `sum(rule pins) ≤ len(PRODUCTS)` (`market/pins.py:418`), and it scales when PRODUCTS grows to 3 |
| I8 | Voice spending stays under the voice cap in one unit | **Refuted if units are mixed.** The ledger stores plain integers per conversation (`market/voice.py:236-275`). Charging $55 against a 10-credit cap would always refuse, and charging cents would be meaningless. Units must be kept apart |
| I9 | Wire bodies and the directory stay within 16 KiB | **Holds today** at 4,331 bytes. With 4 grocery cards, each carrying a compact flyer (≤ 12 items × ≤ 2 lines × ≤ 4 weeks × ≤ 6 bytes per price ≈ 576 bytes plus about 1 KiB of base card), the total stays under about 11 KiB. A test should assert the bound at the schema maximum, not only for the demo |
| I10 | A seeded catalog is identical in every process | **Holds only if** the generator avoids `hash()`, which is randomized per process by PYTHONHASHSEED. Build it on `hashlib.sha256` over `(seed, week, seller, line, item)` |
| I11 | Money is exact | Holds if all grocery amounts are integer cents, checked with `_is_strict_int` (`market/wire.py`). Floats must never be used |
| I12 | Exactly one winner per decision | **Holds for the proposed order.** The key `(not eligible, −items supplied, delivered cents, seller_id, offer_id)` is a total order because `offer_id` is unique (I1), so `min` is unique |
| I13 | The demo replays exactly | **Holds only on a fresh run:** demo seed, week 1, no F3 version. A run that already has a delivered grocery order, or an F3 version, refutes it. This mirrors the protected-run check (`deploy/luxor_deploy.sh:267-269`) |

### 2.7 First- and second-degree consequences

**First degree** (the files that change):

- `market/buyer.py`: registry, kind dispatch, grocery ranking path, `_product_of`.
- A new `market/groceries.py`: stores, items, seeded flyer, basket pricing, the deterministic list and line parser.
- `market/wire.py`: grocery order and receipt payload in cents.
- `market/peers.py`: grocery card params and the seller pricing check.
- `market/memory.py`: grocery datasets, readiness keys, F3, reasons allowlist, `rule_state`.
- `market/chat_session.py`, `market/intent.py`, `market/pins.py`: the third product, item list and line slots.
- `market/voice.py`: spoken dollars and a separate USD voice cap.
- `market/web.py`: allowlist entries for the logos, feedback modes, wording.
- The page: `index.html`, `app.js`, `style.css`.
- The four new `market/static/logos/*.svg` files.
- `data/groceries.txt`.
- `market/__main__.py`: `load-groceries`, `init --grocery-seed`.
- The tests.

**Second degree:**

- **C1.** Every run must be re-initialised (I2, `run_tls_roles`). The Luxor demo run must be bootstrapped again as a new run, and that is a separate go.
- **C2.** The Luxor tooling (`bootstrap-run`, `run-state`, `switch-run`) must learn about `load-groceries` and F3, or a protected run could pass while it holds a correction (§2.4).
- **C3.** `tests/test_contract_market.py:64-65` breaks as written.
- **C4.** `discover` sorts by `credits` (`market/peers.py:658`). Grocery rows need a sort key that does not depend on credits.
- **C5.** The Gemini prompt prefix and product choices change (`market/intent.py:150-159`), so the live intent check on Luxor needs a grocery chat step. That check is `deploy/luxor_verify_app.py`, with steps `chat:MESSAGE[:EXPECT]`.
- **C6.** Search for "captions" must not return grocery sellers, and the reverse. `_matches_query` matches on terms (`market/buyer.py:741-757`), so grocery tags must not reuse caption or contract terms.
- **C7.** Seller-name regexes built from the new names can collide with ordinary words (§2.2). This needs negative tests: "the corner store", "harvest season".
- **C8.** Page code assumes credits in `tierRow`, `showProduct`, `RULE_LABELS` and `restart`. Grocery offers need their own views, or credits wording would show on USD prices.
- **C9.** README pass counts and latency figures need updating.

### 2.8 Decision points (recommended defaults; each one changes behaviour)

| # | Question | Recommended default and why |
|---|---|---|
| D1 | How do prices vary per week inside a run? | Each store's Agent Card carries a **4-week flyer** (price in cents, or `null` when out of stock), generated from the run seed. The current week is 1 + the number of grocery orders the buyer has received. This is the only static-card design that replays Harvest $52 → $50 (I3) |
| D2 | What unit does money use? | Item prices, delivery fees and totals are **integer cents** on the card and the wire. Budgets and rule caps are **whole dollars from 1 to 99** (I4), which reuses validation, notes, F-versions and pins. A cap of $60 compares against `total_cents ≤ 6000` |
| D3 | What does "under $60" mean for groceries? | It means at most $60.00. A spending limit is inclusive, and every demo total is a whole dollar. The credits rule ("under 5" means 4) stays as it is for credits |
| D4 | Where does the seed come from? | `init` writes a random seed into `<run>/grocery_market.json`. `init --grocery-seed demo` replays the brief. A Luxor demo bootstrap passes `demo` (deployment is a separate go) |
| D5 | Can voice buy groceries? | Yes, through the same challenge and confirm flow, speaking whole dollars and cents. Grocery spend has its **own USD voice cap of $60 per conversation** (the weekly budget), kept apart from the 10-credit cap (I8). The alternative is chat-only grocery purchase, which needs less code |
| D6 | What does "Same list" refer to? | The items of the last delivered grocery order (buyer-owned run state). Without one, it is the usual list stored in the grocery brief in Cognee: the brief's 7 items |
| D7 | How are logos shown? | Four original static SVGs under `market/static/logos/`, shown in place of the letter initial on offer cards, in the Agent Card panel and on receipts. Existing sellers keep their initials. No A2A `iconUrl`, because it would be a new URL to validate across origins. A test allowlists SVG elements and attributes (no script, no event handlers, no external references) |

Next step: v1 plan (`grocery_agents_<ts>_v1.md`).
