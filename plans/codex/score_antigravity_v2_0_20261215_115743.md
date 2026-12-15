# Antigravity v2 · Codex score 6.55/10

**Original v2, revision 0** · 2026-12-15 11:57:43 PST -0800 · Planning only
Review of [plans/antigravity/a2a_pqc_20261215_114945_v2.md](../antigravity/a2a_pqc_20261215_114945_v2.md) at blob `25982833b954f79eade4636e908463650bee6aab`. In each deduction, V refers to this exact file and the following numbers to its lines.
A2A_PQC · `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` · branch `A2A_PQC` · base `7fb75b8` (main `0831f32`) · review HEAD `8d659767014cbf8ab303a6b6fde1392aa1400627`.

**The first live trade and its feedback have distinct blockers.** The load step omits two datasets needed on the first read. Even after fixing that, the same session cannot be reassigned between settlement and tenant feedback. Resolve those before expanding the interface.

## Calculation

`plans/SCORING.md:10–20` and `orca-dual-agent.md` section 2 specify subtraction without a weight table. Use one schedule for both plans from 10.00. Charge 1.00 for an absent mandatory requirement or core user constraint, 0.50 for a reproducible blocker on the stated primary path, 0.25 for a reachable wrong result, security boundary failure or unworkable recovery, 0.10 for a bounded gap in a verification or operating procedure, and 0.05 for an isolated factual or reference error. Count each root cause once at its highest applicable weight. No deductions for preference, deferred bonuses, unmeasured greenfield speedups honestly labeled, or external prerequisites properly surfaced.

**10.00 − 0.50 − 0.50 − 0.25 − 0.25 − 0.25 − 0.25 − 0.25 − 0.25 − 0.25 − 0.25 − 0.10 − 0.10 − 0.10 − 0.10 − 0.05 = 6.55/10**. Total deductions 3.45. Integer hundredths, no rounding.

## Deductions and specific repairs

### 1. First negotiation targets absent datasets · −0.50

**V:69–70, 177–179, 185–186, 235–239, 261–264**. A clean load creates the two source datasets. The first negotiation also names `settlement_outcomes` and `tenant_acme` before either runtime writer runs. Their origins are explicit at `plans/antigravity/a2a_pqc_cognee_entire_audit_20261215_114320.md:61–64`. The SDK resolves names with `strict=True` and raises `DatasetNotFoundError` for any miss (wheel `api/v1/recall/recall.py:1017–1028` and `modules/data/methods/get_dataset_ids.py:28–43`). This stops AC2 before seller selection. Seed the ledgers for both tenants or omit only known, never-created optional ledgers. Test load → first negotiation for each tenant before any feedback.

### 2. One session ID is directed to two different datasets · −0.50

**V:73, 185–186, 235–242**. Step 9 binds `sid` to settlements. Step 10 reuses it with a nondefault tenant dataset. The pinned SDK raises on this change (wheel `api/v1/remember/remember.py:802–837,2359–2372`). In addition, the session write with `self_improvement=False` returns `session_stored` without graph consolidation (2404, 2441–2461, 2497–2499). Write settlements directly to permanent memory without a session and dedicate a tenant-specific session to feedback. Check completion and recall from a fresh process without that session.

### 3. Seller eligibility and tie-breaking do not determine the promised result · −0.25

**V:70, 73, 177–179, 262–263, 398**. After banning Bargain, Lattice is PQC-compliant and cheaper than Quantum. AC2 requires Quantum, while AC5 switches to Lattice after recertification. No predicate specifies whether an absent audit disqualifies an offer, what recertifies it or how a private preference interacts with a public ban. Keyword matching can also treat a clean audit discussing downgrade prevention as a failure. Require scoped affirmative status, specify ranking, and test missing, resolved, conflicting and negative evidence without hardcoding the expected winner.

### 4. A tenant slug is not an authorization boundary · −0.25

