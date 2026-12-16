# #5 Closest matches: when nothing fits exactly, 💡House shows the nearest offers

Status: design only, 2026-12-16. Nothing here is built. Requested by the user:

> If no selling option matches the requirements, the agent brings the ones that are closer to what was asked by the
> user.

and: "whatever is missing add it to the next features list."

## Today

- When no offer meets the buyer's rules and budget, 💡House says "None of them fits your rules and budget, so I won't
  buy anything." (`market/voice.py`), and the decision is "No hire" (`market/buyer.py`). The buyer gets no
  alternatives.

## Design

- When no offer meets every requirement, 💡House shows up to 3 closest offers, each with what it misses, in plain
  words. With the grocery script's week 2 offers, if Greenleaf had no stock:
  - "Harvest Co-op: 7 of 8 items, no avocados. $55 delivered."
  - "Valley Organics: all 8 items, $63 delivered, $3 over your budget."
- Closeness: fewest missing items first, then the smallest amount over budget, then the lowest delivered total.
- Permanent rules are never relaxed on their own: while "organic" is a rule, Corner Fresh stays out. The buyer can
  still ask for it ("show non-organic too").
- Nothing is bought automatically. The buyer picks one (a tap, or the voice read-back) or changes the request.
  Picking one is a one-off: it does not change any rule. An over-budget pick reads the new total back before buying.

## Privacy and security

- Same sealed offers over hybrid post-quantum TLS; no new data leaves the buyer.
- Every purchase guard stays: rules, budget check at the moment of purchase, read-back, receipt.

## Depends on

The grocery selling agents (lane `cd/grocery-agents`) for item counts and delivered totals. The missing-item and
over-budget reasons are the same ones future feature #3 (learning loops, loop B) sends to losing sellers.

## Open questions for the user

1. How many closest offers to show (3 suggested)?
2. May a permanent rule be relaxed for one order if the buyer says "just this time"?
