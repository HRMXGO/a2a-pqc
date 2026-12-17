# Score of Antigravity's v2 plan (round 0)

- Scorer: Claude planner (Claude Opus 5.5, xhigh), per `~/.claude/skills/feature-implementation/references/orca-dual-agent.md` §2
- Written: 2026-12-16 12:57:43 PST (timezone: America/Los_Angeles)
- Subject: `plans/grocery/antigravity/grocery_agents_20261216_120823_v2.md` (490 lines, written 12:17 PST)
- Checked against: worktree `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`, branch
  `cd/grocery-agents`, base `6195cca`. `origin/main` is `51af558`, which changes only `plans/future/`, so the
  code is the same.
- Claude's own v2 existed before this file was opened: `plans/grocery/claude/grocery_agents_20261216_124853_v2.md`.
- Exposure: an earlier Claude session's search showed single lines of Antigravity's audit (45, 53, 186, 201) and
  v1 (17, 100, 107, 276, 333); nothing else under `plans/grocery/antigravity/` was read before Claude's v2 existed.

## Score

**7.75/10**

## Method

The score starts at 10.00. Each defect is subtracted once, at the fixed weight of its class, with its evidence. The
result is not rounded, raised or lowered.

| Class | Weight | Meaning |
|---|---|---|
| Critical | 0.40 | Weakens the security posture without the user's go (skill: "goes to the user as a question first") |
| Major | 0.25 | Wrong money, a guard that fails open, a relaxed security check reported as no change, or a latency regression the skill forbids |
| Moderate | 0.15 | A contradiction or an unspecified field that breaks the plan as written |
| Minor | 0.10 | A spec line that fails as written but has an obvious fix, or an implicit invariant of touched code left unsettled |
| Trivial | 0.05 | A wrong name, an ambiguity, or a small missing detail |

Every `path:line` below was read at the base commit. Python behaviour was run with the repository's interpreter
(`/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python`, Python 3.14.3).

## Deductions