**V:73, 178, 226–239, 357**. The calls select a caller-supplied tenant under one SDK owner and include a session lane. A valid foreign slug passes the regex, and dataset filters do not scope session hits (wheel `api/v1/recall/recall.py:635–654`). Bind an actual principal to permitted datasets and session IDs or narrow the claim to a trusted simulation. Test another tenant's valid slug and session across restart. Statement 40 and 61 make the isolation claim material.

### 5. The graph viewer does not select the stored graphs · −0.25

**V:75, 232, 247–249, 304, 316**. The SDK keeps dataset-specific graph databases with access control enabled. A bare engine in a new API request uses its current context or the default graph. It cannot enumerate the separate listing and incident graphs as written. See wheel `context_global_variables.py:11–17,416`, `infrastructure/databases/graph/get_graph_engine.py:196–201` and `infrastructure/databases/graph/config.py:199–207`. Open each authorized dataset context explicitly or visualize the actual recalled evidence. Test the graph in a new server process before timing it.

### 6. A compromised broker is outside the proposed isolation model · −0.25

**V:48, 104–110, 145–153, 169–177, 259, 347**. One process has the broker, endpoint roles and access to all persisted agent keys. A test using only the broker's own key proves key mismatch. It does not establish isolation from a compromised process. A self-signed card and an advertised fingerprint alone also do not anchor an identity. Scope the demo to an honest relay that sees ciphertext, pin trusted identities independently, and avoid the stronger claim from `plans/antigravity/a2a_pqc_crypto_core_audit_20261215_114133.md:104` unless process and key access are isolated.

### 7. Settlement terms stop at the broker · −0.25

**V:148–150, 162–168, 181–185**. The broker can rewrite the hop header, including the quoted price and capability. Neither appears in the specified end-to-end authenticated fields, and no signed receipt comparison is defined. A different quote can therefore accompany the same valid inner job. Bind a canonical order digest including terms to request and signed result, compare to buyer intent before settlement, and test a changed hop quote.

### 8. The replay invariant ends at process exit · −0.25

**V:164–166, 171–174, 256–260, 349**. Keys survive restart but the seen-session set does not. An old signed handshake with sequence 1 can be accepted again by a fresh seller. The underlying audit explicitly tracks active sessions in memory (`plans/antigravity/a2a_pqc_crypto_core_audit_20261215_114133.md:106`). Persist an atomic acceptance record before execution with bounded expiry, or bind envelopes to a fresh authenticated service epoch. Test replay after recreating the worker.

### 9. The proposed frame derivation lacks forward secrecy · −0.25

