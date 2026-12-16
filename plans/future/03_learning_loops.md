# #3 Learning loops: 💡House proposes rules, selling agents learn from lost deals

Status: design only, 2026-12-16. Nothing here is built. Requested by the user:

> do the agents of the marketplace have a self-learning loop, beyond what the user tell the agent to correct?

The user then approved both loops below ("please do").

## Today

- 💡House learns only from the buyer: a lasting request becomes a session note; only the buyer's tap on
  "Make this a permanent rule" runs Cognee `improve()` (`market/memory.py:310`). Note ratings (👍/👎) adjust trust; a 👎
  removes a pin.
- Cognee's automatic feedback (`AUTO_FEEDBACK=false`) and automatic session distillation (`IMPROVE_AUTO_ENABLED`) are
  off on purpose: a buying agent spends money and must not invent rules.
- Scoring is fixed code. Selling agents answer from their catalogs and learn nothing from outcomes.

## Loop A: 💡House proposes rules, the buyer decides

- Watch the buyer's own behavior across conversations: rejected offers, repeated corrections, the same filter typed
  again ("organic", "no more than $60").
- When a pattern repeats (for example 3 times), 💡House proposes it once: "You rejected non-organic produce 3 times.
  Make organic a rule?"
- The proposal is a session note with a "Make this a permanent rule" button. Nothing becomes a rule without the tap.
  "Not now" suppresses the same proposal for a cooling-off period.
- Signals are counts per rule key, not message text. They live with session memory and follow its retention.

## Loop B: selling agents learn from lost deals

- After each decision, the marketplace sends each losing seller a structured reason, never the buyer's identity or
  words: `missing_item` (Harvest: avocados), `over_budget_delivered` (Valley: delivery $14 from 9.8 mi),
  `excluded_by_rule` (Corner Fresh: no organic), `price`.
- Each seller agent aggregates its reasons and suggests changes to its owner: "Stock avocados: lost 4 orders this week",
  "Lower delivery within 10 mi". The agent suggests; the owner decides. No automatic price or stock change.
- This supports "earn as an accredited seller": sellers see why they lose and how to win.

## Privacy and security

- Losing reasons carry no buyer data and travel in the same sealed envelope over hybrid post-quantum TLS.
- Proposals and seller suggestions never change a rule, a price or stock without a human tap.
- No new external service; any classification reuses the existing Gemini Decision 2 call.

## Depends on

The grocery selling agents (lane `cd/grocery-agents`) for the delivered-total and missing-item reasons, and future
feature #1 (sentiment tracking) for frustration signals, which can raise a proposal's priority.

## Open questions for the user

1. How many repeats before 💡House proposes a rule (3 suggested)?
2. Should sellers see aggregated reasons only, or each lost deal?
3. Where do seller owners read suggestions: a seller dashboard, or a message from their agent?
