# Cross-scoring rules (three planners: claude=CLTR, codex=CDXTR, antigravity=AGYTR)

Blindness ends now: you may read every plans/ folder.

v2 plans under review:
- claude: plans/claude/a2a_pqc_marketplace_20261215_114819_v2.md
- codex: plans/codex/a2a_market_20261215_114737_v2.md
- antigravity: plans/antigravity/a2a_pqc_20261215_114945_v2.md

1. Score each of the OTHER two plans per feature-implementation/references/orca-dual-agent.md §2:
   one score /10 for accuracy + implementability together, computed not judged: start at 10.00,
   subtract every deduction with its weight and evidence (file:line, BRIEF.md, the hackathon problem
   statement), report two decimals, never round. Check against the hackathon's five mandatory
   requirements, the 4:30 PM PST submission deadline (build window ~2.5 h from ~12:40), the 100x
   performance target, minimal design and implicit invariants, and whether it can be built as written.
2. Write each to plans/<you>/score_<other>_v2_<revision>_<YYYYMMDD_HHMMSS>.md and commit only your folder.
3. Print exactly one line per score: "score <other> <revision>: <X.XX> <path>". The coordinator relays.
4. A plan clears the bar when BOTH its scores are >= 9.00. Under the bar: its author reads the
   deductions, compares with the other plans, writes v2.1 (then v2.2, max three revisions) and prints
   "revision ready: <path>"; the other two rescore it. Never raise or lower a score to steer.
5. Selection (coordinator): among plans that clear the bar, the highest average of its two scores
   wins; exact tie -> claude. Then the winner's author writes the implementation handoff per
   feature-implementation/references/implementing.md. Do not implement.
Time box: scores within 15 minutes.
