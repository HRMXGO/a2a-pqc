# Claude v2.1 · Codex score 7.40/10

**Round 2 · revision 1** · 2026-12-15 12:12:19 PST -0800 · Planning only
Review of [plans/claude/a2a_pqc_marketplace_20261215_120129_v2.1.md](../claude/a2a_pqc_marketplace_20261215_120129_v2.1.md) at blob `41d50e9627b705740544eacf917e2e3d834c5a4f`. In each deduction, V refers to this exact file and the following numbers to its lines.
A2A_PQC · `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` · branch `A2A_PQC` · base `7fb75b8` (main `0831f32`) · review HEAD `2bbc66c1f87eeab574e0bc519f7b465cf2a5ce93`.

**The original hiring logic and card design are substantially repaired.** The current startup, deployment health check and repeat-launch instructions are independently testable blockers. These deductions apply to the specified file, with the coordinator’s updated delivery requirements.

## Calculation

`plans/SCORING.md:10–20` and `orca-dual-agent.md` section 2 specify subtraction without a weight table. Use one schedule for both plans from 10.00. Charge 1.00 for an absent mandatory requirement or core user constraint, 0.50 for a reproducible blocker on the stated primary path, 0.25 for a reachable wrong result, security boundary failure or unworkable recovery, 0.10 for a bounded gap in a verification or operating procedure, and 0.05 for an isolated factual or reference error. Count each root cause once at its highest applicable weight. No deductions for preference, deferred bonuses, unmeasured greenfield speedups honestly labeled, or external prerequisites properly surfaced.

**10.00 − 0.50 − 0.50 − 0.50 − 0.25 − 0.25 − 0.25 − 0.10 − 0.10 − 0.10 − 0.05 = 7.40/10**. Total deductions 2.60. Integer hundredths, no rounding.

## Deductions and specific repairs

### 1. The advertised setup fails on this host · −0.50

