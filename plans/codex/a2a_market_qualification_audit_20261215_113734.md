# First audit · qualification and repository profile

## Repository profile

**2026-12-15 11:37:34 PST -0800 · A2A_PQC · Codex · planning only**  
Lane `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` on `A2A_PQC`  
Lane base `0831f3287e403e3a15baa3a5ea87c6789cbbf375` (main) · audit baseline `7fb75b8a694c4dee3a28c30ca0e7e845308e7805` · HEAD at writing `859c8d9cd16a4fb20f11d91edd252bbafcda157a`.

| Item | Observed evidence and boundary |
|---|---|
| Ownership and checkout | Own project per `plans/BRIEF.md:21–25`. Main checkout `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC` is at the empty root. This is the only linked lane. No remote, remote default, release branch or upstream gate. Other writers share this lane by assignment. Only `plans/codex/` is in scope for writes, including commits. This folder initially has just `.gitkeep`. No overlapping edits there. Main has unrelated untracked agent configuration. Leave it alone. |
| Actual tree | `git ls-tree main` is empty. The next commit `7fb75b8` adds planning and capture infrastructure. All six tracked files outside planning are listed below. No application code, fixtures, schemas, migrations, UI, manifests, README, governance, licences, nested instructions, task runners, tests, CI, build or deployment surface. Greenfield applies to the application. |
| Toolchain | No project activation or setup exists. Host is Darwin arm64. Default `python3` is 3.15.2. Homebrew Python 3.14.3 is available with TLS 1.3. No Cognee CLI found on PATH. Verify dependency compatibility in the runtime pass. The event's venv instructions are suggestions for later implementation. |
| Commands and gates | Targeted and full tests, lint, type-check, formatting, coverage, build and runtime check all **not yet run**, no repo commands exist. No CI, budgets or benchmark. Companion default ≥85% targeted coverage of changed code when measurable. Aim for 100× on affected paths, report actuals, reject measured regressions. No deploy step. |
| Existing safeguards | `.gitignore:1–4` covers env files, venv and bytecode. `.entire/.gitignore:1–5` covers local capture artifacts. `.entire/settings.json:2–6` enables git refs. `.agents/hooks.json:3–30`, `.claude/settings.json:47–128`, `.codex/hooks.json:15–85` wire session hooks. No established runtime encryption, auth, UI or branding. Preserve hooks, use synthetic inputs and protect secrets. No LockDocOS rules. |
| Live boundary | No remote configured. Local commits only. No installations, builds, model/provider calls, setup, public writes, upload, deployment, releases, scoring or implementation in this task. Each future external action needs its own authority. |

## Binding evidence

The user commissioned a blind proposal through v2 in `plans/BRIEF.md:3–19,21–37`. “Statement” throughout means the first user message in Orca Codex chat `83007767-1314-496d-a182-1dc8a8c2b117`, lines counted from the first line of its text, blanks included. Retrieved untruncated. Use the 150-minute build allocation in the brief within the event deadline, independent of the earlier brainstorming horizon.

| Statement | Required proof and consequence for design |
|---|---|
| 7–21, 28–30 | Two distinct, tiny, attributable synthetic sources must actually reach persistent Cognee graph and index. A bundled demo graph cannot qualify. |
| 31–32, 111, 158–167 | A live call in a fresh process must cause an observable change. No automatic reload, cached answer or conversational carryover. Prove this in hour one. |
| 33, 168–189, 206–209, 280–286 | Entire before the first coding-agent change, code and checkpoints pushed, another viewer opens one real decision. Show the attempt, evidence and resulting change. Inspect all outgoing transcripts before exposure. |
| 34 | Remove Cognee and the same task must stop. Require per-source ablation, no fallback, no effect on refusal. |
| 233–255 | Cognee and execution each 25%, impact 20%, Entire 15%, demo 10%, security 5%. Prioritize repeatable evidence, a useful delivered artifact, and a timed comparison. Encryption stays mandatory under the brief irrespective of weight. |
| 257–276, 287–292 | Dec 15, 16:30 PST cutoff, 16:45 table judging, 18:00 finalists. Prepare a local demo, accessible source and refs, summary with track, datasets, recall and earned bonuses, plus checkpoint ID. Deck/video optional. |

**Unresolved external conflict.** Statement 289 explicitly requires a public GitHub repository mirrored on Entire, reinforced by 171–180 and 285. `plans/BRIEF.md:8,22` expressly excludes GitHub. An Entire-native repository alone does not satisfy the literal deliverable. Request a written organizer variance now, including judge access and the kickoff prerequisite. Without that or an explicit change from the user, mark submission blocked. Keep the local plan useful either way. Never silently mirror or assert eligibility. No approval assumed.

## Capture, proof and failure boundaries

- **Proven by enumeration** of the tracked tree and status, there is no application path, incumbent performance baseline, public remote or test suite to reuse. First delivery creates every producer and consumer. Use the first successful loop as baseline, separate startup, recall, exchange and end-to-end time. No speedup measured.
- **Refuted** that enabled hooks imply past checkpoint coverage. `entire status --json` reports all three agents, git-refs and automatic push policy. Yet `git show -s --format=%B 7fb75b8` has a coding-agent co-author and no checkpoint trailer. This is setup, not evidence of a tracked first application change. Verify actual session capture and chronology with the owner/mentor now. Do not retroactively invent the kickoff or enablement order.
- **Refuted** that local refs establish remote visibility. `git remote` returns nothing. Installed Entire 0.14.1 help says public native repositories grant read access to authenticated Entire users. Later require verified project, object format matching this SHA-1 repo, authorized remote, upload, ref lookup and independent judge-equivalent read. If missing, stop publication and retain local evidence. No automatic GitHub close-out.
- **Refuted** that ignored env files make transcripts or state safe. `git check-ignore` leaves sample key paths, DB and coverage outputs uncovered. CLI text and tool results may reach refs regardless of ignore rules. Extend excludes before any future setup. Inspect every outgoing full session privately. Withhold unsafe pushes. Parallel writers must stage only owned paths and check commit contents and session association.

First-order work is a demo proof matrix plus separate capture checks. Second-order risks include incompatible local toolchains, cold model I/O consuming the sprint, mixed client/schema state, secret-bearing logs and inaccessible judge links. Runtime must establish a supported interpreter and recoverable state, product must show a changed action, and security must define both layers. Track, protocol, data and stack are proposals to resolve in those passes. No existing migration or customer impact.

**Read-only checks passed** — `orca agent read 83007767-1314-496d-a182-1dc8a8c2b117 --limit 100 --json` (first user text only), `git worktree list`, `git branch --list`, `git rev-list --max-parents=0 HEAD`, `git ls-tree main`, `git ls-files -- . ':!plans'`, path-limited status and diffs in both checkouts, numbered reads of the six files and brief, `git check-ignore -v` (unmatched probes expected), `entire agent-help` and status/checkpoint/repo subcommand help, `entire status --json`, `entire version`, interpreter and SSL version probes. No peer files, sessions or proposals reviewed. Actual capture of this artifact, build feasibility, remote access and judging exceptions remain unverified here.
