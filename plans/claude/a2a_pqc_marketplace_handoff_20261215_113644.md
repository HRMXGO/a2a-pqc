# A2A PQC marketplace: planner handoff and index (claude)

- Timezone: America/Los_Angeles (PST). Started 2026-12-15 11:33 PST.
- Repo: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` (lane worktree), branch `A2A_PQC`,
  base commit `7fb75b8` ("Enable Entire ... planner brief and folders"). Main checkout:
  `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC` on `main` (`0831f32`).
- Role: Claude planner, one of three blind planners (Claude, Codex, Antigravity). Planning only. Writes only under
  `plans/claude/`. Never opens `plans/codex/` or `plans/antigravity/` before all three v2 plans exist.

## The user's words (verbatim, from plans/BRIEF.md)
- "I want to contemplate the posibility of buildign a A2A marketplace with double layer of encryption."
- "make sure we use entire instead of github and cognee."
- Binding: "Agentic AI Hackathon 2.0: Official Problem Statement" (Agents With Memory, Powered by Cognee and Entire).
  All five Mandatory Requirements are hard constraints.

Source of the problem statement: the user pasted it to the coordinator session (Claude session `535d52ed`, same
worktree). This planner extracted only that pasted block, verbatim, to its scratchpad; nothing else from the
coordinator session was read.

## Decisions
User decisions (binding): use Entire (no GitHub); use Cognee; plan a greenfield build; sample data only; `.env`
never committed; no Docker unless justified; one implementer, ~2.5 h; submissions close 16:30 PST.

Everything else in these artifacts is the planner's **proposal**, marked as such.

## Artifacts
| Step | Path | Status |
|---|---|---|
| Handoff (this file) | `plans/claude/a2a_pqc_marketplace_handoff_20261215_113644.md` | done |
| Audit pass 1: requirements, platform, Entire | `plans/claude/a2a_pqc_marketplace_platform_audit_20261215_113659.md` | done |
| Audit pass 2: two encryption layers | `plans/claude/a2a_pqc_marketplace_crypto_audit_20261215_113951.md` | done |
| Audit pass 3: Cognee memory | `plans/claude/a2a_pqc_marketplace_memory_audit_20261215_114223.md` | done |
| v1 plan | `plans/claude/a2a_pqc_marketplace_20261215_114359_v1.md` | done |
| Second audit | `plans/claude/a2a_pqc_marketplace_second_audit_20261215_114733.md` | done |
| v2 plan (canonical) | `plans/claude/a2a_pqc_marketplace_20261215_114819_v2.md` | done |

## Shared-index note
All three planners share this worktree's git index. Commit `47a3e30` (claude, audit pass 1) also captured
`plans/codex/a2a_market_qualification_audit_20261215_113734.md`, which the Codex planner had staged at that moment.
This planner saw only the file name in `git log --name-only` output and did not open it. History was not rewritten
(other agents commit concurrently). From then on, claude commits use `git commit -- plans/claude/` so only this
folder is committed.

## Approval status
None. Planning only. v2 written 2026-12-15 11:48 PST; awaiting cross-scoring instructions. In Orca the cross-scoring protocol (`orca-dual-agent.md`) selects the plan; the brief says
cross-scoring instructions follow when all three v2 plans exist.

## Standing rule from the coordinator (2026-12-15, mid-session)
If this session reaches 75% of its context window, or is compacted once: finish the current step, update this
handoff index, and tell the coordinator; a fresh session continues from these files.

## Cross-scoring, round 0 (claude as scorer, 2026-12-15 11:56 PST)
- codex v2 (`plans/codex/a2a_market_20261215_114737_v2.md`): 8.55 → `plans/claude/score_codex_v2_0_20261215_115440.md`
- antigravity v2 (`plans/antigravity/a2a_pqc_20261215_114945_v2.md`): 7.75 → `plans/claude/score_antigravity_v2_0_20261215_115547.md`
Scores were computed by two forks of this session with one shared weight scale; the top deductions were spot-checked
against the cited plan lines, problem statement line 296 and the installed cognee `remember.py`.

## Revision v2.1 (2026-12-15 12:01–12:05 PST)
- Round-1 scores of claude v2: antigravity 8.45, codex 8.00 (under the bar).
- v2.1: `plans/claude/a2a_pqc_marketplace_20261215_120129_v2.1.md` answers every deduction (R1–R14) and folds in the
  coordinator update: hard finish 16:10, our own web page, Luxor sandbox via LUXTR (R15).

## Cross-scoring, round 2 (claude as scorer, 2026-12-15 12:12 PST)
- codex v2.1: 9.80 → `plans/claude/score_codex_v2.1_20261215_121100.md` (round-1: 5 fixed, 1 partly)
- antigravity v2.1: 8.10 → `plans/claude/score_antigravity_v2.1_20261215_121029.md` (round-1: 8 fixed, 1 partly, 1 not;
  new: no Luxor deploy contract, window planned to 16:30, unauthenticated tenant header)
