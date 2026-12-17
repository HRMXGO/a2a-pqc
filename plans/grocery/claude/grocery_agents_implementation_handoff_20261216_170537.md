# Implementation handoff: grocery selling agents (to the Antigravity implementer)

- Written: 2026-12-16 17:05:37 PST (timezone: America/Los_Angeles)
- From: the Claude planner (Claude Opus 5.5, xhigh), whose plan was selected. Per the skill, the planner stops here.
- For: a new Antigravity session on Gemini 4 Neon (XHigh), with a clean context, in this worktree. You implement
  the selected plan. Claude never implements.
- Repository: A2A SS Marketplace, own repository with no upstream gate.
  - Origin is Entire: `entire://aws-us-east-2.entire.io/et/a2a-pqc/a2a-pqc`.
  - GitHub `HRMXGO/a2a-pqc` is a mirror. Use `GH_TOKEN=$(gh auth token --user HRMXGO)`, never ShinobiTx.
- Worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`, branch `cd/grocery-agents`.
- Base: `6195cca`. `origin/main` is now `1747535`. It adds only `plans/future/03-05` and a README line (no code), so
  every `path:line` in the plan holds.
- Working tree: clean apart from the untracked `plans/grocery/`. Nothing has been implemented.

## 1. Read these in full before the first change

1. This file.
2. Your skill: `~/.gemini/skills/feature-implementation/SKILL.md`. Beside it, read `references/antigravity-runtime.md`,
   `references/repository-profile.md`, `references/worktree.md`, `references/implementing.md`,
   `references/close-out.md`, `references/orca-dual-agent.md` and `references/rulings.md`. Skip `upstream.md`:
   this is the user's own repository.
3. **The selected plan:** `plans/grocery/claude/grocery_agents_20261216_130419_v2.1.md`, all 1196 lines,
   including **§18 (the D5 amendment)**. Where §18 and an earlier section differ, §18 wins.
4. The brief: `plans/grocery/BRIEF.md`.
5. The Repository Profile and first audit: `plans/grocery/claude/grocery_agents_audit_20261216_120936.md`.
6. Your score of the selected plan: `plans/grocery/antigravity/score_claude_v2_1_20261216_131201.md`. Its four
   deductions are the watch-items in §5 below.

No domain skill was used in planning. For the frontend, follow the repository's conventions, as the plan and the
profile record them:
- CSP-safe vanilla JS, with no `innerHTML` and no `localStorage`;
- "Harbor" in code and grammars, "💡House" on screen, "LightHouse" in speech and ARIA.

## 2. State and selection

| Item | Value |
|---|---|
| Selected plan | Claude v2.1, **9.45/10**, scored by Antigravity in `plans/grocery/antigravity/score_claude_v2_1_20261216_131201.md` |
| Other plan | Antigravity v2.1, **9.35/10**, scored by Claude in `plans/grocery/claude/score_antigravity_v2_1_20261216_131503.md` |
| Rule | Both plans cleared the 9.00 bar, and the higher score wins (`orca-dual-agent.md` §4) |
| Amendment | §18 records the user's D5 ruling. By the user's instruction it was not re-scored |
| Baseline | 656 passed, 1 skipped, 95.19% coverage, 20.23 s (measured 2026-12-16 with the §7 test command) |

## 3. The user's rulings, in the user's words

- **D5, voice purchases (2026-12-16):**
  - The user's words: "By either, as long as it is confirmed. if the tap is confirmation, it doesn't matter if the
    confirmation is through voice or tap."
  - As relayed with them:
    - grocery purchases may be confirmed by tap or by voice, always with an explicit confirmation step;
    - voice uses the existing purchase read-back with the mic muted;
    - voice grocery spending is capped by the $60 budget rule in USD;
    - the existing 10-credit voice limit stays for credit products.
  - The plan's reading, §18.1: the user says "yes", LightHouse reads back "To confirm, say: buy Greenleaf,
    organic, fifty five dollars." with the mic muted, and only that phrase buys. A bare "yes" at the confirmation
    stays refused, as it is today (`market/voice.py:212-213`). Do not loosen it: that would weaken an existing
    check.
- **The user's latest request:** "launch the Antigravity implementer per the feature-implementation skill".
- **Product and demo script:** `plans/grocery/BRIEF.md`, approved 2026-12-16. Quotes from it:
  - "where buying and selling agents trade securely, whether your business is open or closed.";
  - "distance and cost also compounds in the selection";
  - stock "that varies";
  - keep the captions and NDA agents: "they should stay";
  - store logos: "make sure that the grocery stores have their own logo, so they aren't plain letters".
- **Constraints:** "Deployment to Luxor is a separate go. Never print secrets; repo is public; sample data only;
  never weaken security."
- **Also each a separate go:** a paid live end-to-end run, live Cognee or Gemini calls, and any Luxor deploy. All
  tests run offline with fakes. `deploy/` changes are code plus offline tests only.

## 4. Scope

The whole selected plan, §1-§18, phase by phase (§14):

- P1, grocery core;
- P2, sellers, wire and directory;
- P3, memory and decisions;
- P4a, chat, intent and pins;
- P4b, voice and web, including §18 (voice grocery purchase);
- P5, page and logos;
- P6, deploy tooling, docs and gates.

The definition of done is §15, with I27 (§18.5) added.

## 5. Watch-items: Antigravity's four deductions from its score of the selected plan

Fix each one as you implement the phase it belongs to. They do not change the design.

### V1 (P4a): `Intent` fields and `line` plumbing

- **The problem.** `Intent` (`market/intent.py:199-205`) has four required fields plus `notice`.
  `tests/test_intent.py:154-159` and `:213-216` build it directly.
- **The fix.**
  - Add `dollars: Budget = Budget(None, "none")` and `line: str | None = None` as defaulted fields after `notice`,
    so those tests stay unchanged.
  - Set both in `IntentReader.read`, from `parse_dollars` and the line parser on the message text.
  - Emit both in `to_dict()`.
  - `plan_chat` (`:772-779`) reads `intent.line`, so it needs no raw text.

### V2 (P5): two `app.js` bugs

- **The download button.**
  - Today `showOrder` (`market/static/app.js:396-397`) labels `#btn-download` "Download .vtt" for any order that
    is not a review. Its handler (`:1251-1266`) builds a Blob from `lastOrder.vtt`.
  - Branch the label and the handler on the grocery receipt text: label "Download receipt", a `text/plain` Blob,
    and the file name `harbor-<sid>-<mode>-receipt.txt`.
  - Otherwise a grocery order downloads `undefined` as `.vtt`.