| # | Class | Weight | Defect | Evidence |
|---|---|---|---|---|
| 1 | Critical | 0.40 | **Voice purchase of groceries with a new $60 USD voice cap, decided without the user.** The plan adds `VOICE_CAP_USD = 60` in `voice_spend.json` and voice confirmations such as "buy Corner Fresh, conventional groceries, forty five dollars", and says "Open decisions: None". The brief allows teaching "by chat or voice"; it says nothing about buying groceries by voice. Voice can spend at most 10 credits per conversation today. A second spending unit and a $60 cap widen what voice can spend, which is a question for the user first | Plan lines 79, 285-287, 475. `market/voice.py:236-237` (the ledger holds "Credits spent by voice"). BRIEF "Teach organic" bullet |
| 2 | Major | 0.25 | **The broker's exact-card check is relaxed for grocery cards, and §6 says "No security weakening anywhere".** Grocery cards are compared with `_card_identity`, which leaves out `catalog` and `stock_week`. The client then rebuilds the card from the card's own catalog, so no one checks the advertised prices against the run's seeded catalog. Today every live card must equal the card the seller published (`registered[sid]`) | Plan lines 178-181, 356. `market/peers.py:472-474` (`card == registered[sid]`), `:452-459` (publication sets `registered[sid]`), `:174-192` (`_card_params` exact equality) |
| 3 | Major | 0.25 | **A tap purchase can charge a total the user was never shown.** `purchase` re-discovers and prices at the current week. If another tab's purchase advanced `grocery_state.json` after this tab's search, the order is built and accepted at week N+1, because the seller's `stock_week` check compares against the same new week. The voice path has `Binding`; the tap path carries no shown total or week | Plan lines 165, 198-199, 479 ("`purchase()` re-discovers live prices"). `market/buyer.py:1362-1380` (purchase re-ranks before `execute_order`). `market/web.py:570-579` (`/api/buy` sends only query, offer and narrowing) |
| 4 | Major | 0.25 | **The deploy verifier's "read-only" `purchase:` step would advance the protected demo run's week.** In this design a grocery purchase writes `week + 1`. The verifier lists `purchase:QUERY[:SELLER]` as safe on the demo run and refuses only `feedback`, `cut` and `restore` there. The plan changes the verifier only for `feedback:organic\|any:CAP`, and `run-state`/`switch-run` do not track the grocery week, so a protected run can open on week 2 | Plan lines 165, 349. `deploy/luxor_verify_app.py:6-7`, `:30`, `:57` (`WRITE_STEPS`), `:168-174` |
| 5 | Major | 0.25 | **A planned latency regression on every caption and contract search, labelled "0 regression".** Discovery stays unscoped, so every search fetches and checks 9 cards, 4 of them larger (catalogs) and each served after a `stat()`. The plan's own estimate (0.8-1.2 ms, target < 1.5 ms p95) is above its 0.765 ms baseline. Measured on this worktree: discovery costs about 0.089 ms per card (2 cards 0.434 ms, 3 cards 0.520 ms, 5 cards 0.702 ms p50), so 9 cards is about 1.06 ms, +51%. The skill says never ship a regression | Plan line 376. `market/peers.py:467-476` (every routed seller fetched per call). Measurements in `plans/grocery/claude/grocery_agents_handoff_20261216_124458.md` |
| 6 | Moderate | 0.15 | **The `credits` value of a grocery card tier and discovery row is never specified, and today's code reads it on every search.** `discover` sorts all rows by `row["credits"]` and `_rank_matches` computes `lowest` from `tier["credits"]` before any product branch. With unscoped discovery every search mixes 9 sellers' rows, so the natural choice, `None`, makes every search (captions included) raise `TypeError` | Plan lines 136-139, 170-178 (no `credits` for grocery tiers); line 248 sets `credits` only after evaluation. `market/peers.py:149`, `:654`, `:660`; `market/buyer.py:833-836` |
| 7 | Moderate | 0.15 | **Acceptance criterion 6 contradicts the wire and ranking contracts.** §2 says "No grocery API payload … contains `credit`/`credits`", and F7 adds a regression test banning it. But the grocery order body requires a `credits` key, each evaluated tier gains `"credits": total_usd` (returned by `/api/ask`), and the returned order carries `credits=total_usd`. The test cannot pass as specified | Plan lines 29, 99, 190, 196, 206, 248, 465 |
| 8 | Minor | 0.10 | **`random.Random(sha256(...))` raises `TypeError`.** Python 3.11+ accepts only None, int, float, str, bytes or bytearray as a seed. Run with the repo's Python 3.14.3: `TypeError: The only supported seed types are: None, int, float, str, bytes, and bytearray.` The fix (`.digest()`) is obvious, but the line fails as written | Plan line 158 |
| 9 | Minor | 0.10 | **Concurrent Cognee graph recalls leave an invariant unsettled.** `_recall_graph_evidence` calls the SDK one dataset at a time inside the adapter's lock. The plan switches to `asyncio.gather` with no argument or test that the Cognee SDK tolerates concurrent `recall` calls. `FakeCogneeSDK` cannot show it | Plan lines 232, 375. `market/memory.py:787-819`; adapter lock `market/memory.py:906`, `:1107`, `:1157` |
| 10 | Trivial | 0.05 | `SellerSpec` (`market/buyer.py:21-35`) does not exist. The dataclass is `Seller` (`market/buyer.py:29-30`), next to `Tier` | Plan line 136 |
| 11 | Trivial | 0.05 | Week 2's applied budget is written "`$59`/`$60`". The parser makes "under $60" mean $59, and the greeting and B3 say $60, so the plan does not settle which cap the A7 step applies | Plan lines 88, 262 |
| 12 | Trivial | 0.05 | A missing `grocery_state.json` silently defaults to `("demo", 1, ())` in product code "for unit tests that skip `init`", so a damaged run prices the demo catalog at week 1 rather than failing closed, unlike `run_tls_roles` and the readiness checks | Plan line 162 |
| 13 | Trivial | 0.05 | "Valley Organics cheaper … on average" is not an invariant, and the I-table neither states nor tests the brief's "cheapest groceries" for random seeds | Plan lines 158, 395-411 |
| 14 | Trivial | 0.05 | The directory size bound (`MAX_WIRE_BYTES`) with 9 cards, 4 of them carrying catalogs, is neither computed nor tested | Plan §4.3, §9 |
| 15 | Trivial | 0.05 | `FilterState.from_context` raises its bound from 400 to 600 characters without a measurement. With 12 items and 9 exclusions the context measures 368 characters (Claude's measurement), so the wider bound is not needed | Plan line 275. `market/chat_session.py:217` |
| 16 | Trivial | 0.05 | The demo catalog is defined for weeks 1 and 2 only, except Harvest's "Week 2+". A third demo purchase reaches week 3, which has no catalog for Corner, Greenleaf or Valley | Plan lines 147-156, 165 |

**Total deducted: 2.25. Score: 10.00 − 2.25 = 7.75/10.**

## Checked with no deduction

- Port offsets +6..+9 and `DEFAULT_BASE_PORT = 9443` (`market/peers.py:61-62`); the diagram's ports are right.
- `MAX_CORRECTION_VERSIONS = 20` (`market/buyer.py:99`), `_ERROR_STATUS_MAP` (`:929`), `INTENDED_STATUS` and the
  AST test (`tests/test_errors.py:30`, `:146-163`), `Binding` (`market/voice.py:170`), `minimal_peer_env`
  (`market/peers.py:904-916`), serial `_wait_healthy` and `stop` (`:1007-1008`, `:1029-1040`),
  `_apply_security_headers` (`market/web.py:1249-1256`), `handle_chat_resume` (`:755-770`).
- Coupled tests it names exist as cited and would break: `tests/test_t5_fixes.py:47`, `:132-137`;
  `tests/test_web.py:123`, `:180`; `tests/test_intent.py:75`; `tests/test_pins_web.py:59-62`;
  `tests/test_chat_worker_ops.py:80-81`; `tests/test_luxor_deploy_guards.py:311`, `:392-394`, `:404`;
  `deploy/luxor_deploy.sh:268`.
- Its counterexamples are real: `PinStore.read` counts rule pins in total, not per product
  (`market/pins.py:418`), and `say_number` fails outside 0..99 (`market/voice.py:63-69`). The build dataset's
  isolation check omits contract ids (`market/memory.py:1740-1746`).
- Demo sums: Corner 38, Greenleaf conventional 46, Greenleaf organic 47 (52 with avocados), Harvest 52 (week 1) and
  50 (week 2, 7/8), Valley 44 (49 with avocados). Every brief outcome follows from its sort key.
- The voice ledger accepts any string key (`market/voice.py:253-256`), so `"<session>:usd"` keys are valid.
- `git archive` ships `market/static/logos/` with no script change (`deploy/luxor_deploy.sh:158-170`).

## What would lift it to 9.00 or higher

Deductions 1-7 carry 1.70 of the 2.25:

1. Ask the user about voice purchases of groceries, or make groceries tap-only.
2. Keep the exact-card check, for example with a static multi-week flyer on the card, or verify the catalog
   against the run seed on the client.
3. Bind the tap purchase to the shown week and total.
4. Treat a grocery `purchase:` as a write in the verifier.
5. Scope discovery so caption and contract searches do not pay for grocery cards.
6. Specify grocery `credits` handling in `discover` and `_rank_matches`.
7. Remove or narrow the "no credits" acceptance criterion.
