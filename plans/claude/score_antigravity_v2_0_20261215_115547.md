# Score: Antigravity v2 plan, revision 0 (scored by claude)

- **Plan scored:** `plans/antigravity/a2a_pqc_20261215_114945_v2.md` (448 lines, read in full).
- **Scorer:** claude planner (Claude Opus 5.5).
- **Time:** 2026-12-15 11:55 PST.
- **Rules followed:** `plans/SCORING.md` and `~/.claude/skills/feature-implementation/references/orca-dual-agent.md` §2.
- **Method:** one score out of 10 for accuracy and implementability together.
  - Start at 10.00 and subtract each deduction, with its weight and its evidence.
  - Give the result to two decimals, with no rounding and no steering.
  - Add no credit, and make no deduction for legitimate design differences from the claude plan.
- **Weight scale** (the same as the claude score of the Codex plan):
  - **1.50 critical:** breaks a Mandatory Requirement, or cannot be built as written on this machine.
  - **0.50 major:** one of these:
    - a factual error costing more than 10 min, or one that breaks the demo;
    - a missing or unsound security invariant;
    - a missing required plan element;
    - a build that doesn't fit about 2.5 h starting around 12:40 PST.
  - **0.25 moderate:** a wrong or unverified claim with a cheap fix, an unhandled failure path, or a vague acceptance criterion.
  - **0.10 minor:** a citation slip, a naming slip, or a small omission.

## Verified correct (no deduction)
I checked these claims against the repo or the installed libraries; all hold:
- Repo citations: `.gitignore:1-4`, `.entire/settings.json:1-8`, `.entire/.gitignore:1-5`, `.agents/hooks.json:1-34`, `.claude/settings.json:1-132` and `.codex/hooks.json:1-88` all match `wc -l`. `plans/BRIEF.md:7-8` and `:32` also match.
- Toolchain: `/opt/homebrew/bin/python3.14` is 3.14.3, and node is v25.9.0.
- Python version: Cognee needs `<3.15`, and the plan handles this (line 89).
- `cryptography` 50.0.2, in the scratch venv:
  - `MLKEM768PrivateKey.private_bytes_raw()` is 64 B, and `from_seed_bytes` round-trips.
  - `MLDSA65PrivateKey.private_bytes_raw()` is 32 B, and `from_seed_bytes` exists.
  - `MLDSA65PrivateKey.sign(data, context=...)` works.
  - `encapsulate()` returns `(ss, ct)`.
- Cognee 1.6.13:
  - `from cognee.infrastructure.databases.graph import get_graph_engine` imports, and `GraphDBInterface.get_graph_data` exists.
  - `RDFLibOntologyResolver(ontology_file=...)` exists, in `cognee/modules/ontology/rdf_xml/RDFLibOntologyResolver.py:119`.
  - `GRAPH_DATABASE_PROVIDER` defaults to `"ladybug"`.
  - `improve` accepts `build_global_context_index` and `review_conflicts`.
  - Storage env vars are set before import (SA-3), the same mechanism the claude second audit proved (SA2).
- Ports: 8000 is free on this machine.
- Required plan elements are all present: a 100x table with baselines, measurement and bounds (§9); rejected designs (§10); an invariants matrix (§11); a coverage gate with its command (§12); a cut line (§14); and a definition of done (§15).

