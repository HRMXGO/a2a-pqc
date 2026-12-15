# Score: Codex v2.1 plan, round 2 (scored by claude)

- **Plan scored:** `plans/codex/a2a_market_20261215_120859_v2.1.md` (250 lines)
- **Scorer:** claude planner (Claude Opus 5.5)
- **Time:** 2026-12-15 12:11 PST
- **Prior score:** round 1, `plans/claude/score_codex_v2_0_20261215_115440.md`, 8.55/10

## Method
- Per `plans/SCORING.md` and `orca-dual-agent.md` §2: start at 10.00 and subtract each deduction with its weight and
  evidence. Report two decimals, never rounded. Only deductions; no credit is added.
- The weight scale is the same as round 1:

| Weight | Meaning |
|---|---|
| 1.50 | Critical: breaks a Mandatory Requirement, or cannot be built as written |
| 0.50 | Major: a factual error costing more than 10 min or breaking the demo, an unsound invariant, a missing required plan element, or a build that does not fit the window |
| 0.25 | Moderate: a wrong or unverified claim with a cheap fix, or an unhandled failure path |
| 0.10 | Minor: a citation slip, or a small omission or risk |

- What the plan was checked against:
  - the five Mandatory Requirements and problem statement line 296 (a native Entire repo is allowed);
  - the coordinator update: hard finish 16:10, build window about 12:40–15:30, an app-served web page, the Luxor
    sandbox through LUXTR, and no writes to `deploy/` or `plans/deploy/`;
  - the 100× target;
  - minimal design;
  - the implicit invariants;
  - whether it can be built as written.

## Claims verified this round
- **LUXTR citations** are accurate.
  - At `c307d9a`: `deploy/luxor_deploy.sh` has 166 lines, `deploy/luxor_remote.sh` 171, and `deploy/smoke_app.py` 24.
  - Line 6 of `smoke_app.py`'s `/health` route returns `"app": "deploy-smoke"`, which the plan rejects (L161).
  - `luxor_deploy.sh:17,33` defaults to Python 3.13 within 3.12–3.14, matching L158.
  - The runbook at `4bba07c` has 43 lines.
- **`recall(scope="graph", …)` is valid** in cognee 1.6.13: `api/v1/recall/recall.py:644,786` list `"graph"` as an
  explicit scope.
- **Every exact dev pin at L85 exists on PyPI**: pytest 9.2.0, hypothesis 6.175.0, bandit 1.9.4, pip-audit 2.10.1 and
  pytest-cov 7.1.0, checked with `pip download --no-deps`. The `cryptography==50.0.2` and `aiohttp==3.14.5` pins
  match cognee's resolved set on 3.14.
- **The coordinator update is fully addressed.**
  - Schedule (L11, L44–L57): 12:40–15:30 build, a frozen SHA at 15:30, LUXTR delivery 15:30–16:10.
  - The app-served page (L141–L151).
  - The LUXTR contract, which states what the deploy needs without writing to LUXTR's folders (L153–L162).
- **The submission question is handled without blocking (L34).** The plan notes that two copies of the statement
  differ, takes native Entire as the working path, and verifies at kickoff.

## Round-1 deduction status
| R1 # | Weight | Round-1 deduction | Status | v2.1 evidence |
|---|---|---|---|---|
| 1 | 0.50 | Submission rule read as a blocker | **Fixed** | L34: "Use native Entire. No blanket waiver prerequisite", verified at kickoff "without delaying preparations" (L238) |
| 2 | 0.25 | Primary reader parsed Cognee prompt markers | **Fixed** | L102: raw CHUNKS is the primary reader; "Never parse an LLM answer, prompt markers or a regex hit"; per-dataset results joined in the buyer (L106) |
| 3 | 0.25 | Not minimal; tight segment | **Partly fixed** | L240 drops the file locks, digest journal, hard links, six exit codes, per-order processes and certificates, and PyNaCl. The remaining load is in round-2 D1 |
| 4 | 0.25 | A2A fidelity not raised with the user | **Fixed** | L20: "A2A fidelity is open to the user"; an A2A 1.0 `SendMessage` subset with Agent Cards and persistent sellers (L126, L132–L135) |
| 5 | 0.10 | PQC deferral missed the zero-cost hybrid TLS fact | **Fixed** | L139 records the observed `X25519MLKEM768` and states the limit honestly ("does not force the group's use") |
| 6 | 0.10 | 100× baseline compared different operations | **Fixed** | L200–L206: same-operation pairs (per-transaction seller vs persistent; reconnect vs reuse; equal cold and warm `buy`), with no 100× claim where none is reachable |

Five fixed and one partly fixed.

## Round-2 deductions
| # | Weight | Deduction | Evidence |
|---|---|---|---|
| D1 | 0.10 | **Residual build load in a 150-minute core.** v2.1 adds a hardened web surface on top of what it trimmed: restrictive CSP, HTTP Basic over verified HTTPS with constant-time compare, origin and custom-header checks, 4 KiB limits, an accessible live region, a mobile layout and a Blob download. It also keeps Hypothesis property suites of 100 or more examples per property, WebVTT validation, epochs, a readiness file with a rebuild procedure, and a manual producer timing study. Each is reasonable, but together they make the 12:40–15:10 rows tight for one implementer. The plan has a cut rule at 14:25 (L59), which limits the damage. | L44, L78 (+1,000 lines), L104, L147–L151, L179, L208, L59 |
| D2 | 0.10 | **Load is gated on an unverified graph-evidence shape, with no stated fallback.** `load` must find, per dataset, "a matching graph entry with a real `graph_edge` in `metadata["evidence"]`" from GRAPH_COMPLETION `only_context`. Whether LLM extraction yields such an edge for one-line records is only checked live. The CHUNKS reader does not depend on it, yet the gate as written blocks M1 if the edge shape differs. A rule to downgrade this graph proof to a warning is missing. | L101 vs L102. The field exists (`normalize_search_payload.py:130–131`, verified in round 1), but its content for these records is unverified |

Not deducted, as sound and disclosed design choices:
- Track 7 (L19).
- Pre-provisioned per-seller symmetric keys for layer 2, with the relay keyless (L21, L124, L128). The user is told
  about the trust limit.
- Hybrid TLS observed rather than enforced, with an honest claim scope (L139).
- The "new tab" fresh conversation for M3, backed by a restart rehearsal with a PID change (L222, L161). The
  statement allows "start a fresh conversation (or restart the app)".

## Arithmetic
10.00 − 0.10 − 0.10 = **9.80**

## Final score: **9.80/10** (meets the 9.00 bar)

Nothing more is needed to clear the bar. Optional polish:
- state a downgrade rule for the L101 graph-edge gate (a warning, not a block, when CHUNKS readback is complete);
- name which hardening items in L151 drop first if the 14:25 checkpoint is late.
