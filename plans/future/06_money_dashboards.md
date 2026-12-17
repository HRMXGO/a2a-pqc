# #6 Money dashboards: marketplace earnings and our operating costs

Status: design only, 2026-12-16. Nothing here is built. Requested by the user: dashboards for expense and earnings
management, covering what moves through the marketplace and what it costs us to run it.

## Today

- **Prices.** Caption and contract offers are priced in credits, a whole number from 1 to 99, checked on the order and
  on the receipt (`market/wire.py:603`, `market/wire.py:697`). Groceries are priced in dollars: subtotal plus the
  store's delivery fee (`market/groceries.py:201`, delivery $7, $3, $5 and $14 at `market/groceries.py:46`). Credits
  are demo units with no exchange rate to dollars.
- **Buying.** `/api/buy` (`market/web.py:603`) calls `BuyerService.purchase` (`market/buyer.py:1842`), which sends one
  sealed order (`market/peers.py:781`, a new `order_id` at `market/peers.py:822`). The seller re-prices it and answers
  with a sealed receipt, `ok` or `declined` (`market/peers.py:338`). The receipt the buyer sees is one line, "Bought
  Pine, 4 credits." (`market/voice.py:376`).
- **What is kept.** No order ledger. The only stored order data is `grocery_orders.json`: a delivered count and the last
  item list, no prices, no seller (`market/memory.py:489`). Each seller counts `orders_ok`, `orders_declined` and
  `orders_rejected` in memory and shows them on its `/health` (`market/peers.py:263`, `market/peers.py:309`); the broker
  counts requests per seller (`market/peers.py:459`). All of these reset when a process restarts.
- **Marketplace fee.** None. No commission, fee or take rate exists in the code: the seller keeps the whole price, and
  the broker forwards ciphertext without touching money.
- **Our costs.** Luxor: event credits only, read by hand with `luxor billing balance` and `luxor sandbox cost`
  (`plans/deploy/luxor_runbook.md:23`, `:492`, `:510`); the CLI shows balance and usage, not a list of grants. Anthropic:
  Cognee's LLM is `anthropic/claude-opus-5-5` (`market/memory.py:74`) and bills that key, not Luxor. Gemini: one
  Decision 2 call per chat turn (`market/intent.py:54`). Neither call records tokens or cost. One-off costs (benchmark
  runs, test runs) are not recorded anywhere.

## Design

### 1. Record each order once, numbers only

The web process appends one line per order attempt to `<run>/orders.jsonl`, mode 0600, after the receipt is verified:
time, `order_id`, product, seller id, offer id, tier, amount and unit (credits or USD), for groceries subtotal and
delivery, status (`ok`, `declined` with its code, `refused` before any seller contact), and a hashed chat session id
when there is one. No item list beyond counts, no contract text, no captions, no buyer words.

### 2. Marketplace earnings view

- Per seller and per store: orders won, declined, total sold; over time by day and by demo week.
- Buyer side: total spent per product, budget used against the stated cap.
- Fee line: shown as "0 (no marketplace fee)" until the user decides on one (open question 1). If a fee is added, it
  is computed from the ledger at read time, so the rate can change without rewriting history.
- Credits and dollars stay in separate columns; nothing converts credits to dollars unless the user sets a rate.

### 3. Operating costs view

- A `<run>/costs.jsonl` written only by operator commands, never by the app: a Luxor reading (balance, spent, paid,
  read from `luxor billing balance` on request), Anthropic and Gemini usage, and manual one-off entries ("benchmark
  run, $0.40").
- Model spend: count calls and, where the response reports it, input and output tokens, times a price table the
  operator fills in. Where usage is not reported, the line says "calls only, cost unknown" rather than estimating.
- Luxor credits: shows balance and spend over time as readings; grants are entered by hand because the CLI does not
  list them.

### 4. Net view

Marketplace fee income (zero today) minus operating costs, per day and per run. Gross sales are shown next to it but
labeled as sellers' money, not ours. With no fee, the net is our costs, and the view says so.

## Privacy and security

- Sample data only: demo sellers, demo prices, demo seed. No real payments.
- No secrets on a dashboard: no API keys, Luxor tokens, demo password or key files; cost readings store numbers only.
- Who sees what: earnings are visible behind the existing demo login (`market/web.py:465`); operating costs are
  operator-only, not on the buyer page. Sellers see only their own rows.
- Read-only: a dashboard never writes memory, never calls Cognee `improve()` and never places or retries an order.
  Only the buyer's click writes memory (`market/memory.py:334`), and that rule does not change.
- Both files follow the existing private-file checks (owner, mode 0600, size cap) used for `grocery_orders.json`
  (`market/memory.py:444`), and a retention period (open question 4).

## Overlap with #1 (sentiment tracking)

#1 adds `<run>/sentiment.jsonl` with hashed session ids and ties `/api/buy` to the chat session id. This design should
reuse that same hashed id and the same file rules, so a frustrated turn can be joined to the order it ended in. Build
order: whichever lands first defines the session-id hash; the other reuses it.

## Depends on

The grocery selling agents (lane `cd/grocery-agents`, merged) for dollar orders, and #1 for the session id on
`/api/buy`.

## Open questions for the user

1. Should the marketplace take a fee? If so, a percentage of the price, a flat fee per order, or neither for the demo?
2. Should credits have a dollar value on the dashboard, or stay a separate unit?
3. Who sees operating costs: only you, or also the coordinator and workers?
4. Retention for `orders.jsonl` and `costs.jsonl` (30 days, like the proposal for `sentiment.jsonl`?).
5. Should Luxor and model usage be read automatically on a schedule, or only when an operator runs a command?
6. Should sellers get their own earnings page, or is one operator dashboard enough for now?