**V:62, 395–396, 541–543, 560**. The exact command creates `.venv` and immediately calls bare `pip`. On this lane `command -v pip` found nothing. [Creating a venv](https://docs.python.org/3.14/library/venv.html) does not add its executables to the parent shell’s PATH. System `python3` is 3.15.2. Use `.venv/bin/python -m pip install -e '.[dev]'` and the same interpreter for pytest, or activate the 3.14 environment first. Verify from a clean shell.

### 2. The TLS re-exec guard never becomes false as written · −0.50

**V:69, 306–319, 535–536, 614**. `os.environ.get("OPENSSL_CONF")` returns a string, whereas `ROOT/"config/openssl_pq.cnf"` is a Path. The installed Python 3.14.3 returned True for `str(p) != p` even when p named that same absolute file. Each successful exec therefore repeats the guard before any listener starts. Compare normalized strings or paths of the same type. Test a single re-exec, bounded readiness and the existing positive and negative handshakes. The group restriction itself addresses the old probe-only issue.

### 3. The required public deployment cannot pass the health checks · −0.50

**V:75, 153, 302, 399–412, 473, 575**. Off loopback a bearer token is mandatory, and every `/api/*` call requires it, including `/api/health`. LUXTR runs unauthenticated curl locally and externally (`deploy/luxor_remote.sh:128–136` and `deploy/luxor_deploy.sh:136–142`). Even if the health path is remapped, this returns an auth failure. Expose only a minimal public `/health` and keep all functional calls protected. Give LUXTR an exact mapping for `PYTHON_VERSION=3.14`, host, port, state and probe path against `deploy/luxor_deploy.sh:12–17` and `deploy/luxor_remote.sh:88–90`. Verify the app ID, authenticated page and actual restart on Luxor.

### 4. The startup chain repeats initialization and paid ingestion · −0.25

**V:78–82, 313, 325–338, 403–408**. The deployment entrypoint is `init && load && up`, while load is meant to run once per fresh store. The actual supervisor repeats the whole command after exit and on restart (`deploy/luxor_remote.sh:92–102` and `deploy/luxor_deploy.sh:155–158`). Unconditional reloading defeats the restart proof and can incur repeat charges. Split provisioning and seeding from a repeatable `up` command. Verify an unchanged key identity, zero seed writes and the changed hire after restart.

### 5. Partial recall can reverse a remembered exclusion · −0.25

**V:231–250, 276–285, 466–471, 505–512**. The join now works, but the decision treats an omitted negative fact as evidence that a seller is safe. A deal ledger with more than 20 chunks can drop the sole prior low rating. Listings can still be present, so the empty-list guard never fires. The SDK describes CHUNKS as ranked retrieval (`modules/search/types/SearchType.py:57–58`) and can return partial-state markers (`api/v1/recall/recall.py:1236–1248`). Bound and verify complete demo evidence or keep a verified current disposition per seller. Test an omitted rating and an incomplete incident result with listings still returned.

### 6. A rating ID is not bound to the submitted tenant and seller · −0.25

**V:263, 296–302, 327–334, 474, 527–532**. The POST carries both fields, but the stated acceptance checks are completion and single use of `msg_id`. A completed Acme/Quickdraft ID with a different otherwise-valid seller or tenant satisfies those checks. Store the completed tuple, derive the ledger and seller from it, reject mismatches and consume the ID atomically. Test both substitutions before the duplicate case. This is a new write-path finding, separate from the fixed ask allowlist.

### 7. Startup still violates the seller-literal gate · −0.10

**V:123, 308, 467, 533–534, 617**. Moving the table to `seller.py` fixes its placement, but `up` explicitly polls `/agents/quickdraft` in web or CLI startup. Neither module is in the grep allowlist. Use a seller-independent broker readiness check that verifies the registrations, and bound the wait if the child dies.

### 8. Publication still has two deadlines and no remote read gate · −0.10

**V:14–15, 356–359, 550–551, 565–585**. U2 allows a push until 16:30 even though the hard finish is 16:10. The completion list stops at an authorized push. Reserve the independent remote open by 16:10 under Statement 33, 186 and 291. Retain U2b because the designated session line 289 and this plan’s alternate source text differ. No deduction for choosing native Entire or for external approval itself.

### 9. The crypto gain is labeled achieved before a matched comparison · −0.10

**V:44–53, 74, 418–429**. The linked `plans/claude/a2a_pqc_marketplace_crypto_audit_20261215_113951.md:28–45` measures components on 51.0.1 and estimates full seal/open. V:138 requires a version below 51. V:421 uses a primitive cost estimate for the baseline, V:427 says 100× was reached. Keep it as a projection until identical operations on equal payloads are measured on the pinned stack. The warm/cold hire comparison itself is corrected.

### 10. The size estimates do not reconcile · −0.05

**V:138–160, 451**. Adding the rows gives 1,822 lines including 430 tests. V:160 gives about 1,390 plus 470, and V:451 gives about 1,180 plus 430. Use one estimate with the same scope and the expected removals.

## Round-one disposition and feasibility

This compares the exact revision with [my first scorecard](score_claude_v2_0_20261215_115646.md). Numbers below are the original deductions. There is no carry-over subtraction.

| Round 1 | Status in v2.1 | Evidence |
|---|---|---|
| 1 · join | Fixed for complete results | V:95–100, 231–246, 276–283 now join raw per-dataset CHUNKS in a pure policy. The separate omission case is above. |
| 2 · Cheapbot | Fixed | V:127–132, 192–201, 493–498 separate identity from optional E2E material and register all three sellers. |
| 3 · alternate reader | Fixed within the operator-selected tenant model | V:273–275, 288, 300–302, 392, 524, 532 protect all readers. A shared console credential does not authenticate different human tenants. |
| 4 · replies | Fixed | V:171–173, 226, 257–259, 518 bind and check request ID and sender, with a swap test. |
| 5 · relay | Fixed at the schema boundary | V:175–179, 203–214, 501–504 validate both directions, constrain errors and test nested plaintext. Schema checks cannot certify a malicious sender actually encrypted. |
| 6 · TLS | Enforcement design fixed, launch defect remains | V:38–41, 312–321, 535–536, 614 add a group restriction and rejecting probe. The guard defect above is charged once. |
| 7 · publication | Partial | V:340–373, 550–551 verify setup evidence and request route confirmation. The two clocks and final remote verification still need alignment. |
| 8 · template | Fixed | V:86–87, 496 negate the actual `.gitignore:2` match and test it. |
| 9 · seller references | Partial | V:123, 308, 533–534. Table moved but readiness retains a literal. |
| 10 · signature field | Fixed | V:125–133 use the custom identity extension and omit reserved JWS signatures, consistent with [A2A 1.0](https://a2a-protocol.org/v1.0.0/specification/). |
| 11 · timings | Fixed for original issues | V:263–264, 277–285, 418–429 separate cold/warm costs, bound writes and disable automatic improvement. |

**Qualification.** M1/M2 are explicit at V:67–71 and 276–289. M3/M5 have the AC7 restart, second tenant and no-candidate checks (V:78–82, 249–250, 513–540). M4 has real capture evidence. Local Entire metadata confirms `859c8d9`, `9ed4f3e` and `754ae1c` and their three claimed IDs. No Git remote is configured. Statement 289 in the assigned chat specifies a GitHub mirror, while V:356 quotes another version permitting native Entire. Honor `plans/BRIEF.md:8,22`, verify acceptance and keep GitHub off.

**Feasibility.** The 145-minute core includes a first-party web console. P5 reaches 165 minutes, 15:25 from 12:40, leaving five minutes to build freeze and 40 minutes for delivery (V:557–571). A single static page, flat package and deliberately narrow protocol fit the brief. The plan includes the 100× objective, explicit invariants, SAST/SCA and an 85% gate (V:375–376, 418–475, 541–546). LUXTR owns deployment files. Give it the corrected runtime contract before P5.

## Evidence scope

Statement references use the first user message in Orca session `83007767-1314-496d-a182-1dc8a8c2b117`, line 1 at the start of the message, blanks counted. SDK paths are under `cognee/` in the [1.6.13 release wheel](https://pypi.org/project/cognee/1.6.13/#files), inspected without installation and checked against SHA-256 `c5fb7986f6529189446ce610a34233c06419363c295f519bcbf737c706c8290e`. Rechecked the tracked non-plan tree, hooks, ignores, Python, remote and relevant checkpoint metadata. Deployment scripts were checked at `c307d9a`. No marketplace exists to run. The coordinator’s latest brief requires the app-served web page and Luxor sandbox with LUXTR, build 12:40–15:30, hard finish 16:10 PST, demo 16:30. These are static findings, not live model, cryptography or timing results. No score credit depends on beating another plan.