## Deductions
| # | Weight | Deduction | Evidence |
|---|---|---|---|
| 1 | 0.50 | **Cognee `session_id` writes are misused** for durable learning (see the note below this table). | Plan lines 185, 186, 236, 73. Installed cognee 1.6.13 `api/v1/remember/remember.py`: the `_add_to_session` docstring ("the first plain-text write binds it"; writes go to `sm.add_qa` in the session cache) and `_bind_session_dataset` (`raise ValueError("Session is already bound to another dataset or cannot be bound")`). Research report `scratchpad/cognee_facts.md` §2: "With `session_id` it does a fast write to the session cache." |
| 2 | 0.50 | **The scope does not fit the time box.** About 2,955 lines are planned (1,530 production, 330 UI, 185 data/OWL, 910 tests) in 145 min. Tier 0 alone, 100 min, packs a lot in: a custom L1 cipher, an L2 handshake plus ratchet with Hypothesis property tests, an OWL ontology, `improve` learning, tenant isolation, a CLI that delegates through a lock file, the Entire bridge and a live 2-PID test. Every phase also needs an 85% coverage gate, a performance check and a phase report. One implementer with live Cognee/LLM debugging cannot plausibly finish this between ~12:40 and 16:30. | Plan lines 325–328 (line counts), 405 (145 min), 407–423 (Tier 0 contents and gates), 76 (lint and security gates) |
| 3 | 0.25 | **The A2A wire is labelled 1.0 but uses 0.3 names.** It calls `JsonRpcRequest(method="message/send")`; A2A 1.0.0 uses `SendMessage`. Identity keys sit in a top-level `extensions.pqc_identity` instead of `capabilities.extensions[] {uri, required, params}`. There is no `A2A-Extensions` header. | Plan lines 48, 389 ("A2A v1.0"), 181, 170. Spec https://a2a-protocol.org/latest/specification/ (1.0.0), summarised in `plans/claude/a2a_pqc_marketplace_crypto_audit_20261215_113951.md` §5 |
| 4 | 0.25 | **Tenant isolation M-3 is marked "Proven" by `ENABLE_BACKEND_ACCESS_CONTROL=true`, but the plan creates no Cognee user per tenant.** With the single default user owning both `tenant_acme` and `tenant_beta`, access control does not separate them. Isolation holds only through the call site's regex-scoped dataset list, so the cited proof is unsound, though the fix is cheap. | Plan lines 73, 358. `scratchpad/cognee_facts.md` §5: isolation needs `create_user` per agent plus `user=` on `remember`/`recall`. |
| 5 | 0.25 | **Replay protection does not survive a restart.** C-3 and C-7 rely on `SessionRatchetState`, the "session_id not already used" check and monotonic `seq`, but nothing says this state is persisted. A process restart clears it, so a captured handshake frame replays successfully. C-3's "Resolved" status holds only within one process. | Plan lines 164, 166, 349, 353; compare the claude crypto audit C5 counterexample |
| 6 | 0.10 | The `cryptography>=47.0.0` floor is wrong. 47.x ships ML-KEM/ML-DSA only in AWS-LC/BoringSSL builds; the standard OpenSSL wheels gained them in 48.0. This is harmless in practice, since cognee resolves 50.0.2. | Plan lines 145, 197, 388, 397. cryptography changelog cited in `scratchpad/a2a_pqc_facts.md` §3 |
| 7 | 0.10 | Phase 0 is gated on the user's LLM key, which idles the implementer if the key arrives late. The crypto phase needs no key. | Plan line 409 |
| 8 | 0.10 | AC-3 says Layer 1 protects the routing data "on wire". In the core architecture, broker-to-seller forwarding is an in-process `AgentRpcRouter.dispatch` call inside a single process, so there is no network hop. Layer 1 is classical-only, and hybrid PQ TLS is only a stretch goal. | Plan lines 71, 104, 182, 436 |
| 9 | 0.10 | OD-1 asks whether the submission needs a GitHub mirror, but the problem statement already settles it: "A public GitHub repo mirrored on Entire OR a native Entire repo with checkpoints pushed". | Plan line 386; problem statement, "What to submit" |
| 10 | 0.10 | The plan says local `fastembed` "eliminates embedding network calls". It does not mention that the first use downloads the `BAAI/bge-small-en-v1.5` model from Hugging Face, so the Phase 0 smoke check and conference Wi-Fi are exposed to that download. | Plan lines 26, 317, 399 |

**Note on deduction 1.** `remember(..., session_id=sid)` puts text into the session cache, not the permanent graph, and it binds that session to the first dataset it writes. The plan's flow has two problems:
- **Step 9** writes `settlement_outcomes` with `session_id=sid`, and that dataset is never passed to `improve`. Settlement outcomes therefore stay in a per-session cache that a later process, running a new session, does not recall.
- **Step 10** writes `tenant_{id}` with the same `sid`. A session already bound to `settlement_outcomes` raises when written to another dataset.

Together these put "memory that learns" across a restart, and part of MR-3, at risk, and debugging them would cost well over 10 min.

## Arithmetic
10.00 − 0.50 − 0.50 − 0.25 − 0.25 − 0.25 − 0.10 − 0.10 − 0.10 − 0.10 − 0.10 = **7.75**

## Final score: **7.75/10**

## What would lift it to 9.00 or above
1. Write durable memory without `session_id`, or give each dataset its own session and run `improve(dataset, session_ids)` on each, including `settlement_outcomes`. Add a live test that recalls a settlement outcome after a restart in a new session.
2. Cut Tier 0 to what the mandatory requirements need, and move the ratchet, the ontology, the lock-delegating CLI and the lint/security gates later. Or prove the 100-minute Tier 0 with a line-count and time budget per phase that adds up.
3. Use the A2A 1.0 names: `SendMessage`, `capabilities.extensions[]` and the `A2A-Extensions` header.
4. Either create one Cognee user per tenant, or restate M-3's proof as call-site scoping with a test on the real call site.
5. Persist the used-session and sequence state, and test a replay after a restart.
6. Change the floor to `cryptography>=48`, start the key-free phases before the key arrives, mention the fastembed model download, correct the "on wire" wording, and close OD-1 from the problem statement.
