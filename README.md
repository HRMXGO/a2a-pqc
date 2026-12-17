# Caption Desk · Private Workshop A2A Caption Marketplace

**Track 7 — Open Innovation** · Built natively on **Entire** (`et/a2a-pqc/a2a-pqc`) with **Cognee 1.6.13** runtime graph memory, **A2A 1.0 JSON-RPC** persistent agents, and **two independent encryption layers**.

## Problem & Solution

**💡House** is the buying agent. Say **LightHouse** when using voice, for example “LightHouse, find captions with speaker names.” Screen readers and the page title also use LightHouse. The name on screen is independent of the stored records, dataset names and protocol identifiers, so existing conversations and rules still work.

A workshop producer commissions WebVTT captions from competing AI caption agents:

- **Mint** (`M1`, 2 credits): fast, basic WebVTT captions without speaker names (`Doors open.`).
- **Pine** (`P1`, 4 credits): speaker-labeled WebVTT captions (`Ana: Doors open.`).

Without persistent memory, a buyer repeatedly picks the cheapest offer and the producer loses time repairing unlabeled captions or re-explaining delivery rules. **Caption Desk** gives the buyer durable **Cognee** memory across restarts so one producer correction permanently changes future hiring decisions — while routing orders through a keyless TLS 1.3 relay so only the chosen seller can decrypt the job.

## Architecture

1. **Load-bearing Cognee memory (`market/memory.py`, `market/buyer.py`)**:
   - Two tiny synthetic sources in separate domain datasets:
     - `data/offers.txt` → `caption_offers_v1` (`M1`, `P1`)
     - `data/brief.txt` → `harbor_rules_v1` (`B1`, plus the versioned producer correction `F1 v1`, `v2`, ...)
   - One isolated build-decision dataset (`caption_build_v1`) loaded strictly from the fixed reviewed single-line excerpt `data/build_decision.txt`, never queried during seller selection.
   - Deterministic buyer evaluation joins per-dataset `SearchType.CHUNKS` records (never parsing generated prompts), requires real `graph_edge` evidence per domain on load/feedback, enforces an empty private `COGNEE_ENV_FILE` and effective-config verification, and fails closed on missing facts, conflicting IDs, provider drift, or disconnected memory (persisted cutoff file under `<run_dir>` checked before and after recall).
2. **Two independent encryption layers (`market/wire.py`, `market/peers.py`)**:
   - **Layer 1 (Transport):** Verified **TLS 1.3** (`minimum_version = maximum_version = TLSv1_3`, `CERT_REQUIRED`, pinned in-process P-256 leaf certs) on both buyer → broker and broker → seller hops, with a pure-Python RFC 8446 ServerHello group observer (observed `TLSv1.3 / TLS_AES_256_GCM_SHA384 / X25519MLKEM768` on macOS OpenSSL 3.6.2).
   - **Layer 2 (Application E2E):** Independent pre-provisioned 256-bit directional **AES-256-GCM** keys per seller (`order` and `receipt` directions), fresh 12-byte random nonces with per-epoch replay guards, and canonical JSON AAD bound to `{v, buyer, seller, epoch, order_id, direction, suite, extension}`. The relay holds **zero** application keys and sees only ciphertext previews.
   - **Scope & Trust Limit:** Single-operator demo on loopback peers with pre-provisioned per-seller symmetric keys; no post-quantum application KEM, third-party JWS signatures, or isolation against a compromised OS account.