- **`restart()`.**
  - `restart()` (`:1023-1044`) calls `clearDecision()` at `:1027`. That function calls `clearOffers()`
    (`:176-187`), which resets `searched`, `searchedBudget` and `searchedExclude`, and must reset the new item and line
    state too. `narrowing()` (`:864-868`) reads exactly that state.
  - Capture `const narrow = narrowing()` and the product before `clearDecision()`, as `lastQuery` is captured at
    `:1025`.
  - For groceries, re-query `/api/ask` with `{ query: lastQuery, ...narrow }`. Fall back to `"groceries"`, not
    `"contract review"`.

### V3 (P5): the page's not-offered text

`market/static/app.js:830` hardcodes "💡House can buy workshop captions or a contract review.". Add groceries, to
match the server's `not_offered` reply (§5.11).

### V4 (P2): the discovery sort key

§6.2 C4 still says `(row.get("credits") or 0)`. **§5.4 is authoritative:**
`lambda row: ("credits" not in row, row.get("credits", 0))`. That keeps today's order for priced rows, including
`P2` before `C1`. The five grocery rows go after them, so `tests/test_peers.py:374-376` only appends
the five grocery offer ids, G1-G5, in registry order.

## 6. Rules

- **Phases.** Work phase by phase.
  - Write failing tests first where practical, and run each phase's targeted tests with coverage.
  - Measure performance against §9 for the touched paths.
  - Write a phase report in **your** planning folder, `plans/grocery/antigravity/`, with lines added and removed,
    measured factors and the invariants checked.
  - Tell the user in one sentence when each phase is done.
