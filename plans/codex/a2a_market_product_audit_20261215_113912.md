# First audit · buyer, offers and observable work

**2026-12-15 11:39:12 PST -0800 · A2A_PQC · Codex · planning only**

Lane `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` on `A2A_PQC`

Lane base `0831f3287e403e3a15baa3a5ea87c6789cbbf375` (main) · audit baseline `7fb75b8a694c4dee3a28c30ca0e7e845308e7805` · HEAD at writing `eaefebcd963b46416713f981c87fa277af7da559`.

**Scope.** Core data and workflow, who reads or writes each fact, the judging experience, and the cost of a wrong choice. [Repository profile](a2a_market_qualification_audit_20261215_113734.md) applies. The entire design below is proposed. No user decision specifies a vertical, brand, protocol, track, UI, price, topology or PQC suite.

## What exists and what is missing

`plans/BRIEF.md:7–11,21–32` fixes an agent marketplace, two encryption layers, runtime memory, sample-only use and the clock. Statement 12–13, 28–44, 75–78, 111 and 233–255 favor one changed action across restarts. `git ls-files -- . ':!plans'` and `git diff 7fb75b8 HEAD -- . ':!plans'` show no routes, screens, models, DB, CLI, workers, migrations or tests to extend. The only reusable conventions are the ignores and session hooks in the profile. No incumbent latency. No user study, capability discovery or interop proof.

## Proposed wedge

A workshop producer repeatedly buys captions from agents. The cheaper formatter drops speaker labels. A producer should only have to correct this once. **Track 7, Open Innovation** fits private procurement with buyer-owned memory. Track 3 would invite giving vendors access to the buyer's graph. Keep that boundary intact. Treat A2A as actual agent-to-agent work using a documented local protocol. Do not claim standardized A2A conformance. Two independent offers and seller policies, one buyer that selects and checks work, no real payments. No web front end.

| Producer → consumer | Proposed contract and first-order effect |
|---|---|
| Sample seller bulletin → buyer's Cognee ingestion | `data/offers.txt` carries distinct Mint basic at 2 demo credits and Pine speaker-capable at 4. Include stable offer IDs and revision. No routes, code or keys in memory. |
| Sample producer brief → same ingest | `data/brief.txt` sets the synthetic workshop, WebVTT format, cap 5 and initial basic requirement. Two independent sources with separate labels. Each fits one small chunk. |
| Producer feedback → Cognee | After observing basic output, `feedback speakers` adds a dated/numbered producer correction tied to the brief. Make it additive, bounded and idempotent. Never silently weaken it on a retrieval miss. |
| Current goal + live memory → buyer | `ask` must work after `load` exits, even with source files inaccessible. Show why each offer qualifies or fails and how the cap applies. Repeating `buy` with identical input before and after correction should switch Mint to Pine. No seller flag. |
| Buyer → selected seller → buyer | Send a synthetic two-cue job only to the selected agent. Agent validates scope, accepts or declines and formats the job. Buyer verifies receipt, price and actual cue contents, then creates a unique local WebVTT file. Show the work, cited money and requirement facts, and both encryption checks. |

**Failure UX.** No memory, missing evidence, conflicting revision, wrong workshop, invalid cap or terms, unsupported mode, no affordable provider, bad response or transport failure means a specific short refusal and nonzero exit. No fallback to cheaper or plaintext work. No file on failure, no network on failed decision. Preserve the last good file. Repeated intentional purchases create distinct synthetic artifacts. Do not claim settlement or exactly-once delivery.

## Invariants challenged on paper

Finite cases below serve as first tests. The proof is about the proposed rule, with no claim of executed application tests.

| Invariant | Argument or counterexample | Check to keep |
|---|---|---|
| Lowest price suffices | Refuted by Mint at 2 versus Pine at 4 when labels are mandatory. | Compare eligibility before sorting by integer credits then ID. |
| Winner is deterministic and eligible | Exhaust the eligible subsets of two unique IDs. Empty refuses, either singleton wins, pair takes first under the total order. Cap 1/2/4/5 and reversed order cover price boundaries. | Table tests plus a changed-price fixture, swap the ranking without changing code. |
| Two files imply memory is essential | Refuted if a local fixture loader repopulates missing results, a prior answer is cached or `buy` has a default vendor. | Remove each source, remove the store with metadata left intact, and hide files after loading. Count SDK calls, seller starts and files. |
| A newer correction always wins | Refuted by top-k dropping the correction or surfacing the older brief first. | Runtime pass must bind the expected source set to completed writes, independent of recall order. Missing version blocks. |
| Successful exchange means useful captions | Refuted by an authenticated Pine response repeating basic output. | Compare timestamp, text, cue count and speaker labels before publish. |

**Second-order effects.** Versioned rule and envelope avoid ambiguous mixed builds. No migration from an incumbent store. Keep the workshop single-user and synthetic, accept only an allowlisted correction, and never persist job text in graph or diagnostics. Rebuild rehearsal state separately, not in front of judges. No parallel writers. No feature that needs accounts, Docker or hosting.

**Impact and performance.** Proposed metric is seconds to a correct labeled artifact, including the manual re-selection and repair work avoided. Time the same small task manually and via a new process with identical quality check, report n and medians including any losses. No extrapolation. Filtering two offers is constant at this scale. Target 100× overall, plan for ~1× on selection itself. Runtime determines achievable wall time. Start with visible sources, action and learning (Statement 37, 41, 43), consider a sanitized checkpoint question (36) only after the five mandatory proofs. No ontology, shared memory, Trail, Snyk or MCP claims without the corresponding evidence.

**Checks ran OK** — targeted `nl -ba plans/BRIEF.md`, re-read selected statement lines from the verified Orca result, path-limited status and the above Git comparisons. `git check-ignore -v .market-state/ticket.vtt` unmatched as expected, so ignore state before use. No product code, tests or tools run. Open for the next passes are exact graph evidence, key ownership and actual one-person timing.
