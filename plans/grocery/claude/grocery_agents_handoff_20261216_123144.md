# Handoff 2: Claude planner, grocery selling agents (after the second compaction, at the v1 step boundary)

- Written: 2026-12-16 12:31 PST (timezone: America/Los_Angeles, PST)
- Reason: the feature-implementation context rule. A session that has been compacted once hands off at the next
  step boundary. The session that took over from handoff 1 (`grocery_agents_handoff_20261216_122500.md`) was
  compacted while writing v1, and v1 is now finished.
- For: a fresh Claude Opus 5.5 session at xhigh effort, in this same worktree.
- Repository: A2A SS Marketplace. Origin is Entire `et/a2a-pqc`; GitHub `HRMXGO/a2a-pqc` is a mirror. Use
  `GH_TOKEN=$(gh auth token --user HRMXGO)` and never ShinobiTx.
- Worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`
- Branch: `cd/grocery-agents`
- Base commit: `6195cca5f1d68abaceb73a3fe7492fffd2165627` (= `origin/main`)
- Python: the worktree has no `.venv`. Use `PY=/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python`
  from the worktree root. Scripts outside the repo need `PYTHONPATH=<worktree>`.

## The user's instructions (verbatim)

To this planner role (handoff 1's session):

> "You are the Claude planner for the grocery selling agents feature, taking over after a context handoff. Read
> plans/grocery/claude/grocery_agents_handoff_20261216_122500.md in full and follow it: it names the skill
> (~/.claude/skills/feature-implementation/SKILL.md and references/orca-dual-agent.md), the brief
> (plans/grocery/BRIEF.md), the finished first audit (plans/grocery/claude/grocery_agents_audit_20261216_120936.md),
> the design direction, and the next steps: v1 plan, one second audit, v2 plan, then cross-score Antigravity's v2
> (plans/grocery/antigravity/grocery_agents_20261216_120823_v2.md, read only after your v2 exists) and notify it.
> Write only in plans/grocery/claude/. Do not implement."

An Orca orchestration message arrived during that session (msg_cebf47db8772, from the coordinator terminal
term_b8fbab0a-a33c-46d6-81d9-e8fb969344e0):

> "Antigravity v2 updated. From the user: antigravity v2 updated (includes store logos):
> plans/grocery/antigravity/grocery_agents_20261216_120823_v2.md. Same path. Still read it only after your own v2
> exists, then score that updated version."

The original user instruction to the planners, the BRIEF decisions in the user's words, and the store-logos
requirement are in handoff 1, sections "The user's instruction" and "The user's decisions". Read handoff 1 for
those, then `plans/grocery/BRIEF.md` itself. Constraints in brief: "Deployment to Luxor is a separate go. Never
print secrets; repo is public; sample data only; never weaken security." Write only in `plans/grocery/claude/`.
Do not implement.

## Independence notice: read this before anything else

At 12:31 PST the previous session ran a repo-wide `grep` meant to exclude `plans/`. In this shell `grep` is a
shell function that prints paths without a leading `./`, so the `grep -v '^./plans/'` filter matched nothing. The
output showed single lines from:

- Antigravity's audit `plans/grocery/antigravity/grocery_agents_audit_20261216_120108.md`, lines 45, 53, 186 and 201;
- Antigravity's v1 `plans/grocery/antigravity/grocery_agents_20261216_120354_v1.md`, lines 17, 100, 107, 276 and 333.

The Claude v1 had already been written before that output. The user was told at once. This handoff copies none of
that content, so you start independent.

- **Do not** open, grep or list anything under `plans/grocery/antigravity/` until your own v2 file exists.
- Exclude that folder explicitly in every search: `grep -rn PATTERN market tests deploy README.md data`, or
  `--exclude-dir=antigravity`. Never search from `.` with a pattern filter alone.
- Mention this exposure in one line in the v2 header and in the scoring file, for transparency.

## State

| Step | Status | File |
|---|---|---|
| Repository Profile and first audit | Done | `plans/grocery/claude/grocery_agents_audit_20261216_120936.md` (I1-I13, C1-C9, D1-D7, all `path:line` citations) |
| v1 plan | **Done** | `plans/grocery/claude/grocery_agents_20261216_122623_v1.md`. It has 15 sections, I1-I22, C1-C13, D1-D9 and phases P1-P6 |
| Second audit (exactly one) | **Next** | `plans/grocery/claude/grocery_agents_second_audit_<YYYYMMDD_HHMMSS>.md` |
| v2 plan (self-contained, with "Changes from v1" mapped to second-audit findings) | Pending | `plans/grocery/claude/grocery_agents_<ts>_v2.md` |
| Cross-score of Antigravity's **updated** v2 | Pending, and only after your v2 exists | `plans/grocery/claude/score_antigravity_v2_0_<ts>.md`. Computed: 10.00 minus each weighted deduction with its evidence, two decimals, never rounded or judged |
| Notify Antigravity | Pending | `/Applications/Orca.app/Contents/Resources/bin/orca terminal list --worktree current --json`, then `… terminal send --terminal <antigravity handle> --text "<step> done: <score> <path>" --enter --json`. `$ORCA_CLI_COMMAND` is not set in this shell. Tell the user the score line too |
| Revise if Antigravity scores the Claude plan under 9.00 | Possible | v2.1, then v2.2 and v2.3 at most; then the disagreement goes to the user |
| Implementation | **Never** | Stop and report the selection: both final scores and paths, as a report |

Baseline suite, measured in session 1 with `$PY -m pytest -q -p no:cacheprovider --cov=market --cov-report=term --cov-fail-under=85`:
656 passed, 1 skipped, 95.19% coverage, 20.23 s.

## What v1 decided where it departs from handoff 1's direction (each change has its reason in v1)

1. **Whole US dollars, not cents** (D2, v1 §10.3). Every brief number is a whole dollar, and `say_number` 0..99
   already covers totals ≤ cap ≤ 99.
2. **The seed lives in `crypto/crypto_manifest.json` key `grocery_seed`**, written by `init_run_crypto`
   (O_EXCL), not in a separate `grocery_market.json` (D4, v1 §10.5). Rotation never rewrites the manifest
   (`tests/test_t5_fixes.py:127-138`).
3. **Voice cannot buy groceries in v1: it is tap-only** (D5, security). There is no USD voice ledger. The
   challenge returns status `tap`, and `purchase(expect=…)` on a grocery offer is `bad_request`. Report D5 to the
   user as the security-relevant open decision.
4. **B3 holds no list.** `USUAL_LIST` is a code constant. "Same list" means the last delivered items from
   `<run>/grocery_orders.json`, else `USUAL_LIST`.
5. **Scoped directory `GET /directory?sellers=a,b`**, with a registry pre-match in `_discover_matches` (D8,
   v1 §5.4). This stops the latency regression from 9 cards, and an unmatched search makes no network call.
6. **`_strict_numbers(params)`** on every card. Python `==` admits `2.0 == 2` and `True == 1`, and
   `strict_loads_json` accepts floats.
7. **The filter-context bound stays at 400.** The schema maximum computes to 374 characters (12 items,
   9 sellers excluded, cap 99, `line`), so v1 does not raise it.
8. Distance is the tie-breaker after the delivered total. Partial baskets stay eligible and rank lower (D9).
9. The grocery memory decision has status `"recalled"`, because memory alone cannot price a basket.

## Leads for the second audit (unverified; check each against the code, refute or confirm)

These are the places where the v1 author was least sure. The audit is still yours: find others.

1. **How seller processes are started**, locally (`market/__main__.py` serve and the cluster) and on Luxor
   (`deploy/`). Does anything enumerate the sellers, or the ports and systemd units? `grep -n willow deploy/*.sh
   deploy/*.py market/*.py` found no seller lists in `deploy/` scripts, but check how `serve`/`run` launches every
   `SELLER_REGISTRY` entry and how ports are assigned, then confirm v1 §5.14 is complete.
2. **The filter context format.** v1 assumes the stored form is `"harbor-chat-filters v1 " + json.dumps(sort_keys,
   compact)`. Verify against `FilterState.to_context` (`market/chat_session.py:152-234`) and recompute the
   374-character maximum with the real format and the real exclude bound.
3. **Discovery telemetry and the scoped directory.** Does `tests/test_directory.py:114-124` (`directory_hits`)
   still hold? Does any other caller of `discover()` (the page's discovery list, `/api/...`, the CLI) need all
   sellers? Find every caller.
4. **`_strict_numbers`.** Do current card params hold any bool or float that would now be refused
   (`market/peers.py:142-193`)?
5. **The owner checks on `grocery_orders.json`.** The worker writes it and the web process reads it. Check how
   the pins and voice files check the owner and mode, and whether web and worker run as the same OS user locally
   and on Luxor.
6. **Note text casing.** The BRIEF says "I noted: groceries must be organic." v1 has `NOTE_HEADS` "Groceries
   must be organic". Check how `spoken_confirmations` and the chat reply render the note content today (case and
   trailing period), and settle the exact text in A4.
7. **Signatures v1 relies on.** Check that each exists with these arguments:
   - `_recall_top_k(offer_count, expected_rule_count)` (`market/memory.py:479-481`);
   - `init_run_crypto(paths)` and the `init --rotate-tls` flag in `market/__main__.py`;
   - `_correction_suffix`;
   - `_validate_rule_history` (does it take a product-specific grammar?);
   - `Board.baselines()`;
   - `describe_pins`;
   - the `_note_patterns` cap regex.
8. **The Gemini Decision 2 contract.** Adding `groceries` to the product criteria changes the prompt. Check
   `tests/test_intent.py` for prompt snapshots or hashes, and the README's recorded live behaviour, for anything
   that a new option would break.
9. **The web body key sets.** Check `/api/buy`, `/api/ask` and `/api/voice/challenge` body validation for where
   `items` and `line` must be admitted, and that the 4 KiB bound holds with 12 items.
10. **Week and `delivered` concurrency.** The web process reads `delivered` for the usual list while the worker
    writes it. Check that the atomic replace is enough. Check that the week the buyer quotes equals the week the
    seller prices, including when a purchase follows a search across a delivery.
11. **The §9 performance claims.** The flyer build cost (240 sha256 per call) and the lru_cache saving were
    estimated, not measured. Measure with a quick prototype in the scratchpad (not the repo), or mark them as
    estimates. Correct the v1 §9 reference to the scratchpad benchmark: the script is reproduced below, so v2
    should cite this handoff or inline the method.
12. **Phase sizing.** Is P4 (chat, intent, pins, voice, web) too large for one phase report? Consider splitting
    it.

## Baseline benchmark (method for v1 §9; re-run it to reproduce)

Measured 2026-12-16 12:20 PST, 5 sellers. Discover p50 0.717 ms, p95 0.811 ms. Directory compact JSON 4,103
bytes. `_card_params` 1.77 µs per card; `_agent_card` 0.79 µs per card. Run it from the worktree with
`PYTHONPATH=$PWD $PY <script> <scratch dir>`:

```python
"""Baseline: live directory discovery and Agent Card checks with today's 5 sellers (read-only)."""
import asyncio, json, socket, statistics, sys, tempfile, time
from aiohttp import web
from market.memory import resolve_run_paths
from market.peers import PUBLISHED_KEY, MarketplaceClient, create_broker_app, create_seller_app, _card_params, _agent_card, SELLER_OFFSETS
from market.wire import init_run_crypto, build_server_ssl_context

def free_block(n):
    for base in range(20000, 60000, 50):
        socks = []
        try:
            for p in range(base, base + n):
                s = socket.socket(); s.bind(("127.0.0.1", p)); socks.append(s)
            return base
        except OSError:
            continue
        finally:
            for s in socks: s.close()

async def main(state):
    paths = resolve_run_paths(run="bench", env={"APP_STATE_DIR": state})
    init_run_crypto(paths)
    base = free_block(len(SELLER_OFFSETS) + 1)
    sellers = {sid: base + off for sid, off in SELLER_OFFSETS.items()}
    apps = {sid: create_seller_app(paths, sid, broker_port=base) for sid in sellers}
    apps["broker"] = create_broker_app(paths, seller_ports=sellers)
    ports = {**sellers, "broker": base}
    runners = {r: web.AppRunner(a, access_log=None) for r, a in apps.items()}
    for r in ("broker", *sellers):
        await runners[r].setup()
        await web.TCPSite(runners[r], "127.0.0.1", ports[r], ssl_context=build_server_ssl_context(paths, r)).start()
    await asyncio.wait_for(asyncio.gather(*(apps[s][PUBLISHED_KEY].wait() for s in sellers)), 10)
    client = MarketplaceClient(paths, broker_port=base)
    rows = await client.discover()
    for _ in range(20): await client.discover()
    t = []
    for _ in range(300):
        t0 = time.perf_counter(); await client.discover(); t.append((time.perf_counter() - t0) * 1000)
    raw = await client._fetch("/directory")
    size = len(json.dumps(raw, separators=(",", ":")))
    cards = raw["cards"]
    n = 2000
    t0 = time.perf_counter()
    for _ in range(n):
        for sid, card in cards.items(): _card_params(card, sid, base)
    per_card_us = (time.perf_counter() - t0) / (n * len(cards)) * 1e6
    t0 = time.perf_counter()
    for _ in range(n):
        for sid, card in cards.items(): _agent_card(sid, base, card["capabilities"]["extensions"][0]["params"]["epoch"])
    build_us = (time.perf_counter() - t0) / (n * len(cards)) * 1e6
    await client.close()
    for r in runners.values(): await r.cleanup()
    t.sort()
    print(json.dumps({"sellers": len(cards), "rows": len(rows), "directory_json_bytes": size,
        "discover_ms_p50": round(statistics.median(t), 3), "discover_ms_p95": round(t[int(len(t)*0.95)], 3),
        "card_check_us_per_card": round(per_card_us, 2), "card_build_us_per_card": round(build_us, 2)}))

with tempfile.TemporaryDirectory(dir=sys.argv[1]) as d:
    asyncio.run(main(d))
```

## Open questions (none blocks; all have defaults in v1 §13)

- D1-D9 are in v1 §13. **D5, buying groceries by voice, is the security-relevant one.** v1's default is tap-only.
  A USD voice cap would widen voice spending, so it needs the user's explicit go. Say so in the final report.
- No question has been put to the user yet.

## Next step

1. Read `~/.claude/skills/feature-implementation/SKILL.md` and `references/orca-dual-agent.md`.
2. Read handoff 1 (the user's decisions), `plans/grocery/BRIEF.md`, the first audit, and the v1 plan in full.
3. Run **exactly one** second audit of v1 against the code. Use the leads above, and add your own. Write
   `grocery_agents_second_audit_<ts>.md`, with findings numbered, evidence as `path:line`, and severity.
4. Write v2: self-contained (not a diff), with a "Changes from v1" section where every change maps to a
   second-audit finding.
5. Only then read Antigravity's updated v2 (`plans/grocery/antigravity/grocery_agents_20261216_120823_v2.md`).
   Score it with the computed method into `score_antigravity_v2_0_<ts>.md`, notify Antigravity through Orca,
   and tell the user the score line.
6. Handle Antigravity's score of the Claude v2 (revise under 9.00, three revisions at most). Report the selection.
   Do not implement.
7. Apply the context rule yourself: at 75% context used or after one compaction, hand off again at the next step
   boundary.