3. **App-served one-page UI (`market/web.py`, `market/static/`)**:
   - Vanilla HTML, CSS, and JS served directly by aiohttp (no frontend toolchain, no external CDN, restrictive CSP, no `innerHTML` or `localStorage`).
   - Three columns: **Marketplace** (job + seller cards + Buy captions + Update workshop rule), **Decision timeline** (measured timings, **Connection** & **Sealed message** badges, cue preview + WebVTT download; the Connection badge's TLS versions come from the order's own connections, while each hop's key-exchange group comes from a separate verified handshake probe with the same `SSLContext` and is labelled as such), and **Memory** (sources, returned excerpts, clickable graph links).
   - Three large demo controls: **Restart 💡House** (replaces the isolated Cognee-owning child process with a verified new PID), **Cut Cognee** / **Restore Cognee** (reversible persisted disconnect proving refusal with zero seller traffic), and **Ask about our build** (fresh Cognee recall on `caption_build_v1`).

## Second Product: Contract Review (same marketplace)

Search **contract review** and 💡House finds two more seller agents on the same broker, directory, A2A, TLS 1.3 and sealed AES-256-GCM path. Only the sellers and what they deliver are new:

- **Cedar Contract Review**: `C1` Quick risk scan (3 credits), `C2` Full clause review (6 credits).
- **Willow Legal Review**: `W1` Full clause review (5 credits).

💡House sends `market/samples/sample_mutual_nda.txt` inside the sealed order. This is a fictional mutual NDA, sample data only, with deliberate problems: a 3-year auto-renewal with 180 days' notice, one-sided termination, uncapped one-way liability, a Delaware-only venue with a waiver, and more. The broker sees only ciphertext. The seller returns a review from `market/contract_review.py`: fixed rules, offline, no model calls, so it gives the same findings on stage every time. Each finding gives the clause, risk level, a plain-English reason, a suggested fix and the quoted text. The quick scan runs 4 checks. The full review runs 8 and adds a sign-or-negotiate summary. Because the rules are deterministic, 💡House reruns them on the contract it sent and rejects any review that differs. The page shows the findings as a table, with **Download review** (.txt).

**Contract memory lives in Cognee, with the same proof as captions.** `data/contracts.txt` holds the seller bulletin (`C1 Cedar offers quick contract review for 3 credits.`, `C2 Cedar offers full contract review for 6 credits.`, `W1 Willow offers full contract review for 5 credits.`) and 💡House's brief (`B2 Harbor needs a quick contract review within 6 credits.`). `python -m market load-contracts` adds them to a loaded run, once, in two more datasets: `contract_offers_v1` and `contract_rules_v1`, each with its own UUID. Before the run is marked ready, the records are read back as CHUNKS, the decision is computed, and each dataset must return a real graph edge. Every contract search and purchase recalls them live. Strict record formats sit beside the unchanged caption formats.

- **Before the correction**, B2 allows a quick review, so Cedar's quick scan (3 credits) wins.
- **The correction** (`F2 v1 Harbor requires a full contract review within 6 credits for B2, saved 2026-12-15T17:02:00Z, from note <id>.`) goes into Cognee when you teach 💡House in the chat or by voice and tap **Make this a permanent rule** (see **Chat with 💡House**). Operators can also write it with `python -m market feedback full --cap 6` or `/api/feedback` (`{"product": "contract_review", "mode": "full", "cap": 6}`); the page never calls `/api/feedback`. Willow's full review (5 credits) then wins, also after **Restart 💡House**. A later rule is stored as `F2 v2` and replaces it; see **Rule history** below.
- **Cut Cognee** refuses contract searches, purchases and corrections with no seller traffic. A run without contract memory lists the contract sellers but does not score them or let 💡House buy from them.

## Third Product: Grocery Delivery (same marketplace)

A2A SS Marketplace is **where buying and selling agents trade securely, whether your business is open or closed**. Your buying and selling agents work side by side: buy what you need, and earn from what you sell.

Ask in the chat, by voice, or via search for **groceries** (`Veggies and fruit for the week, under $60`) and 💡House discovers four fictional grocery store selling agents on the same broker, exact Agent Card verification, TLS 1.3 and sealed AES-256-GCM path:

| Store | Produce line | Distance | Delivery | Notes |
|---|---|---:|---:|---|
| **Corner Fresh** (`G1`) | Conventional | 4.2 mi | $7 | Neighborhood produce |
| **Greenleaf Market** (`G2`, `G3`) | Conventional and organic | 1.1 mi | $3 | Both lines on one store |
| **Harvest Co-op** (`G4`) | Organic | 2.5 mi | $5 | No avocados stocked |
| **Valley Organics** (`G5`) | Organic | 9.8 mi | $14 | Lowest item prices, highest delivery |

- **Decision order (deterministic, USD):** rules first (weekly dollar budget covering groceries + delivery; organic produce once taught) → **list match** (most requested items in stock) → **lowest delivered total** → **shortest distance**. Under the demo seed, Week 1 picks **Corner Fresh** (`7/7` items, `$38 + $7 = $45`). After teaching *"From now on, my groceries need to be organic."*, Week 2 (`Same list, plus avocados. Under $60.`) rejects Corner Fresh and Greenleaf conventional (`Not organic`), rejects Valley Organics (`Over budget: $63 > $60`), ranks Harvest Co-op behind on list match (`7/8 items: no avocados`, `$55`), and picks **Greenleaf Market** organic (`8/8` items, `$52 + $3 = $55`).
- **4-week static flyer & per-run seed:** each grocery seller's Agent Card publishes a deterministic 4-week flyer derived from `grocery_seed` in the run's write-once `crypto_manifest.json` (`python -m market init --grocery-seed demo` replays the demo script; otherwise `init` picks a random 16-hex seed so stock and prices vary per run). `week = delivered % 4 + 1`, tracked in `<run>/grocery_orders.json` (mode `0600`) and advanced only after a verified sealed receipt. Before sealing an order, the buyer worker re-checks the shown `week` and `total`, the seller re-prices from its own flyer, and the buyer verifies the returned receipt basket line for line.
- **Scoped directory:** to avoid regressing search latency as seller count grows from 5 to 9, `BuyerService` pre-matches candidate sellers statically from `SELLER_REGISTRY` and calls `GET /directory?sellers=…` so caption, contract and grocery searches fetch only their matching sellers' live cards (and unmatched queries make zero network calls).
- **Grocery memory (`F3`):** `data/groceries.txt` seeds `grocery_offers_v1` (`G1`–`G5`) and `grocery_rules_v1` (`B3 Harbor needs conventional or organic groceries within 60 dollars a week, delivery included.`) via `python -m market load-groceries`. Teaching *"From now on, my groceries need to be organic."* creates a session note, then **Make this a permanent rule** writes `F3 v1` with your words kept in `harbor-rule-reasons` and pins it so new conversations greet with `"I remember: organic produce, $60 budget."`. Unpinning writes `F3 v2` back to the brief while preserving history.
- **Buying by tap or by confirmed voice read-back:** grocery orders may be confirmed by tapping **Buy** or by voice. Voice uses the existing muted read-back (`"To confirm, say: buy Greenleaf, organic, fifty five dollars."`), refuses bare `"yes"` (`bare_yes`), re-checks the shown week and total before sealing, and is capped by the $60 grocery budget rule in USD; the 10-credit voice ledger (`voice_spend.json`) stays credits-only and untouched.
- **Store logos:** each grocery store ships an original, static `viewBox="0 0 48 48"` SVG mark under `market/static/logos/{corner,greenleaf,harvest,valley}.svg` (≤ 1.5 KB each, strict static primitive allowlist, served from `STATIC_ALLOWLIST` under the unchanged CSP `img-src 'self' data:`), shown in offer cards, Agent Card panels and receipts while caption and contract sellers keep letter initials.

### Rule history: the latest rule replaces the old one

The user's rule: the latest rule replaces the old one, and the history is kept. Each product has one correction record — `F1` for captions, `F2` for contract review, and `F3` for groceries — and every rule you save becomes its next version in Cognee:

```
F1 v1 Harbor requires speakers WebVTT within 5 credits for B1, saved 2026-12-15T17:02:00Z.
F1 v2 Harbor requires basic WebVTT within 4 credits for B1, replacing v1, saved 2026-12-15T17:05:30Z.
F2 v1 Harbor requires a full contract review within 6 credits for B2, saved 2026-12-15T17:02:00Z, from note 0b7c4a1e-2f3d-4e5f-8a9b-0c1d2e3f4a5b.
```

- **The latest version is the rule 💡House follows.** The brief (`B1`, `B2`, `B3`) stays the base, and its cap is the ceiling for every version. A version may choose either level: `speakers` or `basic` for captions, `full` or `scan` (written `quick`) for contract review, and `organic` or `any` for groceries.
- **The history stays in Cognee and is checked on every recall.** `ready.json` counts the brief plus every version (`expected_rule_count`, `contract_expected_rule_count`, `grocery_expected_rule_count`, 1 to 21). Recall must return exactly `v1` to `vN`, each naming the version it replaces, saved in time order and within the brief's cap; a missing, extra, conflicting or out-of-order version fails closed. A restarted buyer recalls the same history.
- **Saving the rule 💡House already follows is a no-op**: nothing is written (`mutated: false`). Going back to an earlier rule writes a new version; history is never rewritten.
- **The page shows the history** in **What 💡House remembers**, which is read-only: the rule 💡House follows, `Your correction v2 (replaced v1 from 17:02). History in Cognee: B2 · v1 17:02 · v2 17:05.`, and under **Rule history** every version, newest first, each with your own words when it was taught in the chat (see below). Times are shown in the browser's local time. There is no form: you change a rule only by teaching 💡House in the chat or by voice.
- **Limits**: 20 versions per product per run (`too_many_corrections`, HTTP 409, nothing written). Records written before versioning (`F1 Harbor requires speakers WebVTT within 5 credits for B1.`, no version or time) still read as `v1`, so an existing run continues with `v2`.
- **One-off requests are not rules.** "Just this time" requests are never stored in Cognee; that lives in the chat flow.

### Why each rule changed: the buyer's own words

Every version taught in the chat is linked to the note it came from, and shows why in the words you used, for example `Full clause review, up to 6 credits · “the quick scan skips the confidentiality clauses” (your words, 17:05)`. 💡House never writes a reason itself: a version saved another way (an operator's `feedback`, or **Unpin** going back to the brief) shows none.

- **In the record: only the note's id.** A version made with **Make this a permanent rule** ends with `, from note <Cognee note id>` (a UUID, checked by the strict record format). Free text never enters the rules dataset, so nothing you type can be parsed as a rule or reach Cognee's graph extraction.
- **Beside it in Cognee: your words.** Under the same memory lock, right after the version is written and verified, 💡House keeps one turn in the run's Cognee session `harbor-rule-reasons`: your message that made the note (the question), the note (the answer), and `{"rule", "version", "note", "said_at"}` (the context). `said_at` is the time Cognee stamped on your message.
- **Read without an LLM.** Every recall reads that session (session cache only, no graph search) when a version names a note, and shows the words only when the kept entry names the same note as the record. A missing, damaged or mismatched entry shows no words, and recall never fails because of it. If Cognee couldn't keep the words, the rule still stands, and the thread says "The rule is saved, but Cognee did not keep your words with this rule version."
- **Shown everywhere the rule is:** the confirmation in the thread ("Your words are kept with it: “…”."), **What 💡House remembers** (the rule, each version under **Rule history**, the pinned notes), and the pins under **What 💡House noted**. A pin keeps the words of the version it mirrors, or the note's own words, so a pin rebuilt from long-term memory at startup shows them too.
- **Checked live (run `chatmem`, 2026-12-16):** after the chat taught `uncapped liability is a deal-breaker, always get a full review`, real Cognee stored and recalled `F2 v3 … saved 2026-12-16T07:47:34Z, from note 4de6cf37-….`, and the recall returned those words with v3 only (v1 and v2, saved before the link existed, show none). In the browser, **What 💡House remembers** showed the rule, the four versions and the pin, with no console errors and no `/api/feedback` call from the page.
- **Tests:** `tests/test_rule_reasons.py` (the record format, the strict shapes, a lost or mismatched reason), `tests/test_chat_session_web.py` and `tests/test_contract_teach_ui.py` (the page teaches a contract rule in the chat, replaces it, restarts, and never posts a rule itself).

Captions are unchanged. A search with no matching service (for example "boba tea nearby") still lists no sellers. The new sellers need their own keys and TLS leaves, so a run made before this change must be replaced with a fresh `init`, `load` and `load-build`. To give an existing run contract memory, stop `serve`, run `python -m market load-contracts`, and start `serve` again.

## Chat with 💡House (natural-language requests)

Above the search box, the buyer can type a request in plain words, for example `I need captions with speaker names for my workshop, max 5 credits`. `POST /api/chat` (`market/intent.py`, `market/web.py`) reads it in three steps:

1. **What you asked for.** With a `GEMINI_API_KEY`, Google's **Gemini Decision 2** (`gemini-decision-2`, Decisions API `v1beta`) answers five fixed multiple-choice questions, and each answer comes with a confidence: product (captions, contract review, groceries, not offered here, no product named), caption style (basic, speaker names, not mentioned), contract depth (quick scan, full review, not mentioned), whether the request should last (lasting, just this time, not stated) and what kind of statement it is (a rule or a preference). Without a key, or when the call fails, fixed keyword rules answer the same questions offline.
2. **The budget and the sellers.** A deterministic number parser reads the budget (`max 5 credits`, `up to four credits`, `under 6 credits`, `≤ 5`). The model never reads numbers. Budgets are whole credits from 1 to 99; two different budgets or a fraction get a question instead. A deterministic name matcher reads sellers to leave out (`not Oak`, `skip Pine`, `never use Mint`) and to bring back (`Oak is fine again`), using only the names in the seller registry.
3. **Ask or search.** If an answer 💡House needs is below **0.7** confidence, 💡House asks one clarifying question with quick-reply buttons instead of guessing, and contacts no seller. Otherwise it runs the existing search with a fixed query for that product and style, plus the budget.

The reply shows which parser answered, its measured latency, how sure it was of each answer, and the words the budget came from. The decision timeline gets a **Read your message** step.

**What the model never does:** it never scores offers, never buys and never writes memory. Ranking stays the existing deterministic code (`_rank_matches` in `market/buyer.py`). A chat budget can only tighten the cap: 💡House uses the lower of your budget and the remembered rule (or the 6-credit contract brief), and **Buy** checks the same budget again on the server. `/api/ask` and `/api/buy` accept the same optional `budget` (an integer from 1 to 99) and `exclude` (a list of seller ids). An excluded seller's tiers keep their score but are marked **Excluded by you** and can't be bought. The model never writes long-term memory: only your click on **Make this a permanent rule** does (see below). The page has no rule form: you teach 💡House only in the chat or by voice.

**The Gemini key:** add `GEMINI_API_KEY=<Google AI Studio key>` to the repo `.env` (mode `0600`, never committed). `serve` reads it from that file only, never from the process environment. 💡House builds the client with that key, `vertexai=False`, the fixed base URL `https://generativelanguage.googleapis.com/`, a 4 s timeout and a single attempt with no retries, so environment overrides the SDK would otherwise honour (base URL, Vertex, record and replay) have no effect. The key travels only in the `x-goog-api-key` header of that request and is never logged. `GEMINI_API_KEY` and `GOOGLE_API_KEY` are removed from the buyer worker's environment and from the Cognee environment; the Trail #8 guard still rejects the unsafe overrides. If Google refuses the key (401, 403, 404 or an invalid key), 💡House uses keyword rules for the rest of the run and says so in one line, for example "Gemini Decision 2 isn't available for this API key, so 💡House used keyword rules." A timeout, rate limit or server error falls back for that message only. Logs record only the error code and exception class.

**Measured:** one approved live call (2026-12-15) read the example above as captions (0.994), speaker names (0.995), no contract depth (0.994) and, with the earlier yes-or-no remember question, don't remember (0.992). With the current questions (2026-12-16) it read the same message as captions (0.995), speaker names (0.995), lasting not stated (0.957) and a rule (0.959). The number parser read 5 credits. The call took 630.8 ms, including the first SDK import and client build. `serve` now builds the client at startup, so the first message no longer pays that one-time cost; warm latency has not been measured. Keyword rules answer in under 0.1 ms. The tests (`tests/test_intent.py`, `tests/test_chat_web.py`, `tests/test_chat_isolation.py`, and for session memory `tests/test_chat_session.py`, `tests/test_session_memory.py`, `tests/test_chat_session_web.py`, `tests/test_chat_worker_ops.py`) run offline. Session memory runs through Cognee's real session models and helpers over an in-memory session cache, and the intent tests use a mocked Decisions client plus the real SDK against an in-process mock transport that checks the URL, header and request body.

### Session memory and notes (Cognee)

Each chat conversation is a **Cognee session**, so you can refine a search over several messages and 💡House still has it after a page refresh or **Restart 💡House**.

- **The conversation id.** The server issues a random id signed with a private per-run key (`<run>/chat_session.key`, mode `0600`), for example `chat-<32 hex>-<32 hex>`. The page keeps it for the tab only (`sessionStorage`, never `localStorage`); a new tab starts a new conversation, and **New conversation** forgets it. The server accepts only ids it signed.
- **Refinements build on each other.** Every applied message stores the conversation's filters (product, style or depth, budget cap, excluded sellers, lasting or just this time) as one turn: `cognee.remember(QAEntry(...), dataset_name="harbor_chat_v1", session_id=..., self_improvement=False)`. The next message is read against the latest stored filters, recalled with `cognee.session.get_session` (no LLM call). A message without a product (`under 4 credits`, `not Oak`, `remember that`) keeps the conversation's product, style and budget. Naming a new value replaces it, exclusions add up until you bring a seller back, and switching product starts that product's filters fresh. Inside a conversation 💡House declines only when Gemini is at least 90% sure you asked for something it doesn't sell.
- **After a refresh or a restart** the page calls `POST /api/chat/resume`. The new buyer process reads the session back from Cognee's SQLite session cache (under the run's Cognee system directory) and reruns the search with the recalled filters.
- **Notes.** When you say something should last (`from now on…`, `always…`, `never…`, `remember that`) and Gemini is at least 75% sure, 💡House words a short note from fixed templates. Examples: a **Rule** like `Workshop captions must include speaker names, within 4 credits, never from Oak.`, or a **Preference** like `You prefer basic workshop captions without speaker names.` The model only classifies; it never writes the words. Notes are Cognee session context entries, stored with Cognee's own `apply_candidate_updates`. That enforces Cognee's 0.75 confidence gate and 280-character limit, and merges a repeated note into the existing one. The **What 💡House noted** panel lists them with **Helpful** and **Harmful** buttons, counted by Cognee's `apply_served_context_ratings`. A note rated harmful is no longer used and can't be made permanent (Cognee's `is_context_entry_usable` rule).
- **Make this a permanent rule** is the only path from the chat to long-term memory. The click rates the note helpful and copies it into its own small session. Then Cognee `improve(dataset="harbor_chat_v1", session_ids=[that session])` stores and distills only that confirmed note. A note that names a caption style or a review depth also becomes the next version of the correction the deterministic ranking reads: `F1` for captions (basic or speakers), `F2` for contracts (quick scan or full), never above the brief's cap (B1 or B2). The latest version replaces the earlier one and the history stays in Cognee (see **Rule history** above), so the thread says "Replaced your earlier rule: speaker names within 5 credits (v1). 💡House follows the latest version; the history stays in Cognee." The offers and rules datasets are never touched by distillation. A note already made permanent in the conversation is reported as such without a second `improve()`.
- **Contract preferences are taught the same way.** `uncapped liability is a deal-breaker, always get a full review` becomes the note `Contract reviews must be a full clause review.`, shown under **What 💡House noted** with its confirmation. **Make this a permanent rule** writes it as `F2 v1 Harbor requires a full contract review within 6 credits for B2, …` through the existing contract correction path. The keyword fallback also reads contract risks (liability, indemnity, warranty, governing law, non-compete) and review tiers named in full ("full review", "risk scan") as contract requests.
- **One-off requests are never kept.** `just this time, max 3 credits`, `only for this purchase …` (Decision 2: lasting = just this time) apply to that search only. 💡House stores them neither as the conversation's filters nor as a note or a rule, so the next message and a refresh build on the earlier lasting filters, and 💡House says so: "Just for this order: 💡House won't keep it in this conversation's memory, a note or a rule."
- **Confirmations in the thread.** Whenever 💡House stores something, it posts a line in the chat that names the layer, only after reading the write back from Cognee:
  - `💡House · Session memory`: "Saved to this conversation's session memory: speaker names, max 4 credits, not Oak."
  - `💡House · Note`: "New note: … (confidence 0.99)."
  - `💡House · Long-term memory`: "Made permanent: speaker names required within 4 credits, saved to 💡House's long-term memory as a caption rule (v1)."
  - `💡House · Pinned`: "Pinned: new conversations start with “…”."

  A failed write is said plainly in the thread instead ("💡House couldn't save this to the conversation's session memory: …"), and the search results still show.
- **Cognee settings.** `configure_cognee_env` now sets `CACHING=true`, `CACHE_BACKEND=sqlite` and `AUTO_FEEDBACK=false`, and keeps `IMPROVE_AUTO_ENABLED=false`: Cognee never analyses turns with its own LLM and never bridges sessions into the graph on its own. The existing recalls (chunks, and graph completion with `only_context=True`) write no session turns; the live cache held only chat turns. Gemini keys are still removed from the Cognee environment.
- **Measured live (run `chatmem`, 2026-12-16):**
  - **First message:** 4.7 s, a cold first Cognee session write.
  - **Refinements:** 0.4 s each, including the session read, Gemini, the search, the session write and the note.
  - **Restart, then resume:** the new buyer process recalled the filters and the note in 166 ms.
  - **Rating:** 5 ms.
  - **Make this a permanent rule:** 32.8 s with a new F1 write, 19.4 s when F1 already existed. `improve()` completed: the session Q&A was persisted and distilled into 1 document. The ranking then used speaker names within 4 credits.
  - **Gemini readings:** `under 4 credits please, and not Oak` as no product named (0.99); `boba tea under 4 credits` as not offered here (0.99).
  - **Contract teaching (2026-12-16):** Gemini read `uncapped liability is a deal-breaker, always get a full review` as a contract review (0.81), a full review (0.985), lasting (0.98) and a rule (0.90). In the chat the note was kept at 0.98 and the search moved from Cedar's quick scan to Willow's full review. **Make this a permanent rule** wrote F2 v1, distilled the note and pinned it in 32.6 s. **Unpin** wrote F2 v2 back at the brief in 6.0 s. `just this time, a quick scan of the NDA is fine` applied to that search only and left the pins unchanged.

### Pinned notes: what every new conversation starts from

Every permanent note is also **pinned**: a fast copy that a new conversation reads first, like an injected context. Reading long-term memory back would need a Cognee search, so the pins live in one small local file instead: `<run>/pinned_notes.json` (mode `0600`, written atomically, refused if anyone else can read it). Reading it is one JSON read: no LLM call and no graph search.

- **A new conversation starts from the pins.** The page calls `POST /api/chat/pins` and 💡House greets with them: "I remember: speaker names, max 4 credits; a full clause review for contracts." They are listed first under **What 💡House noted** as **Pinned rule** or **Pinned preference**, each with **Unpin**. A conversation that hasn't asked for a product yet starts from that product's pins ("Starting from your pinned notes. …"), and the timeline shows the step "Read pinned notes". What the message says still wins, and a conversation's own filters win over pins for the same product.
- **Long-term memory stays the source of truth.** A note is pinned only after its long-term write was confirmed: the correction (F1/F2) for a rule, Cognee's distillation for the rest. A rule pin mirrors the latest correction for its product, so there is at most one per product, and only a newer rule replaces it. A preference that would contradict it isn't pinned, and the thread says why.
- **The latest wins, with history.** A newer pin replaces older pins that decide the same filter (style or depth, budget); exclusions add up. The replaced pin moves to the pin history ("Unpinned your earlier rule “…”: the newer one replaces it, and it moves to the pin history."). **Unpin** and a **Harmful** rating also move a pin to history. Unpinning a rule writes the next correction version back at the brief, for example "Your contract rule is back to the brief: a quick risk scan within 6 credits (v2); the history stays in Cognee." The model never pins or unpins: only these clicks do.
- **Checked at startup and after rule changes.** When the server starts, and after an operator saves a rule (`/api/feedback` or `python -m market feedback`), the pins are checked against long-term memory: each product's brief and latest correction (recalled without the graph), and each pinned note in the Cognee session `improve()` distilled it from (still confirmed, never rated harmful). On any mismatch the pins are rebuilt from long-term memory, and the change goes to the history. Until the check passes, no pin is applied and the chat says why. Cognee has no way to forget one distilled note, so an unpinned note stays in the graph's history; the pins file records the unpin and the check never re-pins it.
- **One-off requests never pin**, because they never make a note.
- **Measured.** Offline, 12 pins read in a median 0.063 ms. Live (run `chatmem`, 2026-12-16): the server read the pins in a median 0.037 ms (max 0.096 ms over 20 reads), and `POST /api/chat/pins` took a median 0.3 ms round trip. For comparison, the same run's Cognee rule recall took 56–70 ms and a conversation's session recall 1.5 ms. On a fresh start the check rebuilt the existing F1 rule as a pin, and a later restart left the agreeing pins unchanged.
- **Tests:** `tests/test_pins.py` (the note grammar round trip, replacement, the check, the file), `tests/test_pins_web.py` (the API flows) and `tests/test_pins_page.py` (the page in Node: pin, greeting, applied filters, unpin).

The lighthouse avatar follows the conversation: `app.js` sends a `harbor-state` page event that `lighthouse.js` passes to its `setState`. Voice listening and speaking, and chat thinking and telling, each move the lighthouse.

### Talk to 💡House (voice)

**Talk to 💡House** turns the chat into a spoken conversation, for both captions and contract reviews. It uses only the browser's own Web Speech APIs: `SpeechRecognition` to listen and `speechSynthesis` to speak. There are no new keys, no external scripts, and the CSP is unchanged; `static/voice.js` is served from the same origin. In Chrome, speech recognition is processed by Google, and the page says so in one line under the chat. Browsers without speech recognition (Firefox, for example) show a note and keep the typed chat.

- **Turn-taking.** 💡House listens and shows the live transcript in the chat box, then sends the message after 1.3 s of quiet. It answers in the thread and speaks one or two sentences, for example "I found two sellers. Pine fits best at four credits. Should I buy it?", then listens again. Speaking over 💡House interrupts it. An echo filter drops 💡House's own words picked up by the mic. Saying "stop listening" ends voice mode. The mic state shows Listening, Thinking, 💡House is speaking, or Mic muted.
- **What 💡House speaks.** 💡House reads out its clarifying questions and short forms of every memory confirmation (session memory, note, long-term memory, pinned), including those from button clicks. In a new conversation it starts with the pins: "I'm listening. I remember: …". Making a rule permanent still needs the on-screen click, and 💡House says so.
- **Buying by voice**, with every guard enforced by the server (`market/voice.py`, `POST /api/voice/challenge` and `POST /api/voice/confirm`); the page only relays the transcript:
  1. **Exact read-back.** After a yes, 💡House says "To confirm, say: buy Pine, speaker names, four credits." The server issues a one-time challenge bound to the conversation id, the offer, its seller, tier and price, all taken from its own ranking. The confirmation must name that seller, tier and price (numbers as digits or words) and nothing that contradicts them. A bare "yes", another seller, another price or another tier buys nothing, and so does a "no".
  2. **💡House cannot confirm itself.** The mic is off while 💡House reads a purchase back and for 0.9 s after. The server also rejects any transcript that repeats 💡House's prompt ("to confirm", "say").
  3. **Ten seconds, once.** A challenge expires 10 s after it was issued and is spent by its first attempt, whatever the outcome. A new read-back cancels the previous one. On expiry, 💡House asks again (twice at most).
  4. **A voice spending cap** of 10 credits per conversation, kept in `<run>/voice_spend.json` (mode `0600`, refused if anyone else can read it). Above it, 💡House asks for a tap on Buy. Taps don't count against it.
  5. **A receipt**, spoken and written: "Bought Pine, 4 credits."

  The purchase itself is the existing one: Cognee memory rules, the budget, the sealed A2A order, the seller price check, and the bulletin check, which refuses a live price change. A voice purchase also passes the confirmed seller, tier and price to `BuyerService.purchase(expect=...)`, which buys nothing if the re-ranked offer differs. A failed purchase gives the reserved credits back. Tapping **Buy** works as before. A turn that names no seller while 💡House waits for a confirmation goes to the chat instead: you changed your mind.
- **Measured live (run `chatmem`, 2026-12-16).** These checks used Orca's browser, with the real page and server and only the speech input and output stubbed:
  - "yes" to "Should I buy it?" brought the read-back in 2.7 s. During it the mic was off, so the confirmation phrase couldn't be heard until after the tail.
  - The spoken phrase bought Pine for 4 credits in 1.8 s, and the receipt appeared.
  - A confirmation sent after 10 s was refused as expired, and 💡House asked again.
  - A third 4-credit purchase (8 credits already spent) got "Tap Buy to confirm".
  - "stop listening" turned voice off.
  - No console errors, and the layout holds at 390 px.
- **Tests:**
  - `tests/test_voice.py` covers the phrase matcher, the challenges, the ledger and the spoken replies.
  - `tests/test_voice_web.py` exercises each guard end to end: wrong seller, wrong price, wrong tier, bare yes, echo, expired, reused, foreign conversation, cap exceeded, price changed, refused purchase, and the happy path.
  - `tests/test_voice_js.py` runs `tests/js/voice_loop.test.mjs` under Node. These turn-taking tests use mocked `SpeechRecognition`, `speechSynthesis` and timers, and are skipped when Node is missing.

**Dependency:** `google-genai==3.10.0` (the Decisions API needs SDK 3.2 or later). Every google-genai 3.x requires `tenacity<9.2.0`, so installing it moves tenacity from 9.2.1 to 9.1.4. cognee needs `tenacity>=9.0.0` and dlt `>=8.0.2`, so `pip check` stays clean.

## Entire Build Decision Story (M4)

- **Decision checkpoint:** `01M9XVCCJDESHFF8V6NTQWWMRK` (Trail #12, commit `cc12135`, files `README.md`, `market/__init__.py`, `market/memory.py`, `tests/test_orjson_advisory.py`). Its own session transcript holds the whole story.
- **What happened:** to keep orjson (four unpatched advisories, PYSEC-2026-4403..4406) out of the runtime, we set `DLT_USE_JSON=simplejson` in `market/__init__.py` before any cognee or dlt import. A `python -X importtime` check of the app path still showed orjson loaded, through dlt's filesystem destination and `fastapi.responses`, and blocking the module outright made `import cognee` fail. We kept the switch, which moves dlt's own JSON parsing and serializing to simplejson. We changed the test to assert that dlt never loads its orjson backend rather than that orjson is absent. We documented the accepted advisories under "Dependency advisories".
- **The same line is loaded into Cognee:** `data/build_decision.txt` is ingested by `python -m market load-build` and recalled by **Ask about our build** / `python -m market ask-build`.
- **Inspect remotely:**
  ```bash
  entire checkpoint explain 01M9XVCCJDESHFF8V6NTQWWMRK --full --repo et/a2a-pqc/a2a-pqc
  ```
- **Earlier citation, replaced:** until the final review round this section cited the P2 checkpoints `01M9XPYBVCY5ZFYDPGT8AR18EP` (commit `e19bd69`) and `01M9XPZNB47866NTK3HW3EGTJF`. Their attached transcripts are other concurrent sessions, so they did not show the decision they were cited for (Trail #1 review I3, Trail #8–#10 review I3).

## Setup (Local macOS Python 3.14 / Luxor Linux Python 3.13)

Create an ignored local `.env` (mode `0600`, never committed) containing only the coordinator provider settings:

```bash
LLM_PROVIDER=anthropic
LLM_MODEL=anthropic/claude-opus-5-5
LLM_API_KEY=<owner-managed-anthropic-key>
EMBEDDING_PROVIDER=fastembed
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
EMBEDDING_DIMENSIONS=384
```

Optional, for **Chat with 💡House**: add `GEMINI_API_KEY=<Google AI Studio key>` to the same file. Without it the chat reads messages with keyword rules.

Install into a private virtualenv (`umask 077`):

```bash
umask 077
/opt/homebrew/opt/python@3.14/bin/python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pip check
python -m market --json check-config
```

## Running the Demo Locally

Stop `serve` before running one-time CLI setup commands (`init`, `load`, `load-build`) so a single process owns Cognee:

```bash
export MARKET_RUN=practice
python -m market init --grocery-seed demo   # omit --grocery-seed for varied stock and prices
python -m market load
python -m market load-contracts
python -m market load-groceries
python -m market load-build
python -m market ask
python -m market serve
```

**TLS leaf lifetime:** `init` issues short-lived TLS leaves that expire **48 h after `init`** or after the last rotation (`--rotate-tls` prints the new `not_valid_after`). `serve` refuses to start when any leaf has less than 1 h left (`tls_leaf_expiring` / `tls_leaf_expired`), and a peer never serves an expired leaf. To renew, stop `serve` and run `python -m market init --rotate-tls`. This replaces only the three TLS leaves, each with a fresh P-256 key, and keeps the AES-256-GCM key bundles, the run and its Cognee memory. Then start `serve` again: running peers keep the old pinned leaves in memory.

Open `http://127.0.0.1:8000` (exposed mode `HOST=0.0.0.0` requires `MARKET_DEMO_PASSWORD` for HTTP Basic Auth; only `GET /health` is unauthenticated and returns `{"status": "ok", "app": "caption-market", ...}`; the page reads the persisted Cognee cutoff from the authenticated `GET /api/state` on load, so a reload never inverts the memory toggle).

Type a request into **Chat with 💡House**, for example `I need captions with speaker names for my workshop, max 5 credits`, or search the directory yourself below it. Then refine it in the same conversation (`under 4 credits please, and not Oak`) and say what should last (`From now on always speaker names, up to 4 credits, never Oak`). Reload the page or click **Restart 💡House**: the conversation comes back from Cognee session memory. Rate the note under **What 💡House noted**, or click **Make this a permanent rule**: it is pinned, **New conversation** greets you with it, and **What 💡House remembers** (read-only) shows the rule, its version history and your pins, each with your own words. Teach a contract preference the same way (`uncapped liability is a deal-breaker, always get a full review`), then change your mind (`from now on a quick risk scan is enough for contracts, max 5 credits`): the newer rule replaces it and the history keeps both, each with its words. Try a one-off (`just this time, a quick scan is fine`): it is never kept. There is no preferences form: you teach 💡House only in the chat or by voice. Click **Talk to 💡House** to have the same conversation by voice (Chrome, Edge or Safari), and say "yes", then the phrase 💡House reads back, to buy.

CLI commands share the same buyer logic (`0` = selected/ok, `1` = error, `2` = refused `no_eligible_seller` or argparse usage):
- `python -m market ask` — live Cognee recall, returned source IDs & ranking
- `python -m market buy --launch-peers` — live Cognee recall + encrypted A2A order + validated WebVTT
- `python -m market feedback speakers --cap 5` — for operators: store the next version of the caption rule (`F1 vN`) in `harbor_rules_v1`; `basic` also works, `full` or `scan` store the contract review rule (`F2 vN`) in `contract_rules_v1`, and `organic` or `any` store the grocery rule (`F3 vN`) in `grocery_rules_v1`. Such a version names no note, so it shows no reason; the page never calls `/api/feedback`
- `python -m market ask-build` — recall the reviewed build decision checkpoint from `caption_build_v1`

## Verified Test, Security & Performance Evidence

```bash
python -m pytest -q --cov=market --cov-report=term-missing --cov-fail-under=85
python -m coverage json -o .market-state/coverage.json
MARKET_LIVE_E2E=1 python -m pytest -q -rs tests/test_restart.py
python -m bandit -r market -ll
python -m pip_audit --ignore-vuln PYSEC-2026-4403 --ignore-vuln PYSEC-2026-4404 --ignore-vuln PYSEC-2026-4405 --ignore-vuln PYSEC-2026-4406  # documented SCA exception: see Dependency advisories
python -m pip check
git diff --check
```

`tests/test_restart.py` makes paid live Cognee and Anthropic calls, so it is skipped unless `MARKET_LIVE_E2E=1` is set: a bare `pytest -q` stays offline. The live proof counts only when that command prints `1 passed`; `1 skipped` means the variable was not set and nothing was proved.

- **Offline + multi-process loopback suite:** **733 passed, 1 skipped** (`tests/test_restart.py` gated by `MARKET_LIVE_E2E=1`, 28.0 s), **95.27% total statement coverage** (every module `>= 91%`, `market/groceries.py` `100%`), **0 Bandit findings** (10,712 LOC), **`pip check` clean**, **`pip-audit` clean under documented 4-ID SCA exception**, **`git diff --check` clean**, **`DLT_USE_JSON=simplejson` verified** (`0` `dlt.common.json._orjson` imports, `1` `dlt.common.json._simplejson` import), **Node page harness verified** (`tests/test_pins_page.py`, `tests/test_contract_teach_ui.py`, `tests/test_grocery_page.py`, `tests/test_voice_js.py`), and **Luxor deployment contract & guards verified** (`tests/test_luxor_contract.py`, `tests/test_web_t7_fixes.py`, `tests/test_luxor_deploy_guards.py`).
- **Live M1–M5 integration (`tests/test_restart.py`):** **1 passed** against live Anthropic Opus 5.5 + FastEmbed MiniLM 384d + Cognee 1.6.13 across 5 separate OS PIDs (`load` `54984` → `ask1` `55183` → `buy1` `55218` → `buy2` `55299` → `ask_build` `55494`), seeds deleted after load, 3 distinct dataset UUIDs, **12 real `graph_edge` links**, verified Mint → feedback → Pine switch, verified `01M9XPYBVCY5ZFYDPGT8AR18EP` recall, and M5 missing-store ablation refusing with **0 relay requests**.
- **Live browser walkthrough (`p2lprobe`, `http://127.0.0.1:8010`):** Verified Mint buy, real graph-link click, live F1 write, **Restart 💡House** changing OS PID (`56453 → 56930`), Pine buy (`Ana: Doors open.`) with both encryption badges, **Cut Cognee** refusal with zero seller contact, **Restore Cognee**, **Ask about our build** (`01M9XPYBVCY5ZFYDPGT8AR18EP`), desktop & `390×844` mobile layouts, **0 console/CSP errors**.
- **SCA disclosure (`pip-audit`):** 4 open advisories on transitive `orjson==3.13.0` (`PYSEC-2026-4403..4406`, latest on PyPI, pulled by `dlt` under `cognee==1.6.13`; unused by `market/`). They are a documented SCA exception accepted for the 2026-12-15 demo, and the scan above ignores only these four IDs. See [Dependency advisories](#dependency-advisories).
- **Measured same-operation latencies:**
  - Encrypted 2-hop TLS 1.3 + AES-256-GCM + A2A + VTT order (`n = 20`): fresh server `5.626 ms` (p95 `6.723 ms`) → persistent reused `0.844 ms` (p95 `0.966 ms`, **`6.67×`**; one-time startup `3.196 ms`); reconnect `2.179 ms` → reuse `0.844 ms` (**`2.58×`**).
  - Live Cognee CHUNKS recall on ready store (`n = 3`): 2 serial per-UUID calls `85.38 ms` median → 1 scoped multi-UUID call `53.71 ms` median (**`1.59×`**).
  - Scoped live directory (`tests/bench_directory.py`, 9 sellers provisioned, `n = 400` after 30 warm-ups): unscoped 9 cards `1.211 ms` p50 (`1.327 ms` p95) → scoped `captions` (3 cards) `0.545 ms` p50 (`0.591 ms` p95, **`1.29×`** vs 5-card baseline `0.702 ms`, **`2.22×`** vs unscoped 9), `contract review` (2 cards) `0.450 ms` p50 (`0.494 ms` p95, **`1.56×`** vs baseline, **`2.69×`** vs unscoped 9), `groceries` (4 cards) `0.772 ms` p50 (`0.831 ms` p95, **`1.57×`** vs unscoped 9); unmatched search registry pre-match `1.891 µs` (**`371×`** vs `0.702 ms`).
  - Grocery pure computation: 5-offer 4-week flyer build cold `138.17 µs` → `lru_cache` hit `0.344 µs` (**`401.6×`**); 8-item basket `quote()` `1.699 µs`; 5-offer `_rank_groceries()` `17.40 µs`.
  - **10-role peer cluster (`PeerCluster`, broker + 9 sellers):** start time `0.193, 0.192, 0.192 s` (median **`0.192 s`** vs `0.180 s` for 6 roles); `52.4 MB` max RSS per peer (`~524 MB` total across 10 processes, inside Luxor's `4096 MB` sandbox).

## Dependency advisories

**Advisories:** `orjson==3.13.0` has four open advisories: `PYSEC-2026-4403`, `PYSEC-2026-4404`, `PYSEC-2026-4405` and `PYSEC-2026-4406`. It is not a direct dependency. `cognee==1.6.13` resolves `dlt==1.30.0` (cognee allows `dlt>=1.9.0,<1.31`), and dlt requires `orjson<4` (`>=3.11` on Python 3.14). See the [Trail of Bits write-up](https://blog.trailofbits.com/2026/12/10/unpatched-critical-vulnerabilities-in-orjson/). It describes code execution when orjson serializes untrusted data, and key-cache collisions in `orjson.loads` that can rewrite parsed objects.

**No upstream fix:** No patched orjson release exists. 3.13.0 is the latest on PyPI, and releases back to at least 3.10.6 are affected, so downgrading does not help. `pip-audit` will keep listing these advisories, because dlt needs orjson installed.

**SCA exception (accepted 2026-12-15 for the demo):** The owner's ruling on the Trail #12 review, relayed by the coordinator, verbatim: "Fix all 14 now (Recommended)". That ruling includes recording the risk acceptance. The four advisories are therefore a documented SCA exception for the 2026-12-15 demo, on three grounds: there is no upstream fix (above), the mitigation is `DLT_USE_JSON=simplejson` (below), and the app is not exposed (below). The exception is explicit, not silent. The scan names exactly these four IDs, so any other finding still fails it:

```bash
python -m pip_audit --ignore-vuln PYSEC-2026-4403 --ignore-vuln PYSEC-2026-4404 --ignore-vuln PYSEC-2026-4405 --ignore-vuln PYSEC-2026-4406
```

A plain `python -m pip_audit` still lists the four advisories and exits non-zero. That is expected. The exception covers the demo only; decide again before any later use. Still open for P8: run this scan on Luxor's Python 3.13.

**Why the app is not exposed:** These bugs need orjson to parse or serialize attacker-controlled data. No path in this app does that.
- `market/` never imports orjson. All untrusted JSON uses the standard library `json`: the A2A wire (`wire.py`, which also rejects duplicate keys), peer responses (`peers.py`), web request bodies and `ready.json`.
- dlt is the only cognee dependency that would run orjson on data, and the app switches dlt to `simplejson` (below).
- The app passes Cognee only grammar-checked single sentences, which never reach a dlt pipeline. It never runs a dlt filesystem destination, never serves Cognee's FastAPI app (`ORJSONResponse`), and never parses RDF or JSON-LD (rdflib's optional orjson paths).
- The orjson module is still imported when `import cognee` runs: dlt's filesystem destination imports it unconditionally, and `fastapi.responses` imports it for `ORJSONResponse`. Importing it runs no parser. It cannot be blocked: without it, `import cognee` fails.

**The switch we set:** `market/__init__.py` sets `DLT_USE_JSON=simplejson` in `os.environ` before any `market` module can import cognee or dlt. `configure_cognee_env` sets it again just before `import cognee`. The app sets the value itself and overrides any inherited one, so dlt picks `dlt.common.json._simplejson` and never loads `dlt.common.json._orjson`. The Trail #8 environment guard accepts this key and still rejects storage, endpoint and isolation overrides (`DB_*`, `VECTOR_DB_*`, `GRAPH_DATABASE_*`, `LLM_ENDPOINT`, `SSLKEYLOGFILE`, …).

**How to verify:**

```bash
# Expect 0: dlt's orjson backend is never imported on the app's memory path.
APP_STATE_DIR="$(mktemp -d)" LLM_API_KEY=unused python -X importtime -c \
  "from market.memory import MemoryAdapter, resolve_run_paths; MemoryAdapter(resolve_run_paths('verify'))._get_sdk()" \
  2>&1 | grep -c 'dlt.common.json._orjson'
# Expect 1: the same probe loads dlt's simplejson backend. A probe that crashes before
# "import cognee" (missing key, unsafe env) prints 0 here, so both checks must pass.
APP_STATE_DIR="$(mktemp -d)" LLM_API_KEY=unused python -X importtime -c \
  "from market.memory import MemoryAdapter, resolve_run_paths; MemoryAdapter(resolve_run_paths('verify'))._get_sdk()" \
  2>&1 | grep -c 'dlt.common.json._simplejson'
# Control without the app (dlt defaults to orjson): expect 1.
env -u DLT_USE_JSON python -X importtime -c 'import cognee' 2>&1 | grep -c 'dlt.common.json._orjson'
python -m pytest -q tests/test_orjson_advisory.py
```

**Rescan trigger:** When an orjson release that dlt accepts fixes these advisories, upgrade it, rerun `pip-audit` without the four `--ignore-vuln` flags, and keep the switch. `requirements.txt` does not pin dlt, and the switch relies on dlt internals (the `DLT_USE_JSON` key and the `dlt.common.json._simplejson` module). Whenever the resolved dlt version changes, rerun `tests/test_orjson_advisory.py` and the checks above.

## Deployment (Luxor Sandbox)

Cloud deployment to Luxor (`deploy/` and `plans/deploy/`) is owned by **LUXTR**; see [plans/deploy/luxor_runbook.md](plans/deploy/luxor_runbook.md) for the live sandbox interface and verification steps.

**Start-up and recovery signals:**
- **Exception class on stderr:** a failed `python -m market serve` (or any CLI command) prints only `internal_error` on stdout. It writes `internal_error (<ExceptionClass>)` to stderr, which is the supervisor log, with no message text or paths.
- **Peers follow `serve`:** peers started by `serve` exit within about 0.5 s if `serve` dies (SIGKILL or OOM), so a supervisor restart can bind the same ports. If the log still shows `port_busy` or `peer_exited` in a loop, read the log first (`cmd_start` truncates it), then run `deploy/luxor_deploy.sh restart`.
- **Worker time limits:** a `feedback` request may take up to 240 s before the buyer worker is recycled. That covers its recall, write, verified recall and per-dataset graph recalls. Read requests keep the 125 s limit.

**Expiry deadline on Luxor:** the hosted demo stops passing TLS verification 48 h after `deploy/luxor_deploy.sh run python -m market init`. Before that deadline (and before judging), rotate in place: `deploy/luxor_deploy.sh stop`, `deploy/luxor_deploy.sh run python -m market init --rotate-tls`, `deploy/luxor_deploy.sh restart`. Do not delete `crypto/` or switch to a new run name: the run name also scopes the Cognee memory.
