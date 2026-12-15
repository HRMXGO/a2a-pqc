# Score: Antigravity v2.1 plan, round 2 (scored by claude)

- **Plan scored:** `plans/antigravity/a2a_pqc_20261215_120126_v2.1.md` (328 lines, revision v2.1)
- **Scorer:** claude planner (Claude Opus 5.5)
- **Time:** 2026-12-15 12:10 PST (America/Los_Angeles)
- **Method:** the same as round 1 (`plans/SCORING.md`; `orca-dual-agent.md` §2). Start at 10.00, subtract every
  deduction with its weight and evidence, report two decimals, never round, never steer.
- **Weight scale (unchanged from round 1):**
  - 1.50 critical: breaks a Mandatory Requirement, or cannot be built as written;
  - 0.50 major: a fact error that costs more than 10 min or breaks the demo, an unsound security invariant, a missing
    required element, or a schedule that does not fit;
  - 0.25 moderate;
  - 0.10 minor.
- **Binding inputs for round 2:**
  - the five Mandatory Requirements;
  - problem statement line 296: "Source code: A public GitHub repo mirrored on Entire OR a native Entire repo with
    checkpoints pushed";
  - the coordinator update: hard finish 16:10 PST (demo 16:30), build window about 12:40–15:30, UI = our own small web
    page served by the app, deployment target = a Luxor cloud sandbox set up by LUXTR (plans state what the deploy
    needs and do not write to `deploy/` or `plans/deploy/`).
- **Fact checks run this round,** against the installed cognee 1.6.13 at
  `/private/tmp/claude-501/s/660457506875/scratchpad/venv314`:
  - `create_user(email, password, ...)` exists (`modules/users/methods/create_user.py:14-22`);
  - `give_permission_on_dataset(principal, dataset_id, permission_name)` exists
    (`modules/users/permissions/methods/give_permission_on_dataset.py:23`).

  The plan's citations of both are accurate.

## Status of the round-1 deductions (`score_antigravity_v2_0_20261215_115547.md`)
| R1 # | Round-1 deduction (weight) | Status | v2.1 evidence |
|---|---|---|---|
| 1 | `session_id` writes misused for durable learning (0.50) | **Fixed** | L21, L171, L174: `session_id=None` on durable writes, explicit `improve`; M-1 at L270 |
| 2 | Scope does not fit the time box (0.50) | **Partly fixed** | L23, L235: Tier 0 cut to about 835 src + 65 data + 80 README + 370 test lines in 100 min. Tier 0 still carries per-user Cognee users and ACL grants, three LLM-heavy `improve(build_global_context_index=True, review_conflicts=True)` calls (L176), Hypothesis property tests, order-terms binding, the fastembed warm-up and a live 2-PID test (L307–L310). See D9 |
| 3 | A2A 0.3 names labelled 1.0 (0.25) | **Fixed** | L24, L111, L127, L157–L158: `SendMessage`, `capabilities.extensions[]`, `A2A-Extensions`, parts without `kind` |
| 4 | Tenant isolation without per-tenant users (0.25) | **Fixed** in the store | L169–L172, L272: `create_user` plus `give_permission_on_dataset`, verified to exist. A new API-boundary gap is D5 |
| 5 | Replay protection lost on restart (0.25) | **Fixed** | L26, L155, L263: fsync'd `seen/<id>.jsonl` and a post-restart test |
| 6 | `cryptography>=47` floor (0.10) | **Fixed** | L27, L136, L220: `>=48,<51` |
| 7 | Phase 0 gated on the LLM key (0.10) | **Fixed** | L28, L307–L308 |
| 8 | Layer 1 not on the wire (0.10) | **Fixed** | L29, L109, L139: real HTTPS over loopback, two hops |
| 9 | OD-1 asks about a GitHub mirror the statement already settles (0.10) | **Not fixed, worse** | L91 misquotes the statement, and L327 now gates "Submission Ready" on a waiver. See D3 |
| 10 | fastembed first-run download unmentioned (0.10) | **Fixed** | L37, L167 |

Round 1: **8 fixed, 1 partly fixed, 1 not fixed.**

