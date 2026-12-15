# Audit pass 1: requirements, platform and Entire (claude)

- Scope: the binding problem statement, the repository profile, the local toolchain, Entire state, track choice.
  Not in scope here: the encryption layers (pass 2) and Cognee API details (pass 3).
- Repo/worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC`, branch `A2A_PQC`, base `7fb75b8`.
- Timestamp: 2026-12-15 11:37 PST (America/Los_Angeles).
- Not verified: Entire remote/server-side behaviour (no remote exists yet), Snyk, the LLM provider account.

## 1. Repository profile

| Item | Observed |
|---|---|
| Checkout | Lane worktree above. Main checkout `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC` on `main` (`0831f32`). `git worktree list` shows only these two. `git remote -v` is **empty**: no origin, no Entire remote yet. |
| Ownership | **own** (the user's hackathon repo). Not upstream. |
| Branches | Lane branch `A2A_PQC`; integration branch `main`. No release branch. |
| Content | Greenfield. Tracked files: `.gitignore`, `.claude/settings.json`, `.codex/hooks.json`, `.agents/hooks.json`, `.entire/settings.json`, `.entire/.gitignore`, `plans/BRIEF.md`, `plans/*/.gitkeep`. No source, no tests, no CI, no task runner, no README. |
| Agent instructions | No `CLAUDE.md` / `AGENTS.md` in the repo. `.claude/settings.json` holds only Entire hooks (PostToolUse on Agent/Skill/Bash, PreToolUse on Agent). |
| Toolchain | `python3` = Homebrew 3.15.2 (OpenSSL 4.1.0). `python@3.14` = 3.14.3 (OpenSSL 3.6.2). No 3.12/3.13, no `uv`, no `pyenv`. `node`/`npm` present. `openssl` CLI 4.1.0. `entire` CLI 0.14.1. |
| Commands | None exist yet. Proposed (plan): `python -m pytest -q`, `python -m pytest --cov=a2apqc --cov-report=term-missing`, `python -m a2apqc.cli ...`. All `not yet run`. |
| Gates | No repository threshold: default **85% targeted coverage on changed code** (skill default). No CI. Performance measured by `time.perf_counter` micro-benchmarks (proposal). |
| Planning folder | `plans/claude/` (from `plans/BRIEF.md`, overriding the skill's `docs/plans` default). |
| Invariants | `.gitignore:1-4` ignores `.env`, `.env.*`, `.venv/`, `__pycache__/`. Sample data only. Public repo: checkpoints include prompts and transcripts. |
| Live actions | Cognee `remember`/`improve`/`recall` call a paid LLM/embedding API (provider key in `.env`, not present: no `.env` in either checkout). Creating the Entire repo, adding its remote, `git push`, `entire checkpoint push`, `entire trail create` are user-owned (`entire agent-help`: "the user's — suggest, don't run" for `repo`; `checkpoint push` "Never run this unless the user explicitly asks"). |
| Platforms | None. No Docker in the repo. The Cognee MCP Docker image in the problem statement is optional and not needed (pass 3). |

## 2. Binding requirements matrix (problem statement, Mandatory Requirements)

| # | Requirement (quoted essence) | How a plan must meet it | Risk |
|---|---|---|---|
| M1 | "Load at least two distinct sources of information into Cognee ... Keep them small and use sample data." | Two sample files in separate datasets, e.g. a marketplace listings file and a past-deals/incident log. | Low |
| M2 | "Your agent must call Cognee ... while it runs. Answers pre-computed once and hard-coded ... do not count." | The buyer agent calls `cognee.recall` on every hiring decision. | Low |
| M3 | "start a fresh conversation (or restart the app) and show one answer or action that depends on what the agent learned earlier." | Cognee storage on disk inside the repo (gitignored); demo restarts the process; the hire choice changes because of a stored outcome. | Medium (needs a persistent data dir and a real outcome written in run 1) |
| M4 | "run entire enable before your first coding-agent change ... Push your checkpoints with your code ... pick one decision ... open its checkpoint" | Entire already enabled (`entire status`: Enabled, agents Antigravity, Claude Code, Codex; backend git-refs). Missing: an Entire-native repo + remote, and a push. One decision checkpoint chosen and documented. | **High**: no remote exists; user action needed before 16:30. |
| M5 | "Memory must be central ... If your app works the same with Cognee removed, it will be disqualified." | The buyer agent has no seller knowledge except what it recalls; no hard-coded vendor table; no fallback that bypasses recall. | Medium (design must not grow a local registry cache that makes Cognee optional) |

Judging weights: Cognee depth 25%, technical execution 25%, real-world impact 20%, Entire use 15%, demo 10%, security 5%.
"projects where memory feels bolted on will be scored down" — so the encryption story must not crowd out memory.

## 3. Track choice (proposal)

**Track 3: Multi-Agent Teams With Shared Memory.** Reasons:
- An A2A marketplace is multi-agent by construction (buyer agent, seller agents, a broker).
- Track 3's Cognee shape is "One Cognee graph several agents read and write, with isolation per user or tenant",
  which is exactly a marketplace: a shared market graph (listings, reputation) plus per-tenant private memory.
- It unlocks bonus criteria cheaply: multi-agent shared memory, agent actions (hire, send task, post rating),
  memory that learns (ratings via `improve`), visible memory (show recall sources), and security (5%), which
  the double encryption speaks to directly.
- Its Entire angle ("use entire session resume to hand work between agents and people") matches this build:
  three planner agents in Entire-tracked sessions, then an Antigravity implementer from a handoff.

Rejected: Track 7 (Open Innovation) fits but earns no structure from the judges' table; Track 4/1 would make the
marketplace secondary.

## 4. Entire state (observed)

- `entire status`: Enabled on branch `A2A_PQC`; three active sessions (Claude Code `1880c5ff...`, Codex, Antigravity).
- `entire checkpoint list`: 0 checkpoints before this planner's first commit; commit `859c8d9` (handoff) is the
  first commit of tracked agent work on this branch.
- `entire agent-help`: "Current repo: not auto-detectable here (no origin remote / detached HEAD)". `trail`
  commands need network and keyring (login).
- Checkpoint commands available: `list`, `explain [--full]`, `search`, `push`, `tokens`.

### Decision checkpoint candidates (proposal)
The demo needs "one decision your team made". Real decisions already exist in tracked sessions:
1. **This audit (pass 2 finding):** the planned "double layer" changed once the toolchain test showed TLS 1.3 on
   local OpenSSL already negotiates hybrid PQ key exchange `X25519MLKEM768`; layer 2 moved from "PQ for transport"
   to "end-to-end envelope the broker cannot read". Tried / learned / changed, in one checkpoint.
2. The three-planner blind plan selection (cross-scoring), once it happens.
3. A build-time decision (e.g. PQC library or A2A SDK vs hand-rolled), if the implementer makes one; it must
   be committed on its own so it gets its own checkpoint.

## 5. Security findings in this pass
- **S1 (real, needs the user):** this planner's session ran `env | grep -i orca`, which printed local Orca values
  including `ORCA_AGENT_HOOK_TOKEN` and `ORCA_AGENT_LAUNCH_TOKEN` into the session transcript. Entire checkpoints
  include transcripts and the submission repo is public. Before any push: run
  `entire checkpoint explain <id> --full` on every outgoing checkpoint and redact or drop affected ones
  (problem statement: "inspect what each session captured ... before you push"). These are local-machine tokens,
  not cloud credentials, but they must not be published.
- `.env` is gitignored (`.gitignore:1-2`). The plan must also gitignore key material and the Cognee data dir.

## 6. Performance (pass scope)
Greenfield: no current path to measure. Time-to-demo is the binding budget. Pass 2/3 set per-path baselines.

## 7. Implicit invariants in this pass
- **I-P1 `.env` never committed:** proven by `.gitignore:1-2` (pattern-enforced); keep with a pre-push check
  `git ls-files | grep -E '(^|/)\.env'` returning nothing (to be added to the demo checklist).
- **I-P2 sessions are tracked before the first coding-agent change:** proven by `entire status` (Enabled, three
  agents) and `.claude/settings.json` hooks, observed before any source exists.
- **I-P3 the repo is pushable to Entire:** **refuted** today: `git remote -v` is empty. Counterexample: a `git push`
  now has no destination. This is an owed user action, not a code bug.

## 8. Questions for other passes and the user
- User: which LLM/embedding provider and key for Cognee (paid calls)? Who creates the Entire-native repo and remote,
  and when? Is Snyk in scope?
- Pass 3: Cognee's supported Python versions vs 3.14/3.15 here.
- Pass 2: library availability for ML-KEM on this toolchain.

## 9. Commands run
`git remote -v` (empty), `git worktree list`, `git rev-parse HEAD`, `entire status`, `entire checkpoint list`,
`entire agent-help [repo|trail|checkpoint push|checkpoint explain]`, Python/OpenSSL version probes: all OK.
