# #4 Delivery time (ETA): sellers quote it, 💡House says it on the receipt

Status: design only, 2026-12-16. Nothing here is built. Requested by the user for the grocery demo, which ends a voice
purchase with:

> 💡House: "Done. Bought from Greenleaf, $55. ETA, tomorrow by 10:30 am. PST"

and: "whatever is missing add it to the next features list."

## Today

- The receipt, spoken and written, names the seller and the price only: "Bought Pine, 4 credits."
  (`market/voice.py`).
- Seller offers carry a price, and in the grocery script a distance and a delivery cost (Corner Fresh 4.2 mi $7,
  Greenleaf Market 1.1 mi $3, Harvest Co-op 2.5 mi $5, Valley Organics 9.8 mi $14). No offer carries a delivery time.

## Design

- Each grocery selling agent quotes a delivery window with its offer, next to the delivery cost, for example
  "tomorrow, 8:30 to 10:30 am".
- 💡House adds it to the spoken and written receipt: "Done. Bought from Greenleaf, $55. ETA: tomorrow by 10:30 am PST."
  Times are shown in the buyer's time zone, with the zone.
- The window is recorded with the order. If it changes between the read-back and the purchase, 💡House says so before
  buying, the same way a live price change is refused today.

## Privacy and security

- The window travels in the same sealed envelope over hybrid post-quantum TLS; the broker still sees ciphertext only.
- No address or other buyer data is needed to quote a window in the demo; sample data only.
- No purchase guard changes.

## Depends on

The grocery selling agents (lane `cd/grocery-agents`).

## Open questions for the user

1. Should the buyer be able to require a delivery time ("by Saturday morning"), as a rule like the budget?
2. Should the ETA count in the ranking (for example, between two equal delivered totals), or only be shown?
