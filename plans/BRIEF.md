# Planner brief: A2A_PQC hackathon project (blind, three-way)

You are one of three independent planners (Claude Code, Codex, Antigravity). Plan blind: do not read the
other planners' folders until all three v2 plans exist.

## The user's words (verbatim)
- "I want to contemplate the posibility of buildign a A2A marketplace with double layer of encryption."
- "make sure we use entire instead of github and cognee."
- The hackathon requirements were already shared with you: "Agentic AI Hackathon 2.0: Official Problem
  Statement" (Agents With Memory, Powered by Cognee and Entire). All five Mandatory Requirements are hard
  constraints; bonus criteria and judging weights guide trade-offs.

## Skill
Run `large-feature-plan-and-implementation` with its companion `feature-implementation`, in full:
- Claude / Codex: ~/.claude/skills/large-feature-plan-and-implementation/SKILL.md and
  ~/.claude/skills/feature-implementation/SKILL.md (+ references/).
- Antigravity: ~/.gemini/skills/large-feature-plan-and-implementation/SKILL.md and
  ~/.gemini/skills/feature-implementation/SKILL.md (+ references/).
Sequence: focused audit passes -> v1 -> one second audit -> v2. Planning only: do not implement.

## Scope and constraints
- Repo: Entire-native (no GitHub). Lane worktree: this worktree, branch A2A_PQC. The repo is empty (one
  empty initial commit): plan a greenfield build.
- Cognee is the load-bearing memory layer (remember/recall at runtime, survives a fresh start, >=2 small
  sample sources). Entire tracks every coding-agent session; one real decision checkpoint is the demo story.
- "Double layer of encryption": define the two layers concretely (e.g. transport + end-to-end message
  layer, classical + post-quantum hybrid). The repo name is A2A_PQC; whether PQC is in scope is your
  proposal to justify, not a given.
- Pick a hackathon track and say why. Mark every choice the user has not made as your proposal.
- Time box: submissions close 4:30 PM PST today (Dec 15 2026). The plan must be buildable by one
  implementer in about 2.5 hours, with a cut line (what ships first, what is stretch).
- Sample data only; .env never committed; no Docker unless the plan justifies it (Cognee MCP image is optional).

## Output
Write only under plans/<you>/ (claude/, codex/ or antigravity/), with the skill's timestamped names.
Target: v2 written within ~60 minutes of start. Then tell the coordinator by one line in your terminal output:
"v2 done: <path>". Cross-scoring instructions follow when all three v2 plans exist.