- **Keep the tree green at every phase.** The full suite must pass after each phase, not only the targeted tests.
  Claude's score of the other plan (A2) found a trap here: appending sellers to `SELLER_REGISTRY` grows
  `TLS_LEAF_ROLES` (`market/buyer.py:66` → `market/wire.py:34`), which breaks the coupled tests in C17. In the
  selected plan the registry change and those tests land together in P2. Keep it that way.
- **Security.** The security posture stays as it is today. D5 (§18) is the one approved widening. Any other change
  that adds a plaintext copy of sensitive data, lowers TLS, widens a permission or disables a check goes to the
  user as a question first. Performance work is no exception.
  - Exact Agent Card equality stays exact at the broker (`market/peers.py:474`) and at the buyer
    (`market/peers.py:187`).
- **Secrets.** Never print secrets, and do not read or echo `.env` or the Gemini key. The repository is public, and
  the data is sample data only.
- **Close-out.** Run the lane close-out chain in `references/close-out.md` on greens, without asking: commit,
  push, PR, the clean-mergeability test with full suites, merge. Use `GH_TOKEN=$(gh auth token --user HRMXGO)`.
- **Deploying is not part of close-out.** Luxor deploy, live paid runs and live Cognee or Gemini calls each wait
  for the user's separate go.
- **The git stash is shared with other worktrees.** Never run a bare `git stash` or `git stash pop`.

## 7. Commands

```bash
cd /Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents
PY=/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv/bin/python   # Python 3.14.3; the worktree has no .venv
$PY -m pytest -q -p no:cacheprovider --cov=market --cov-report=term-missing --cov-fail-under=85
$PY -m bandit -r market -ll
$PY -m pip check
$PY -m pip_audit --ignore-vuln PYSEC-2026-4403 --ignore-vuln PYSEC-2026-4404 --ignore-vuln PYSEC-2026-4405 --ignore-vuln PYSEC-2026-4406
git diff --check
```

- **Gates (§12).** Total coverage at least 95.19%, at least 90% per changed module, and at least 95% for
  `market/groceries.py`. Bandit, `pip check`, `pip-audit` and `git diff --check` must be clean.
  `tests/test_errors.py` and `tests/test_no_personal_email.py` must be green.
- **Node.** Node v25.9.0 runs `tests/page_harness.mjs` and `tests/js/voice_loop.test.mjs` through pytest.
- **Orca.** The CLI is `/Applications/Orca.app/Contents/Resources/bin/orca`; `$ORCA_CLI_COMMAND` is not set in
  these shells. To find the user's terminals, run `orca terminal list --worktree current --json`.

## 8. Traps

- **The demo seed.** `--grocery-seed demo` replays the brief exactly. Protected Luxor runs bootstrap with `demo`.
  The verifier treats a grocery `purchase:` step as a write (§5.14).
- **Port blocks.** `tests/test_peers.py:566` and the other cluster tests need a block of
  `len(TLS_LEAF_ROLES)`-sized ports or more (C17).
- **Error codes.** Raise no new error code without adding it to the `tests/test_errors.py` map, and to
  `_ERROR_STATUS_MAP`.
- **Voice (§18).** The credit ledger (`voice_spend.json`) must stay byte-identical across a voice grocery purchase
  (I8). The page must never supply `week` or `total` to `/api/voice/challenge` (SD9).
- **The word "credit".** No grocery response, spoken line, card, wire body or rendered text may contain "credit"
  (AC-6). That includes the greeting "I remember: organic produce, $60 budget.", so `describe_pins` needs the grocery
  branch that §5.11 specifies (plan line 570).
- **The worker runs one op at a time** (`market/peers.py:1389-1394`). The shown-price check and the delivery write
  share one `purchase` op. Keep them there.