**V:159–168, 315, 351**. Each frame key depends on a fixed retained master, public direction and public sequence. Disclosure of that master permits recomputation of earlier keys. This contradicts the [forward-security property](https://signal.org/docs/specifications/doubleratchet/). Call this indexed frame derivation and remove the stronger guarantee, or advance and erase chain keys. Benchmark the actual L1 ephemeral exchange and signed final frame separately from an unsigned symmetric inner frame.

### 10. The checkpoint bridge does not guarantee safe ingestion · −0.25

**V:31, 74, 264, 277–280, 360, 432**. The syntax permits leading hyphens, so an option can be interpreted instead of a checkpoint ID even with `shell=False`. Installed `entire agent-help checkpoint explain` distinguishes flags from IDs and documents a write-capable summary option. Pattern replacement and truncation also miss unrecognized secrets and key bodies. Accept only an actual full ID returned by the local listing. Review and select an explicitly safe excerpt before any file write or provider call, fail closed, and test option-like values and unrecognized sensitive text.

### 11. The proposed wire method is not the declared version · −0.10

**V:48, 170, 181, 389**. [A2A v1.0](https://a2a-protocol.org/v1.0.0/specification/) uses `SendMessage` and an extension array in `capabilities`. The proposed `message/send` and `extensions.pqc_identity` describe a different contract. Use the versioned schema and a conformance fixture or label this a private protocol. The shared dispatcher is still useful.

### 12. Completion and publication checks are incomplete · −0.10

**V:53, 74, 280, 344–345, 386, 420–433, 444–448**. Statement 33 and 181–189 require tracking from the start and pushed, independently viewable evidence. Setup `7fb75b8` lacks a trailer, so I-3 is not proven for every commit. Statement 285 and 289 explicitly require the public GitHub mirror workflow. OD-1 treats this as uncertain until 16:15 despite `plans/BRIEF.md:8,22` forbidding GitHub. Keep GitHub off, seek a documented waiver immediately, verify chronology, require an authorized push and judge-equivalent read, and block eligibility claims until resolved.

### 13. The 100-minute cut depends on later deliverables · −0.10

**V:53, 74, 199, 264, 405–433, 444–447**. The Tier 0 three-process demo includes checkpoint self-explanation (`plans/antigravity/a2a_pqc_interface_security_audit_20261215_114428.md:38`), but the checkpoint source, highlight and summary arrive in Phase 5 after the optional UI. Move the real decision and submission fields ahead of the cut. Make the third process conditional on ingestion. This is a local dependency-order defect independent of the external publishing gate.

### 14. Normal staging omits the declared committed template · −0.10

**V:86, 196–198, 287–299, 410**. `git check-ignore -v .env.example` confirms `.gitignore:2` still covers the template after the listed additions. Add an exact template exception or document the sample variables in README. Verify a fresh checkout contains the intended template and no real secrets.

### 15. The advertised OpenSSL dependency floor is too low · −0.05

**V:30, 145, 197, 333, 397**. The [cryptography changelog](https://cryptography.io/en/latest/changelog/) distinguishes the AWS-LC/BoringSSL support in 47 from OpenSSL wheel support in 48. The range can resolve correctly today but admits incompatible 47.x wheels. Require `>=48,<51` or pin the tested 50.0.2.

## Requirement and feasibility check

| Area | Result |
|---|---|
| M1 and M2 · Statement 30–31 | V:69, 178, 235–242, 261–264 provide two small sources, lazy SDK configuration and a real runtime call. The incident-only question can work while the first trade fails. |
| M3 and M5 · Statement 32, 34, 111 | V:69–73, 222, 355–359, 375–376 plan a useful restart and comparison. Require an actual successful default trade, changed action in a new PID and zero work on memory loss. Keep the explicit no-memory comparison observational. See findings 1–4. |
| M4 · Statement 33 | V:74, 345, 386, 432 identify the intended decision and review. Local plan commit `737ccc3` has an Entire trailer. `.entire/settings.json:2–6` enables git-refs. No remote is configured. See findings 12–13. |
| Time, minimality and performance | V:310–334 and 403–438 estimate 145 minutes through Tier 1, ending at 15:05 PST from 12:40, 85 minutes before 16:30. About 2,955 lines of product, tests, UI and samples make the schedule aggressive, but volume alone earns no penalty. Preserve the CLI proof before the dashboard. Rejected alternatives, 100× target and bounds are present. Findings 5 and 9 address the actual measurement paths. |
| Quality and invariants | V:338–379 specify tamper properties, ≥85% aggregate coverage, live tests and scanning. Claims marked proven still need a construction or counterexample-resistant check. Live timing and access credentials are unverified, as expected for planning. |

## Evidence scope

Statement references use the first user message in Orca session `83007767-1314-496d-a182-1dc8a8c2b117`, line 1 at the start of the message, blanks counted. SDK paths are under `cognee/` in the [1.6.13 release wheel](https://pypi.org/project/cognee/1.6.13/#files), inspected without installation and checked against SHA-256 `c5fb7986f6529189446ce610a34233c06419363c295f519bcbf737c706c8290e`. Rechecked the tracked non-plan tree, hooks, ignores, Python, remote and relevant checkpoint metadata. No app exists to run. These are static findings, not live model, cryptography or timing results. No score credit depends on beating another plan.
