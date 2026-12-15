# Antigravity v2.1 · Codex score 6.75/10

**Round 2 · revision 1** · 2026-12-15 12:13:27 PST -0800 · Planning only
Review of [plans/antigravity/a2a_pqc_20261215_120126_v2.1.md](../antigravity/a2a_pqc_20261215_120126_v2.1.md) at blob `90e0f78351305906839ee98d42a8c251dae57e01`. In each deduction, V refers to this exact file and the following numbers to its lines.
A2A_PQC · `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` · branch `A2A_PQC` · base `7fb75b8` (main `0831f32`) · review HEAD `a6017b923e22590c99cdf33ffa3412c456216830`.

**The revision repairs the original session collision and the security model.** The first cross-user trade still fails for a different SDK reason. The deployment requirement also changed. I applied the coordinator’s current instructions to the specified file and did not penalize the choice of a local CLI for development.

## Calculation

`plans/SCORING.md:10–20` and `orca-dual-agent.md` section 2 specify subtraction without a weight table. Use one schedule for both plans from 10.00. Charge 1.00 for an absent mandatory requirement or core user constraint, 0.50 for a reproducible blocker on the stated primary path, 0.25 for a reachable wrong result, security boundary failure or unworkable recovery, 0.10 for a bounded gap in a verification or operating procedure, and 0.05 for an isolated factual or reference error. Count each root cause once at its highest applicable weight. No deductions for preference, deferred bonuses, unmeasured greenfield speedups honestly labeled, or external prerequisites properly surfaced.

**10.00 − 1.00 − 0.50 − 0.50 − 0.25 − 0.25 − 0.25 − 0.25 − 0.10 − 0.10 − 0.05 = 6.75/10**. Total deductions 3.25. Integer hundredths, no rounding.

## Deductions and specific repairs

### 1. Luxor is explicitly excluded · −1.00

**V:56–57, 74, 103–109, 231, 303–314, 325–328**. The coordinator made a Luxor sandbox the target and reserved its scripts to LUXTR. The revision still calls cloud deployment a non-goal, binds the buyer UI only to loopback and provides no sandbox entrypoint or target verification. `plans/BRIEF.md:32` concerns Docker and sample data, not a ban on hosting. Provide a single supervised buyer/peer startup, authenticated browser access, internal relay ports, retained state, a minimal public health check, and a fresh-process cloud purchase. Map the app to `deploy/luxor_deploy.sh:12–20,136–151` and `deploy/luxor_remote.sh:88–101,128–136` without editing LUXTR files. This is one deduction for the missing target, not one per missing setting.

### 2. The documented package command has no executable module · −0.50

