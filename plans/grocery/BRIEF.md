# Brief: grocery selling agents in the A2A SS Marketplace

Lane worktree: /Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents, branch cd/grocery-agents, base origin/main (6195cca).
Origin is Entire (et/a2a-pqc); GitHub HRMXGO/a2a-pqc is a mirror (GH_TOKEN=$(gh auth token --user HRMXGO), never ShinobiTx).
Planning folder: plans/grocery/ (Claude writes only in claude/, Antigravity only in antigravity/; do not read the other's folder until both v2 plans exist).

## Skills to follow (read in full)
- Claude: ~/.claude/skills/feature-implementation/SKILL.md and its references/.
- Antigravity: ~/.gemini/skills/feature-implementation/SKILL.md and its references/.
- Dual-agent rules: references/orca-dual-agent.md (cross-score v2 plans to 9.00+, computed scores).

## The user's decisions (approved demo script, 2026-12-16)
- The product is the A2A SS Marketplace: "where buying and selling agents trade securely, whether your business is open or closed." "Your buying and selling agents work side by side: buy what you need, and earn from what you sell." 💡House is our buying agent.
- Add four grocery store SELLING agents, real A2A services like the existing Mint/Pine/Oak/Cedar/Willow (own Agent Card, hybrid post-quantum TLS, sealed envelope):
  | Store | Sells | Distance | Delivery |
  | Corner Fresh | conventional only | 4.2 mi | $7 |
  | Greenleaf Market | conventional and organic | 1.1 mi | $3 |
  | Harvest Co-op | organic only, no avocados | 2.5 mi | $5 |
  | Valley Organics | organic only, cheapest groceries | 9.8 mi | $14 |
- Budget in USD, not credits: $60/week, covering groceries + delivery. Delivery cost grows with distance (user: "distance and cost also compounds in the selection").
- 💡House decides: rules first (budget; organic once taught) -> list match (items supplied) -> delivered total.
- Week 1: "Veggies and fruit for the week, under $60" (7 items: spinach, carrots, broccoli, tomatoes, apples, bananas, strawberries). Corner Fresh 7/7 $38+$7=$45 wins; Greenleaf conventional $46+$3=$49; Harvest $52+$5=$57; Valley $44+$14=$58.
- Groceries arrive; user: "Wait, none of this is organic." User teaches by chat or voice: "From now on, my groceries need to be organic." -> session note "I noted: groceries must be organic." -> Make this a permanent rule -> "Pinned." Cognee keeps the user's words (existing versioned-rule machinery, like F1/F2).
- Week 2, new conversation: "Same list, plus avocados. Under $60." 💡House: "I remember: organic produce, $60 budget." Corner excluded (no organic); Valley 8/8 $49+$14=$63 over budget; Harvest 7/8 (no avocados) $50+$5=$55; Greenleaf organic 8/8 $52+$3=$55 wins.
- Stock and prices VARY per run (user chose "stock that varies"), with a fixed demo seed that replays exactly the outcomes above.
- Keep the captions and NDA agents ("they should stay"). Chat and voice only: no preference forms. Latest rule replaces the old one, history kept, unless the user says it applies only this time.
- Deployment to Luxor is a separate go. Never print secrets; repo is public; sample data only; never weaken security.

## Store logos (user, added 2026-12-16)
"make sure that the grocery stores have their own logo, so they aren't plain letters"
Each grocery seller gets an original, simple SVG logo shown in the app wherever the store appears (offer cards, Agent Card / discovery list, receipts). Plan it as part of this feature; keep it minimal (static SVG assets, no new dependency).
