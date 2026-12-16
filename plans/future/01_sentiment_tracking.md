# #1 Sentiment and frustration tracking

Status: design only, 2026-12-15. Nothing here is built. Requested by the user:

> How can we track user sentiment in logs from the conversations to understand when a customer or service provider
> is happy or frustrated with the agent behavior, memory, outcome, etc.?

## Goal

Know, per run and over time, when buyers or sellers are happy or frustrated, and with what: the agent's behavior,
its memory, the outcome, the price, a seller, or speed. Use it to find what to fix, and (carefully) to adjust how much
💡House trusts a session note.

Non-goals: storing what people said in logs; changing a permanent rule automatically; scoring people.

## Depends on

The chat branch (`cd/chat-intent`): the chat box with Gemini Decision 2, session memory and notes, pinned notes and the
note ratings. On `main` today there is no chat turn to analyse.

## What exists already

| Signal | Where | State |
|---|---|---|
| 👍/👎 on notes (`helpful_count`, `harmful_count`) | `market/chat_session.py` (chat branch) | Built; a 👎 removes a pin |
| Cognee turn analysis: `previous_answer_rating` (1–5, only when the message clearly judges the last answer) and `served_context_ratings` (did the served context help) | `cognee/infrastructure/session/feedback_models.py`, `session_turn.py` | Available in the installed Cognee; **off** in our app: the chat branch sets `AUTO_FEEDBACK=false` (`market/memory.py`) because it adds one Claude call per turn |
| Cognee agent traces (`session_agent_trace.py`) | Cognee | Not used |

## Design

### 1. Classify each turn in the existing Decision 2 call

💡House already makes one Gemini Decision 2 call per chat turn (`market/intent.py`). Add questions to that same call, so
there is no extra round trip:

| Key | Type | Meaning |
|---|---|---|
| `sentiment` | choice: `very_negative`, `negative`, `neutral`, `positive`, `very_positive` | How the person feels in this message |
| `target` | choice: `agent_behavior`, `memory`, `outcome`, `price`, `seller`, `speed`, `none` | What the feeling is about; `memory` covers "you forgot" and "you remembered wrong" |
| `frustration` | choice: `yes`, `no` | Repeats, "I already told you", corrections, giving up |

Each answer carries Decision 2's confidence; below the existing 0.7 threshold the event records `unknown`. Expected
cost: a few extra input tokens per turn (output is free), and the call stays in the 120–200 ms range measured today.
The exact question schema follows the `decisions.create` API as installed (`google-genai`); confirm it in the SDK
before building.

### 2. Behavioral signals that need no model

Computed in code from what the app already knows:

- the same request repeated within a conversation;
- a note rated 👎, or unpinned;
- a permanent rule replaced within a few minutes of being saved (rule history);
- a guarded voice purchase confirmation that failed (wrong seller, price, expired);
- a purchase refused (memory cut, over budget);
- search with no purchase before the conversation ends (abandonment);
- time from first message to purchase.

### 3. One structured event per turn, no words

Append one JSON line per turn to `<run>/sentiment.jsonl`, mode 0600, written by the web process only:

```json
{"ts": "...", "run": "demo4", "session": "<sha256 of session_id, truncated>", "turn": 3, "role": "buyer",
 "product": "contract_review", "sentiment": "negative", "target": "memory", "frustration": "yes",
 "confidence": 0.91, "signals": ["repeated_request"], "outcome": "no_purchase", "latency_ms": 184}
```

Never log the message text, names or note contents. The words stay in Cognee session memory, which has its own
retention (`session_ttl_seconds`). Set a retention for `sentiment.jsonl` too (proposed: 30 days, pruned at startup).

### 4. Sellers (service providers)

Seller agents are software today, so their side is operational and logged as `role: "seller"` events without a model:
A2A errors, price-check mismatches, refused or expired orders, delivery retries, and how often each seller wins or
loses. If human providers ever chat, their messages go through the same Decision 2 questions with `role: "seller"`.

### 5. Read it

- A small read-only panel or CLI (`python -m market sentiment --run demo4`): sentiment by target over time, top
  frustration signals, per seller.
- The view that matters most: frustration with `memory` right after a rule change or a restart, which points at a
  recall or pinning bug.

### 6. Feed it back, carefully

- A negative turn that used a session note lowers that note's confidence, through Cognee's own
  `served_context_ratings` mechanism (or our `harmful_count`), so it stops being served below the gate.
- Never delete or replace a permanent rule automatically; at most, 💡House asks: "You seemed unhappy with
  full review for NDAs. Should I change that rule?"

## Privacy and security

- Scores and categories only; no text, no seller or buyer names beyond the seller id already public on Agent Cards.
- Hashed session ids; file mode 0600; refused when group- or world-readable, like `pinned_notes.json`.
- The Gemini key stays out of the Cognee environment, as today.
- The public repo and Entire transcripts must never contain real user messages.

## Tests to plan

- Decision 2 answers mocked: each sentiment and target, low confidence becomes `unknown`.
- Each behavioral signal from a scripted conversation.
- The log line has no free text (schema test), file mode 0600, retention pruning.
- A negative rating on a turn lowers the served note's confidence and never touches F1/F2.

## Open questions for the user

1. Show sentiment to the buyer ("You seem frustrated, want me to…?"), or keep it operator-only?
2. Retention period for `sentiment.jsonl`.
3. Turn on Cognee's own `AUTO_FEEDBACK` analysis too (one Claude call per turn), or rely on Decision 2 only?