**V:63, 215–233, 307–312**. The complete file map includes `src/a2a_pqc/__init__.py` and `cli.py` but no `__main__.py`. [Python package execution](https://docs.python.org/3.14/using/cmdline.html) requires `a2a_pqc.__main__` for `python -m a2a_pqc`, confirmed in local Python 3.14 `runpy.py:143–153`. The first command cannot dispatch as mapped. Add a thin package entrypoint, or standardize on an executable `python -m a2a_pqc.cli` with an explicit main guard and subprocess smoke test.

### 3. Seeding fixes absence but tenant reads still cannot resolve the shared datasets · −0.50

**V:68–71, 169–175, 196, 271–272**. All five datasets exist, but the registrar owns the three public ones. In the pinned SDK `datasets=[names]` is restricted to the caller's owned datasets even after ACL grants. See wheel `api/v1/recall/recall.py:630–635,1017–1028`, `modules/data/methods/get_dataset_ids.py:28–43` and `get_datasets.py:10–15` in that same directory. The first trade under Acme or Beta encounters a strict missing-name error. Persist the granted UUIDs, use `dataset_ids=[...]` for both readers, map returned IDs to source domains, and run both first trades under the actual tenant identities.

### 4. Durable writes and improvement do not consistently target the same owner · −0.25

**V:70–71, 169–177, 291**. Beyond the read problem, a tenant writing `dataset_name="settlement_outcomes"` can create a private namesake. On feedback, `improve(dataset="tenant_acme")` without `user` resolves under the default account. See wheel `modules/pipelines/layers/resolve_authorized_user_datasets.py:30–46` and `api/v1/improve/improve.py:90–99,505–522`. Use the actual shared `dataset_id` for settlement writes and the same authorized `user` plus dataset UUID for improvement. Bind forget to an authorized owner too. Assert stable owner/UUID, successful improvement and no duplicate ledger after restart.

### 5. The graph endpoint omits two required SDK arguments · −0.25

**V:31, 74, 178–179, 245, 312**. Dataset context switching is the right fix, but the proposed first call `get_authorized_existing_datasets(user=principal)` raises TypeError before iteration. Wheel `modules/data/methods/get_authorized_existing_datasets.py:12–17,31–45` requires `datasets`, `permission_type` and `user`. Pass authorized UUIDs or explicit None with `permission_type="read"` and the principal, restrict the visible set, then enter the per-dataset contexts. Verify the resulting graph from a fresh process.

### 6. An omitted quarantine can admit a banned seller · −0.25

**V:175, 190–202, 273–274**. An affirmative tenant recertification can coexist with a public quarantine. If the graph result omits that incident but returns other facts, the rule sees a clean candidate. Top-ranked graph context does not guarantee all source bodies, and the CHUNKS supplement is conditional. See wheel `api/v1/recall/recall.py:1032–1049` and `modules/graph/utils/resolve_edges_to_text.py:48–61`. Require complete public status for each candidate before applying tenant overrides and refuse incomplete results. Test with only the ban removed from recall, not from the store.

### 7. The probe does not enforce a hybrid exchange on both hops · −0.25

**V:29, 52, 69, 136–141, 310, 326**. A TLS 1.3 minimum permits other groups. The separate `s_client` call to the broker observes one negotiation and says nothing about the actual seller connection. [OpenSSL documentation](https://docs.openssl.org/3.6/man3/SSL_CTX_set1_curves/) describes default group offers. Enforce the promised group on both hops with a negative classical-only test on each target, or scope the claim to verified TLS 1.3 with an observed hybrid option. Keep the independent hybrid message layer.

### 8. The Phase 2 gate needs Phase 3 code · −0.10

**V:68–71, 287–291, 309–310**. Phase 2 requires a live load, exit and first negotiation. The CLI and all broker and seller handlers first appear in Phase 3. Test ingestion, per-user evidence and pure selection in Phase 2, then require end-to-end negotiation in Phase 3 with a running seller fixture.

### 9. The cut line and hard finish still use the old scope · −0.10

**V:23, 74, 303–314, 325–327**. A 135-minute build from 12:40 ends at 14:55. There are 35 minutes to 15:30 and another 40 to 16:10, not 95 discretionary minutes. The 100-minute CLI cut omits the now-required app-served page. Protect a minimal page in the cut, treat the graph enhancements and checkpoint ingestion separately, and freeze submission work at 16:10. The 16:30 slot is the demo.

### 10. The source budget is understated · −0.05

**V:23, 219–235**. The seven Tier 0 Python rows alone sum to 960 lines, versus 760 and 835 in two summaries. The full table totals 1,932 including configs and tests versus the stated 1,735. Reconcile categories and protect test time. No separate deduction for choosing a larger implementation.

## Round-one disposition and feasibility

This compares the exact revision with [my first scorecard](score_antigravity_v2_0_20261215_115743.md). The previous 6.55 was not the starting point.

| Round 1 | Status in v2.1 | Evidence |
|---|---|---|
| 1 · missing ledgers | Original cause fixed, first trade still blocked | V:22, 68, 169–170 seed all five. The new ACL/name resolution problem is above. |
| 2 · session collision | Fixed | V:21, 171–176 use durable writes and remove the session ID. User and UUID targeting still need correction independently. |
| 3 · eligibility | Fixed on complete evidence | V:181–202 define public quarantine precedence, affirmative status and price/ID order. Missing evidence is a separate case. |
| 4 · tenant isolation | Fixed for the declared local principal model | V:168–172 grant per-user access and remove the session lane. A public deployment needs an authenticated binding instead of relying on a caller-supplied header. Covered under deployment only. |
| 5 · graph | Partial | V:179 switches contexts correctly in concept but cannot reach the loop as written. |
| 6 · broker trust | Fixed | V:99–130, 160, 261, 269 limit the claim to an honest relay with separate role keys and TOFU. No hostile-process guarantee remains. |
| 7 · terms | Fixed | V:149–155, 267 bind the order digest to request and signed receipt. |
| 8 · replay | Fixed | V:155, 263 persist before execution, with a restart test. |
| 9 · retained master | Fixed | V:143–147, 253, 265 remove the indexed static-master design and prior forward-secrecy claim. |
| 10 · checkpoint bridge | Fixed | V:208–213 require listed IDs and explicit review before storage or ingestion. Inspect any preview outside captured output. |
| 11 · wire | Fixed | V:24, 109–111, 156–158 use [A2A 1.0](https://a2a-protocol.org/v1.0.0/specification/) names and extension placement. |
| 12 · submission | Fixed for original gate | V:90–93, 321 cover chronology, native confirmation, authorized push and independent read. The designated statement line 289 and the alternative copy differ. Confirm the governing text and avoid GitHub per `plans/BRIEF.md:8,22`. |
| 13 · checkpoint cut | Fixed for original dependency | V:23, 73, 230, 310 move the real decision highlight and README into P3. |
| 14 · template | Fixed | V:219, 258 add the exact negation needed after `.gitignore:2`. |
| 15 · package floor | Fixed | V:27, 220 require cryptography 48 or later within Cognee’s cap. |

**Qualification.** M1 has two synthetic sources and M2 has actual SDK calls. M3 and M5 have a sensible changed-action scenario, observational control and restart test at V:68–71, 195–202, 287–291. They still depend on the corrections above. M4 has a clear owner checklist and a decision story selected during the build. `git remote` is empty. Local checkpoints and subsequent commit trailers establish tracking evidence only.

**Feasibility.** V:239–277 give a 100× target, measured component inputs, bounded slower paths, rejected alternatives and explicit invariants. The dedicated buyer page is a useful scope reduction. V:281–297 provide live tests, the 85% gate and scans. V:287 labels three subprocess steps as two PIDs. Use the actual three steps in the demo and report. No separate deduction for the label or the deferral of optional bonuses.

## Evidence scope

Statement references use the first user message in Orca session `83007767-1314-496d-a182-1dc8a8c2b117`, line 1 at the start of the message, blanks counted. SDK paths are under `cognee/` in the [1.6.13 release wheel](https://pypi.org/project/cognee/1.6.13/#files), inspected without installation and checked against SHA-256 `c5fb7986f6529189446ce610a34233c06419363c295f519bcbf737c706c8290e`. Rechecked the tracked non-plan tree, hooks, ignores, Python, remote and relevant checkpoint metadata. Deployment scripts were checked at `c307d9a`. No marketplace exists to run. The coordinator’s latest brief requires the app-served web page and Luxor sandbox with LUXTR, build 12:40–15:30, hard finish 16:10 PST, demo 16:30. These are static findings, not live model, cryptography or timing results. No score credit depends on beating another plan.