## Round-2 deductions
| # | Weight | Deduction | Evidence |
|---|---|---|---|
| D1 | 0.50 | **The binding deployment target is contradicted.** The plan lists "cloud/Docker deployment" as a non-goal and gives LUXTR no deploy contract for the Luxor sandbox: no state-directory persistence, no public host/port, no secrets, no health endpoint, no runtime requirement such as OpenSSL ≥ 3.5 for the hybrid group, and no entrypoint. The UI and the broker are hard-bound to 127.0.0.1 | L57 (non-goal), L69, L74, L104, L312; coordinator update |
| D2 | 0.25 | **The schedule uses the wrong end time.** The build window is given as "~12:40–16:30 PST (230 min available)" with "~95 min" of buffer, and the DoD says "by 16:30 PST". The binding window ends about 15:30, with a hard finish at 16:10. Tier 0 + Tier 1 (135 min, ending about 14:55) still fits, so this is moderate | L303, L327; coordinator update |
| D3 | 0.25 | **The submission rule is misquoted and made a gate.** L91 quotes the statement as requiring "A public GitHub repo, mirrored on Entire, with checkpoints pushed". The statement's line 296 reads "… OR a native Entire repo with checkpoints pushed". L327 makes "Submission Ready" depend on a waiver the statement does not require. This is round-1 #9, now escalated | L91, L321, L327; problem statement line 296 |
| D4 | 0.10 | **The web page sits below the cut line.** The UI is Tier 1 (P4); the hard cut line ships "100% … via CLI". The coordinator made our own web page the UI, so a slip leaves the demo without it. It is planned inside the window (cumulative 2:00), so this is minor | L311–L312; coordinator update |
| D5 | 0.25 | **The tenant principal comes from an unauthenticated header.** The UI API maps `X-Tenant-Principal` straight to the Cognee user. Any caller can act as either tenant, so the per-user ACL (M-3 "Proven") can be bypassed at the API boundary. This matters once the app is deployed to Luxor | L172, L272, L231 |
| D6 | 0.10 | **The policy depends on graph context holding raw lines.** Its primary path extracts `key=value` lines from `GRAPH_COMPLETION` with `only_context=True`, and graph context need not contain the raw `LISTING …` lines. A CHUNKS fallback exists but is conditional ("if needed") | L175, L196 |
| D7 | 0.10 | **The Layer 1 hybrid group is observed, not enforced.** `probe-tls` only shows `X25519MLKEM768`; nothing refuses a classical client, and the invariant table has a downgrade invariant for Layer 2 only (C-6). Enforcement is cheap here: `OPENSSL_CONF` with `Groups = X25519MLKEM768` was verified on Python 3.14 (`plans/claude/a2a_pqc_marketplace_20261215_120129_v2.1.md` R6) | L138–L141, L255–L277 |
| D8 | 0.10 | **The broker's plaintext check is the outer part shape only.** No envelope-schema validation is stated, and the response path is unchecked, so C-1 "Proven" overstates it | L69, L119–L121, L261 |
| D9 | 0.25 | **The remaining scope risk** (round-1 #2, partly fixed). Tier 0 is about 1,350 lines in 100 min, including the per-user ACL setup, three `improve` passes with global-context indexing and conflict review (each an LLM pass, bounded at 60 s), Hypothesis tests, order-terms binding and a live 2-PID test. It fits only with no slip | L235, L307–L310, L176 |

## Arithmetic
10.00 − 0.50 − 0.25 − 0.25 − 0.10 − 0.25 − 0.10 − 0.10 − 0.10 − 0.25 = **8.10**

Total deductions: 1.90.

## Final score: **8.10/10** (under the 9.00 bar)

## What would lift it to ≥ 9.00
1. **D1:** add a Luxor deploy contract:
   - Python 3.14 with OpenSSL ≥ 3.5;
   - the install and entrypoint;
   - a persistent `.a2a_state/` path set by env;
   - the public UI host/port set by env;
   - secrets from the sandbox;
   - a health route;
   - no writes to `deploy/` or `plans/deploy/`.

   Drop "cloud deployment" from the non-goals.
2. **D2:** re-time to 12:40–15:30 with a 16:10 hard finish.
3. **D3:** quote line 296 correctly, and make organizer confirmation a courtesy check, not a gate.
4. **D5:** authenticate the UI's tenant selection, for example with a token set by env (required when not on
   loopback), or bind the tenant server-side.
5. **D4:** move a minimal page (hire, evidence, rate) above the cut line.
6. **D6–D8:** make CHUNKS the primary evidence path or a mandatory check, enforce the Layer 1 group with
   `OPENSSL_CONF`, and validate the full envelope on both broker paths.
