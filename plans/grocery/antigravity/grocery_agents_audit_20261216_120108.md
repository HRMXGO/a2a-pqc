# First Codebase Audit: Grocery Selling Agents in the A2A SS Marketplace

- **Timestamp:** `2026-12-16 12:01:08 PST (-0800)`
- **Planner:** Antigravity (`Gemini 4 Neon (XHigh)`)
- **Repository:** `entire://aws-us-east-2.entire.io/et/a2a-pqc/a2a-pqc` (GitHub mirror `HRMXGO/a2a-pqc`)
- **Worktree:** `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents`
- **Branch:** `cd/grocery-agents`
- **Base commit:** `origin/main` @ `6195cca` (`Plans: future feature #2, full-duplex voice with a natural voice`)
- **Source brief:** `plans/grocery/BRIEF.md` (approved demo script, `2026-12-16`)

---

## 1. Repository Profile

| Item | Observed Value |
|---|---|
| **Checkout** | Worktree `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/grocery-agents` (`cd/grocery-agents`, base `6195cca`). Remote `origin` = `entire://aws-us-east-2.entire.io/et/a2a-pqc/a2a-pqc`. GitHub `HRMXGO/a2a-pqc` is a mirror (`GH_TOKEN=$(gh auth token --user HRMXGO)`). Other worktrees: main checkout `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC` (`main` @ `0831f32`), `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` (`cd/scrub-luxor-url` @ `6195cca`, clean), `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/chat-intent` (`cd/chat-intent` @ `2d6a80b`, clean), `/private/tmp/claude-501/.../wt-deploy` (`cd/deploy-demo4` @ `2ce0ad9`). Zero uncommitted file overlap with open lanes. |
| **Ownership** | **own** (user controls repository and merges). Public repository; sample data only; no personal emails (`tests/test_no_personal_email.py:40-49`) or live Luxor preview URLs/UUIDv7 IDs (`tests/test_luxor_deploy_guards.py:249-270`). |
| **Branches** | Integration / base branch: `origin/main` (`6195cca`). Lane branch: `cd/grocery-agents`. No separate production release branch; deployment to Luxor is a separate operator go (`deploy/luxor_deploy.sh`). |
| **Toolchain** | Python `3.14.3` (local macOS; Luxor sandbox uses Python `3.13`, `requirements.txt` pins `cognee[anthropic]==1.6.13`, `cryptography==50.0.2`, `aiohttp==3.14.5`, `google-genai==3.10.0`; `requirements-dev.txt` adds `pytest==9.2.0`, `pytest-cov==7.1.0`, `hypothesis==6.175.0`, `bandit==1.9.4`, `pip-audit==2.10.1`). Node.js `v25.9.0` (used by `tests/test_voice_js.py`, `tests/test_pins_page.py`, `tests/test_contract_teach_ui.py`). Shared virtualenv exists at `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC/.venv` (`.venv/` is gitignored in `.gitignore:3`; worktree can symlink `.venv` or invoke its `bin/python` directly). No frontend build toolchain (vanilla HTML/CSS/JS served by aiohttp). |
| **Commands** | From `README.md:229-236`:<br>- Full offline suite + coverage: `python -m pytest -q --cov=market --cov-report=term-missing --cov-fail-under=85` — **ran OK** (`656 passed, 1 skipped`, `95.19%` total coverage, every module `>= 90%`, `21.48s`; note initial bare run hit 1 pre-existing ephemeral-port flake in `tests/test_web.py:561`, re-run passed in `0.18s`).<br>- Live Cognee/Anthropic E2E (paid): `MARKET_LIVE_E2E=1 python -m pytest -q -rs tests/test_restart.py` — **not yet run** (paid live call; keeps its own go).<br>- Static security lint: `python -m bandit -r market -ll` — **ran OK** (0 findings).<br>- Dependency integrity: `python -m pip check` — **ran OK** (`No broken requirements found`).<br>- SCA check (documented 4-ID `orjson` exception): `python -m pip_audit --ignore-vuln PYSEC-2026-4403 --ignore-vuln PYSEC-2026-4404 --ignore-vuln PYSEC-2026-4405 --ignore-vuln PYSEC-2026-4406` — **ran OK** (`No known vulnerabilities found, 4 ignored`).<br>- Whitespace check: `git diff --check` — **not yet run** (no diffs yet).<br>- Local runtime: `python -m market init`, `load`, `load-contracts`, `load-build`, `serve` — **not yet run** (planning only). |
| **Gates** | Coverage gate: `>= 85%` (`--cov-fail-under=85` in `README.md:230`; baseline is `95.19%` total, every module `>= 90%`). Bandit `-ll`: 0 findings. `pip check`: clean. `pip-audit`: clean under exact 4-ID `orjson` exception. Error contract AST gate (`tests/test_errors.py:146-163`): every raised code must be in both `market/buyer.py:_ERROR_STATUS_MAP` and `tests/test_errors.py:INTENDED_STATUS`. Privacy/public-repo gates (`tests/test_no_personal_email.py`, `tests/test_luxor_deploy_guards.py:255`). No GitHub Actions CI workflows exist in `.github/`. |
| **Planning folder** | `plans/grocery/antigravity/` (per `plans/grocery/BRIEF.md:5`). Historical repo plans live in `plans/{antigravity,claude,codex,deploy,future}/`. |
| **Invariants** | - **Transport security:** TLS 1.3 only (`minimum_version = maximum_version = TLSv1_3`, `CERT_REQUIRED`, `check_hostname = True`, pinned per-role P-256 leaves, 48h expiry, 1h serve margin) on both buyer->broker and broker->seller hops (`market/wire.py:283-311`), hybrid PQC group observed via RFC 8446 ServerHello probe (`X25519MLKEM768` on OpenSSL 3.6.2, `market/wire.py:56,314-391`).<br>- **E2E application encryption:** Independent 256-bit directional AES-256-GCM keys per seller (`order` and `receipt`), 12-byte random nonces, per-epoch nonce & order replay guards, canonical JSON AAD (`market/wire.py:150-170,634-715`). Broker holds zero application keys.<br>- **Memory isolation & fail-closed:** `DLT_USE_JSON=simplejson` set before Cognee import (`market/__init__.py:11-12`); empty private `0600` `COGNEE_ENV_FILE` (`market/memory.py:254-269`); unsafe env override guard (`market/memory.py:279-290`); `GEMINI_API_KEY` read only from repo `.env`, never process env, stripped from buyer worker and Cognee (`market/intent.py:500-527`, `market/peers.py:1044,1221-1222`, `market/memory.py:325-326`); persisted cutoff file blocks all seller traffic (`M5`).<br>- **UI & branding:** Product is **A2A SS Marketplace***; buying agent is **💡House** on screen and **LightHouse** in speech/ARIA (`market/static/index.html:6,35-37`, `market/static/app.js:92-123`). Restrictive CSP (`default-src 'self'`), no `innerHTML`, no `localStorage`, no inline scripts/styles, no `/api/feedback` call from the page, read-only "What 💡House remembers" panel (chat and voice only, no preference forms).<br>- **Error safety:** No tracebacks, paths, secrets, or raw exception text in HTTP/CLI output (`tests/test_errors.py:286-408`). |
| **Live actions** | Live Cognee/Anthropic calls (`load`, `load-contracts`, `load-groceries`, `feedback`, `improve()`, `MARKET_LIVE_E2E=1`), live Gemini Decision 2 calls (`GEMINI_API_KEY`), and Luxor deployment (`deploy/luxor_deploy.sh`) each keep their own user go. |

---

## 2. Scope & Approved Decisions (`plans/grocery/BRIEF.md`)

All user product decisions are recorded in `plans/grocery/BRIEF.md:12-27`:
1. **Marketplace positioning:** A2A SS Marketplace ("where buying and selling agents trade securely, whether your business is open or closed." / "Your buying and selling agents work side by side: buy what you need, and earn from what you sell."). **💡House** is the buying agent.
2. **Four real A2A grocery store SELLING agents** (own Agent Card, verified TLS 1.3 + hybrid PQC probe, sealed AES-256-GCM envelope through keyless broker):
   - **Corner Fresh** (`conventional` only, `4.2 mi`, `$7` delivery)
   - **Greenleaf Market** (`conventional` and `organic`, `1.1 mi`, `$3` delivery)
   - **Harvest Co-op** (`organic` only, no avocados, `2.5 mi`, `$5` delivery)
   - **Valley Organics** (`organic` only, cheapest groceries, `9.8 mi`, `$14` delivery)
3. **Budget in USD, not credits:** `$60/week`, covering groceries + delivery. Delivery cost grows with distance and compounds into selection.
4. **Deterministic decision priority:** rules first (budget; organic once taught) -> list match (items supplied out of requested list) -> delivered total (groceries + delivery).
5. **Approved Week 1 -> Teach -> Week 2 demo replay:**
   - **Week 1:** `"Veggies and fruit for the week, under $60"` (7 items: `spinach`, `carrots`, `broccoli`, `tomatoes`, `apples`, `bananas`, `strawberries`). Corner Fresh 7/7 `$38+$7=$45` wins; Greenleaf conventional `$46+$3=$49`; Harvest `$52+$5=$57`; Valley `$44+$14=$58`.
   - **Teach & Pin:** Groceries arrive -> `"Wait, none of this is organic."` -> user teaches by chat or voice: `"From now on, my groceries need to be organic."` -> session note `"I noted: groceries must be organic."` -> click **Make this a permanent rule** -> `"Pinned."` Cognee keeps the user's own words via existing versioned-rule machinery (like `F1`/`F2`).
   - **Week 2 (new conversation):** `"Same list, plus avocados. Under $60."` -> 💡House greets/recalls `"I remember: organic produce, $60 budget."` -> Corner excluded (no organic); Valley 8/8 `$49+$14=$63` over budget; Harvest 7/8 (no avocados) `$50+$5=$55`; Greenleaf organic 8/8 `$52+$3=$55` wins.
6. **Dynamic stock & prices with fixed demo seed:** Stock and prices vary per run, with a fixed demo seed replaying the exact Week 1 and Week 2 outcomes above.
7. **Keep existing products & UX rules:** Captions (`Mint`, `Pine`, `Oak`) and contract review (`Cedar`, `Willow`) stay unchanged. Chat and voice only — no preference forms. Latest rule replaces old one, history kept, unless the user says it applies only this time.

---

## 3. Codebase Audit by Surface (Observed Facts)

### 3.1 Core Logic & Data (`market/buyer.py`, `market/contract_review.py`, `market/memory.py`, `data/`)

- **Provisioning registry (`market/buyer.py:20-72`):** `SELLER_REGISTRY` is an ordered dict of `Seller(company, service, deliverable_kind, tiers)`. Order fixes default loopback port offsets (`market/peers.py:62`: `SELLER_OFFSETS = {seller: offset for offset, seller in enumerate(SELLER_REGISTRY, start=1)}`). Currently 5 sellers (`mint`, `pine`, `oak`, `cedar`, `willow`) with 7 unique offer IDs (`M1`, `P2`, `P1`, `O1`, `C1`, `C2`, `W1`).
- **Product memory datasets (`market/buyer.py:11-15,86-132`, `market/memory.py:57-61,99,676-695`):**
  - Captions: `data/offers.txt` -> `caption_offers_v1` (`M1`, `P1`), `data/brief.txt` -> `harbor_rules_v1` (`B1`, versioned `F1 v1..v20`).
  - Contract review: `data/contracts.txt` -> `contract_offers_v1` (`C1`, `C2`, `W1`), `contract_rules_v1` (`B2`, versioned `F2 v1..v20`). Optional keys in `ready.json` (`_CONTRACT_KEYS` at `market/memory.py:99`).
  - Rule reasons (`market/memory.py:81-82,1217-1273`): `RULE_REASONS_SESSION = "harbor-rule-reasons"` stores buyer's exact words per `(rule, version, note)`. **Observed coupling:** `market/memory.py:1241` hardcodes `link["rule"] not in ("F1", "F2")`.
- **Binary product dispatch (`market/buyer.py`):** Every product-routing branch assumes only two products (`contract_review` vs `captions`):
  - `_product_of` (`763-764`), `_rank_matches` (`846-855,878-902`), `build_decision_timeline` (`1118-1126`), `_rule_job` (`1206-1224`), `_recall_for` (`1304-1311`), `purchase` (`1362-1364`), `feedback` (`1417-1422`), `pins_truth` (`1553-1556`), `MemoryAdapter.rule_state` (`market/memory.py:1524`).
- **Bulletin-vs-live price conflict check (`market/buyer.py:841-845`):** `_rank_matches` compares live Agent Card `credits` against Cognee's `bulletin[record_id]` and raises `conflicting_evidence` if they differ. For groceries with **varying stock and prices per run**, item prices cannot be frozen in Cognee's offer bulletin — instead, Cognee's grocery offer bulletin should record the **immutable store profile** (distance, delivery fee, supported quality modes) while live item stock & unit prices come from each store's live verified Agent Card.
- **Directory matching (`market/buyer.py:729-756`):** `_search_terms` strips fillers and applies `_SEARCH_ALIASES`; `_matches_query` checks `terms <= _search_terms(company + service + label + description + tags)`. Note line 752 special-cases `speakers`/`basic` mode filtering.

### 3.2 Interfaces: Wire, A2A Peers, Chat/Intent, Pins, Voice, Web API & UI

- **Wire protocol (`market/wire.py:28-34,474-623`):**
  - `TLS_LEAF_ROLES = ("broker", *VALID_SELLERS)` (`34`). `init_run_crypto` creates `buyer_keys.json`, `<seller>_keys.json` (mode `0600`), `<role>.key.pem`/`.cert.pem` (48h P-256 leaf), and `crypto_manifest.json` (`140-186`).
  - `_KIND_MODES`, `_ORDER_PAYLOAD`, `_RECEIPT_PAYLOAD` (`475-477`) map `webvtt` and `contract_review`. `make_order_body`/`validate_order_body` (`487-542`) and `make_receipt_body`/`validate_receipt_body` (`545-622`) enforce exact key sets and strict `int` `1..99` on `credits`. `_DECLINE_CODES` (`41-49`) has 5 codes (`price_mismatch`, `capability_unsupported`, `invalid_terms`, `duplicate_order`, `epoch_capacity`).
  - `MAX_WIRE_BYTES = 16 * 1024` (`32`). A grocery Agent Card with 8–12 items (~1.2 KiB) and a grocery sealed order/receipt (~1.5–2.5 KiB) fit comfortably inside `16 KiB`.
- **A2A Peers & Broker (`market/peers.py`):**
  - `_agent_card` (`142-172`) builds static A2A 1.0 Agent Cards. `_card_params` (`175-193`) checks exact equality `card != _agent_card(sid, broker_port, epoch)` and strict `int` on tier `credits`.
  - `handle_directory` (`467-476`) fetches live cards from all registered sellers via `asyncio.gather` and drops any seller where `card != registered[sid]`. `handle_card` (`478-487`) applies the same check.
  - `create_seller_app` (`196-360`) handles `/health`, `/.well-known/agent-card.json`, and `/a2a` (decrypts order, validates terms, renders deliverable, seals receipt).
  - `MarketplaceClient.discover` (`632-660`) validates cards and returns rows sorted by `credits`. `execute_order` (`662-821`) re-fetches the seller's live card, seals the order, sends A2A `SendMessage`, opens & verifies receipt terms and deliverable.
  - `run_tls_roles` (`824-836`) fails closed (`invalid_keys`) if `crypto_manifest.json["roles"] != list(TLS_LEAF_ROLES)`.
  - `PeerCluster` (`919-1040`) spawns all roles in `self._ports`, polls `_wait_healthy` **serially** (`1007-1008`), and stops processes **serially** (`1029-1040`).
  - `ALLOWED_WORKER_OPS` / `MUTATING_WORKER_OPS` (`1045-1053`) and `run_buyer_worker_loop` (`1073-1154`) forward `search`, `purchase`, `feedback`, `pins_truth`, etc. `tests/test_chat_worker_ops.py:81` asserts exact equality `MUTATING_WORKER_OPS == {"feedback", "note_permanent"}`.
- **Intent & Chat Session (`market/intent.py`, `market/chat_session.py`, `market/pins.py`):**
  - `DECISION_QUESTIONS` (`market/intent.py:82-148`) asks Gemini Decision 2 5 fixed multiple-choice questions (`product`, `caption_style`, `contract_depth`, `lasting`, `note_kind`). `tests/test_intent.py:410,412` enforces no `"write"` in instructions and no `"budget"` anywhere in `DECISION_QUESTIONS`.
  - `parse_budget` (`market/intent.py:237-307`) matches only `credits`/`cr` or bare numbers after max-words; `$5` is currently ignored (`tests/test_intent.py:75`), and `"under N"` subtracts `1` (`offset = -1`, `market/intent.py:258`, tested at `tests/test_intent.py:61` and `tests/test_chat_session_web.py:46-49`).
  - `parse_seller_filter` (`market/intent.py:312-357`) matches `SELLER_NAMES` plus optional suffix (`captions|contract review|legal review|legal`).
  - `FilterState` (`market/chat_session.py:152-235`) validates `product`, `style`, `depth`, `cap` (`1..99`), `exclude`, `lasting` and serializes to `FILTERS_PREFIX` (`<= 400` chars). `tests/test_pins_web.py:59-62` asserts exact dict keys on `reply["filters"]` for captions.
  - `compose_note` / `parse_note` (`market/chat_session.py:265-406`) round-trip fixed note wording; `rule_correction` (`455-467`) maps notes onto `F1`/`F2`.
  - `PinStore` / `reconcile` / `describe_pins` (`market/pins.py:237-277,327-372,390-420`) enforce `<= MAX_PINS` (12), rebuild rule pins from long-term memory, and greet new conversations (`I remember: ...`).
- **Voice (`market/voice.py`, `market/static/voice.js`):**
  - `VOICE_CAP_CREDITS = 10` (`market/voice.py:38`), `VoiceLedger` (`236-292`) stores `{session_id: int}` in `voice_spend.json` (`0600`).
  - `TIER_SPOKEN` and `TIER_WORDS` (`45-51`) cover `speakers`, `basic`, `scan`, `full`.
  - `say_number` (`63-69`) only supports `0..99`.
  - `spoken_reply` (`106-129`), `Binding` (`170-191`), `match_confirmation` (`200-222`), and `receipt` (`340-341`) hardcode `"credits"`.
- **Web API & Static UI (`market/web.py`, `market/static/index.html`, `market/static/app.js`, `market/static/style.css`):**
  - `MAX_API_BODY_BYTES = 4096` (`market/web.py:59`).
  - `handle_ask`, `handle_buy`, `handle_chat`, `handle_chat_resume`, `handle_chat_note`, `handle_chat_pins`, `handle_chat_unpin`, `handle_voice_challenge`, `handle_voice_confirm`, `handle_feedback`, `handle_restart_buyer` (`market/web.py:550-1181`).
  - `app.js` uses `credits(amount)` everywhere (`15,193,221,223,315,332,407,436,512,591,779,875,891,1041`), has binary `contract_review` vs `captions` display logic (`155-167,194-195,232-233,306,328-330,373,390-408,508-509,572-578,891-894,1024-1041,1254-1265`), and keeps "What 💡House remembers" strictly read-only (`tests/test_web.py:146-152`, `tests/test_contract_teach_ui.py:30-45`).

### 3.3 Runtime, CLI & Deploy Integrations (`market/__main__.py`, `deploy/`)

- **CLI (`market/__main__.py:46-282`):** Subcommands `load`, `load-contracts`, `ask`, `feedback`, `load-build`, `ask-build`, `check-config`, `init [--rotate-tls]`, `buy`, `peer`, `buyer-worker`, `serve`.
- **Luxor deploy scripts (`deploy/luxor_deploy.sh`, `deploy/luxor_remote.sh`, `deploy/luxor_verify_app.py`):**
  - `bootstrap-run` (`deploy/luxor_deploy.sh:238-259`) runs `check-config`, `init`, `load`, conditional `load-contracts`, `load-build`.
  - `run-state` (`deploy/luxor_remote.sh:108-137`) inspects `ready.json` and emits space-separated `k=v` status tokens.
  - `tests/test_luxor_deploy_guards.py:311,392,394,404` asserts exact substrings `"already holds a correction (F1 or F2)"` and adjacent `"contracts_available=1 contracts_attempted=1 contracts=1 contract_rules=1 corrected=0"` / `"contract_rules=2 corrected=1"`.
  - Deployment itself is a separate go (`plans/grocery/BRIEF.md:27`).

### 3.4 Quality, Tests & Existing Couplings

Full survey of all 42 test files (`tests/`) found exact tests coupled to the 2-product / 5-seller shape:
1. `tests/test_contract_market.py:65`: `set(SELLER_REGISTRY) - {"mint", "pine", "oak"} == CONTRACT_IDS`
2. `tests/test_t5_fixes.py:47,134,136`: hardcoded 6-role `ROLES` tuple
3. `tests/test_peers.py:375-376`: hardcoded 7-offer `discover()` list
4. `tests/test_luxor_contract.py:39` (`PORT_BLOCK = 8`), `tests/test_peers.py:566`, `tests/test_peers_review_t6.py:68,94,112`, `tests/test_restart.py:135` (`_free_port_block(4)` for full `PeerCluster`)
5. `tests/test_intent.py:75,114-116,148-159,337-346,384-388,402-408`: `$5` ignored, exact 5 `DECISION_QUESTIONS` keys, 2-product criteria
6. `tests/test_chat_web.py:200`: exact product clarification option list `["captions", "contract_review", "not_offered"]`
7. `tests/test_pins.py:50-57,63-83,329-337`: 2-product `_truth()`, binary `NOTE_HEADS` loop, `3 > len(PRODUCTS)` rule-pin test
8. `tests/test_pins_web.py:59-62`: exact `reply["filters"]` dict keys for captions
9. `tests/test_web.py:123`: exact `'placeholder="Workshop captions or contract review"' in html`
10. `tests/test_errors.py:30-124,146-163`: AST scan requiring every raised code in both `_ERROR_STATUS_MAP` and `INTENDED_STATUS`
11. `tests/test_web_t7_fixes.py:208-211,283-296`: exact `app.js` function-name splits (`showText("probe",`, `async function loadState()`, `async function search()`, `function showFailure(action, error)`, `function controls()`)
12. `tests/test_voice_js.py:32`: exact `# pass 16` assertion if `voice_loop.test.mjs` grows
13. Off-catalog sentinels (`"boba tea nearby"`, `"workshop catering"`, `"pizza"`) across 8 test files — must NEVER match grocery keywords/tags.

---

## 4. Performance & Latency Baseline (100x Mindset)

### 4.1 Measured Baselines (local macOS, Python 3.14.3, `6195cca`)

| Path | Current Measured Cost | What Bounds It |
|---|---|---|
| `keyword_slots + parse_budget + parse_seller_filter + plan_chat` (`n=200`) | median `0.020 ms`, p95 `0.024 ms` | In-process regex/dict CPU |
| `init_run_crypto` (6 roles: broker + 5 sellers) | `5.22 ms` | P-256 keygen + x509 sign (`O(roles)`) |
| `PeerCluster.start` (subprocess: broker + 5 sellers) | `180.88 ms` | **Serial** `_wait_healthy()` loop (`market/peers.py:1007-1008`) with `80 ms` sleep + new `ClientSession` per role; grows linearly to ~`320+ ms` with 10 processes unless parallelized |
| `PeerCluster.stop` (subprocess: broker + 5 sellers) | `187.02 ms` | **Serial** `terminate()` + `proc.wait()` (`market/peers.py:1029-1040`); grows linearly to ~`350+ ms` with 10 processes unless parallelized |
| In-process 5-seller cluster start + publish | `13.90 ms` | TLS 1.3 handshake + registration probe |
| `MarketplaceClient.discover` (5 sellers, `n=20`) | median `0.765 ms`, p95 `0.810 ms` | Parallel `asyncio.gather` over reused TLS 1.3 keep-alive sockets (`market/peers.py:472`) |
| `MarketplaceClient.execute_order` (2-hop TLS 1.3 + AES-256-GCM, `n=20`) | median `0.961 ms`, p95 `1.073 ms` | 2 loopback HTTPS requests (live card check + A2A order) + AES-256-GCM + TLS 1.3 |
| Live Cognee CHUNKS recall (README `247`) | `53.71 ms` median (1 multi-UUID call vs `85.38 ms` for 2 serial calls) | Cognee SQLite + FastEmbed MiniLM embedding + graph store I/O |
| `BuyerService.pins_truth` (`market/buyer.py:1553-1558`) | Serial per-product recall (`2` calls today -> `3` calls with groceries, ~`160 ms` live) | Serial `for product, recall in (...)` loop (`market/buyer.py:1553`) |
| `MemoryAdapter._recall_graph_evidence` (`market/memory.py:797-819`) | Serial per-dataset `GRAPH_COMPLETION` loop (`2` serial calls per recall) | Serial `for ds_id_str in dataset_labels:` loop |
| `PinStore.read` (12 pins, `README:132`) | `0.037 ms` median live / `0.063 ms` offline | Single local JSON file read |

### 4.2 100x Target & Reachable Improvements (Without Weakening Security)

- **100x mindset target:** Reduce latency on every touched path as far toward `100×` as physical I/O, TLS 1.3, and Cognee boundaries permit, and ensure adding 4 more A2A peers (6 -> 10 processes) causes **zero regression** (and net speedup!).
- **What bounds 100x:**
  - TLS 1.3 + AES-256-GCM + A2A verification on loopback (`~0.8–1.0 ms` floor; cannot skip TLS 1.3 or live pre-order card check without weakening security).
  - Live Cognee CHUNKS/GRAPH recall (`~50 ms` local embedding + SQLite/graph I/O) and Gemini Decision 2 network RTT (`~300–600 ms`).
- **Concrete speedups we can deliver in scope:**
  1. **Parallel `PeerCluster.start` health polling & parallel `PeerCluster.stop` teardown (`market/peers.py:1007-1040`):** Replace serial `_wait_healthy` with `asyncio.gather` (using `20 ms` initial poll backoff instead of fixed `80 ms`), and send `SIGTERM` to all peers before waiting in parallel. Expected factor: **`3×–6×` faster** startup/teardown even with 10 peers vs baseline 6 peers (keeping 10-peer startup faster than the old 6-peer baseline!).
  2. **Single-query multi-dataset `pins_truth` recall (`market/memory.py` / `market/buyer.py:1553-1558`):** Batch all loaded products' `rules_dataset_id` UUIDs into **one** scoped `sdk.recall(CHUNKS)` call instead of 3 serial calls (plus single `_read_reasons()` call instead of 3!). Expected factor: **`~2.5×–3×` faster** startup pin reconciliation on live Cognee (and `~3×` fewer SDK calls offline).
  3. **Concurrent `_recall_graph_evidence` (`market/memory.py:797-819`):** Run per-dataset `GRAPH_COMPLETION` recalls concurrently via `asyncio.gather` instead of serially. Expected factor: **`~1.6×–2×` faster** graph evidence recall.
  4. **Zero-extra-RPC grocery pricing via live Agent Cards:** Embedding each grocery store's live catalog in its Agent Card lets `/directory` fan out to all 9 sellers concurrently in a single ~`1.0 ms` round-trip instead of adding 4 separate A2A quote RPCs (avoids ~`4×` extra RTTs) and keeps deterministic grocery evaluation/scoring under `0.05 ms` (over **`1000×` faster** than an LLM scoring pass!).
  5. **Keep pinned-notes startup read at `<0.1 ms`** (`>500×` faster than Cognee recall), extending seamlessly to grocery rules (`I remember: organic produce, $60 budget.`).

---

## 5. Implicit Invariants Settled (Proven or Refuted)

| # | Implicit Invariant | Status | Proof / Counterexample |
|---|---|---|---|
| **I1** | `crypto_manifest.json["roles"]` must equal `list(TLS_LEAF_ROLES)` (`market/peers.py:834-835`). | **PROVEN** (code inspection: `market/wire.py:34,176-185`, `market/peers.py:824-836`; test: `tests/test_directory.py:24-40`). | Adding 4 grocery sellers grows `TLS_LEAF_ROLES` from 6 to 10; pre-existing runs must be replaced with a fresh `init` (same compatibility model as contract sellers in `README.md:77`). |
| **I2** | Test port allocations reserve enough contiguous ports for every role in `PeerCluster` (+ web port when served). | **REFUTED** (counterexample found & observed). | `tests/test_luxor_contract.py:39` hardcodes `PORT_BLOCK = 8` (11 needed for `serve` + 10 peers). `tests/test_peers.py:566`, `tests/test_peers_review_t6.py:68,94,112`, `tests/test_restart.py:135` allocate `_free_port_block(4)` for full `PeerCluster`. Furthermore, `tests/test_peers.py:51-73` allocates in the ephemeral range, producing an empirically observed `OSError: [Errno 48] address already in use` flake on baseline pytest run. **Fix in scope:** allocate `len(TLS_LEAF_ROLES)` (`+ 1` with web) from `20000..48000`. |
| **I3** | `PinStore.read()` allows at most **one rule pin per product** (`market/pins.py:11`). | **REFUTED** (empirical counterexample run on `6195cca`). | `market/pins.py:418` only checked `sum(1 for p in board.pins if p.rule) > len(PRODUCTS)`. Writing 2 `"captions"` rule pins (and 0 `"contract_review"`) to `pinned_notes.json` was **accepted** by `PinStore.read()` (empirically verified: returned `['captions', 'captions']`). Also, `tests/test_pins.py:329-337` tests 3 rule pins expecting rejection, which fails when `len(PRODUCTS) == 3`. **Fix in scope:** check duplicate products among rule pins (`len(rule_products) != len(set(rule_products))`) in `PinStore.read()` + property test. |
| **I4** | `say_number(value)` in `market/voice.py:63-69` handles any positive integer price. | **REFUTED** (empirical counterexample run on `6195cca`). | `say_number(100)` raises `StopIteration` because `100` is absent from `_TENS`. **Fix in scope:** extend `say_number` to handle `0..999` cleanly and raise `ValueError` outside range + property test. |
| **I5** | When Cognee is cut (`memory_cutoff.json` exists) or unseeded on `purchase`, zero traffic reaches broker or sellers (`M5`). | **PROVEN** (code inspection: `market/buyer.py:1284,1364,1379,1398`, `market/peers.py:1383-1384`; tests: `tests/test_t3_fixes.py:314-350`, `tests/test_contract_market.py:175-182`). | Must be preserved for grocery search, purchase, and feedback (add dedicated M5 test for groceries). |
| **I6** | Every raised reason code in `market/*.py` is mapped in `_ERROR_STATUS_MAP` and `tests/test_errors.py:INTENDED_STATUS`. | **PROVEN** (AST verification in `tests/test_errors.py:127-163`). | Any new reason code (or none if existing codes suffice) must stay in exact lockstep. |
| **I7** | Broker holds zero application keys and never sees order/receipt plaintext (`market/peers.py:368,386`, `market/wire.py:150-170`). | **PROVEN** (code inspection + tests `tests/test_wire.py:89-90`, `tests/test_peers.py:155-160`). | Grocery sellers get independent 256-bit `order`/`receipt` keys in `<sid>_keys.json` & `buyer_keys.json`; broker gets none and sees only ciphertext previews of grocery orders/receipts. |
| **I8** | Free-text buyer messages never enter Cognee's rules dataset; rule reasons are joined strictly by `(rule, version, note)` UUID (`market/buyer.py:96-106`, `market/memory.py:1230-1273`). | **PROVEN** (code inspection + `tests/test_rule_reasons.py:25-81`). | Extending `F3` must keep the exact `, from note <uuid>` suffix grammar and add `"F3"` to `market/memory.py:1241`. |
| **I9** | Voice spending cap (`VOICE_CAP_CREDITS = 10`) is per conversation and persisted in `voice_spend.json` (`0600`) (`market/voice.py:38,236-292`). | **PROVEN for credits; INSUFFICIENT for USD groceries.** | A `$45` or `$55` grocery order exceeds `10`. Must isolate USD voice cap (`VOICE_CAP_USD = 60` under `<session_id>:usd`) from credits cap (`VOICE_CAP_CREDITS = 10` under `<session_id>`) so existing credit tests and `voice_spend.json` shape remain 100% intact. |
| **I10** | Live Agent Cards cannot spoof broker route, seller ID, or static terms (`market/peers.py:175-193,425-487`). | **PROVEN for static sellers.** | For grocery sellers with varying live inventory, `_card_params` must strictly validate static identity/route/distance/delivery/qualities against `SELLER_REGISTRY` AND strict schema/bounds on dynamic `catalog`, while `handle_directory`/`handle_card` still require matching registered `epoch` over pinned TLS 1.3. |
| **I11** | `FilterState` JSON context fits within `400` chars (`market/chat_session.py:217`). | **PROVEN for 2 products; WATCH for grocery item lists.** | Adding an 8-item produce list (`["apples","avocados","bananas","broccoli","carrots","spinach","strawberries","tomatoes"]`) adds ~`115` bytes -> total JSON ~`260` bytes (`< 400`). Raising the context limit to `600` (or bounding grocery list to `<= 16` canonical slugs) guarantees `FilterState.to_context()` never silently fails `from_context`! |

---

## 6. Integration Points & Dependency Boundaries

- **No new external dependencies required** (`requirements.txt` and `requirements-dev.txt` stay untouched — `pip check` and `pip-audit` remain green).
- **New cohesive domain module:** `market/groceries.py` (mirroring `market/contract_review.py`!) owns grocery store definitions (`GROCERY_SELLERS`, distances, delivery fees, supported qualities), canonical produce catalog & item-list parser, deterministic stock/price generator (random per run by default, exact Week 1 & Week 2 replay under `seed="demo"`), basket pricing, deterministic grocery ranking (rules first -> list match -> delivered total), and receipt validation/rendering.
- **Boundary with Cognee (`market/memory.py`):** Two isolated grocery datasets (`grocery_offers_v1` for `G1..G4` store profiles, `grocery_rules_v1` for `B3` + versioned `F3 v1..v20`), loaded via `load-groceries` (`data/groceries.txt`), optional in `ready.json` (`_GROCERY_KEYS`), verified by CHUNKS + strict `graph_edge` per dataset.
- **Boundary with Gemini Decision 2 (`market/intent.py`):** Add `"groceries"` to `product` criteria and `"grocery_quality"` (`organic`, `conventional`, `not_mentioned`) to `DECISION_QUESTIONS`. Budget (`$60`, `under $60`) and shopping list items (`spinach, carrots, ...`, `"same list, plus avocados"`) are parsed **100% deterministically**, never by the model!

---

## 7. First-Degree Consequences (Direct Changes)

1. **`data/groceries.txt` (new):** Store bulletins `G1..G4` (distances, delivery fees, conventional/organic capabilities) + initial brief `B3 Harbor needs conventional or organic groceries within $60.` (or `any groceries within $60`).
2. **`market/groceries.py` (new):** Grocery domain model, 4 stores, canonical item catalog & deterministic item-list parser (handling `"veggies and fruit for the week"`, `"same list, plus avocados"`, explicit produce names, add/remove refinements), seeded stock/price generator (`demo` seed + variable per-run seed), grocery order/receipt validator & renderer, run-scoped grocery state (`grocery_stock.json` for seed/week & last list).
3. **`market/buyer.py`:** Register 4 grocery sellers (`corner`, `greenleaf`, `harvest`, `valley`) after `willow` in `SELLER_REGISTRY`; add `GROCERY_OFFERS_DATASET`, `GROCERY_RULES_DATASET`, `G1..G4`/`B3`/`F3` parsers & formatter, grocery evaluation & ranking (`rules first -> list match -> delivered total`), 3-product dispatch in `_product_of`, `_rank_matches`, `build_decision_timeline`, `_rule_job`, `_recall_for`, `search`, `purchase`, `feedback`, `pins_truth`.
4. **`market/wire.py`:** Extend `_KIND_MODES`, `_ORDER_PAYLOAD`, `_RECEIPT_PAYLOAD`, `_DECLINE_CODES` (add `"out_of_stock"`), `make_order_body`/`validate_order_body`, `make_receipt_body`/`validate_receipt_body` for `deliverable_kind == "groceries"` (strictly validating items, quality, unit prices, subtotal_usd, delivery_usd, total_usd, stock_week).
5. **`market/peers.py`:** Support live grocery Agent Card catalogs with strict `_card_params` & epoch-pinned `/directory` verification; fulfill grocery orders in `create_seller_app` (checking live stock, quality, item prices, delivery fee) and verify grocery receipts in `MarketplaceClient.execute_order`; pass grocery `items` through `narrowing_kwargs`/`purchase_kwargs`; parallelize `PeerCluster.start` & `PeerCluster.stop`.
6. **`market/memory.py`:** Add `load_groceries`, `recall_grocery_evidence`, `record_grocery_feedback`, `_GROCERY_KEYS` readiness validation, `"F3"` in `_read_reasons()`, batched multi-product recall helper for `pins_truth`, concurrent `_recall_graph_evidence`.
7. **`market/chat_session.py`, `market/intent.py`, `market/pins.py`:** Add `"groceries"` product, `grocery_quality` slot, USD budget parsing (`$60`, `under $60`, `$60/week`, `60 dollars`), deterministic shopping-list parsing + `"same list"` carry-over across new conversations, grocery note templates (`"Groceries must be organic."` -> `"I noted: groceries must be organic."`) & `parse_note` round-trip, `F3` `rule_correction`, grocery pin greeting (`"I remember: organic produce, $60 budget."`), fix `PinStore.read()` duplicate-product rule-pin check (I3).
8. **`market/voice.py`:** Add `VOICE_CAP_USD = 60`, grocery `TIER_SPOKEN`/`TIER_WORDS` (`conventional`, `organic`), USD spoken formatting (`say_dollars`, `say_amount`), fix `say_number` bounds (I4), grocery spoken replies & receipts.
9. **`market/web.py`, `market/__main__.py`:** Support `groceries` in `/api/ask`, `/api/buy`, `/api/chat`, `/api/chat/resume`, `/api/chat/note`, `/api/chat/pins`, `/api/chat/unpin`, `/api/voice/*`, `/api/feedback`; add CLI `load-groceries`, `feedback organic|any --cap 60`, `init --grocery-seed <seed>` (and `MARKET_GROCERY_SEED` env).
10. **`market/static/index.html`, `market/static/app.js`, `market/static/style.css`:** Add approved A2A SS Marketplace tagline copy, USD formatting (`$45`, `$38 + $7 delivery · 4.2 mi`), list-match badge (`7/7 items`, `8/8 items`, `7/8 — missing avocados`), itemized grocery receipt & `.txt` download, grocery memory sidebar labels (strictly read-only, CSP-safe, no `innerHTML`/`localStorage`).
11. **`deploy/luxor_deploy.sh`, `deploy/luxor_remote.sh`, `deploy/luxor_verify_app.py`:** Add conditional `load-groceries` in `bootstrap-run`, append `groceries_*` tokens in `run-state` (keeping existing adjacent tokens intact for guard tests!), recognize `F3` in `corrected` and `feedback` CLI verifier.
12. **Existing tests updated + comprehensive new grocery & property tests.**

---

## 8. Second-Degree Consequences

1. **Backward compatibility with existing runs:** Because `TLS_LEAF_ROLES` grows from 6 to 10 roles, an existing run initialized before this change fails closed on `run_tls_roles` (`invalid_keys`) and must be re-initialized on a fresh run name (same upgrade contract as when Cedar/Willow were added, `README.md:77`). Existing runs with only caption + contract memory still pass `read_readiness()` and `pins_truth()` because grocery memory in `ready.json` is optional (`not_loaded` returns unscored grocery cards and `{"brief": None, "effective": None}` to `PinKeeper`).
2. **Process & port footprint:** `serve` now spawns 10 peer processes (1 broker + 9 sellers) + 1 buyer worker = 12 processes on 11 loopback ports (`PORT` + `MARKET_BASE_PORT..+9`). Parallelizing `PeerCluster.start`/`stop` keeps startup and SIGTERM teardown well under existing test timeouts (`6s`–`15s`) and Luxor's 2-vCPU/4 GiB sandbox budget.
3. **48-hour TLS leaf rotation:** `init --rotate-tls` iterates `TLS_LEAF_ROLES` (`market/wire.py:205`) automatically, so all 10 leaves rotate atomically together.
4. **Security boundary on live stock/prices:** Allowing grocery Agent Cards to carry live stock/prices must never weaken `_card_params`, epoch pinning, or bulletin checks. Static store attributes (distance, delivery fee, supported quality modes, broker A2A URL) remain pinned in both `SELLER_REGISTRY` and Cognee `grocery_offers_v1`; live item prices are validated strictly and re-verified by the seller inside the sealed AES-256-GCM order.
5. **Currency & off-catalog isolation:** Parsing `$60` / `under $60` for USD budgets must not mis-apply dollars to credit-priced caption/contract orders (nor credits to USD grocery orders), and grocery item/produce keywords must never match existing off-catalog sentinels (`"boba tea nearby"`, `"workshop catering"`, `"pizza"`).
6. **Voice confirmation & safety:** Voice purchases for groceries keep all 5 server-side guards (exact read-back with seller + quality + dollar total, mic muted + echo rejection, 10s single-use challenge, `$60` per-conversation USD voice cap isolated from the 10-credit cap, server-verified receipt).
7. **Deployment:** Luxor deployment (`deploy/luxor_deploy.sh`) is NOT executed by this feature lane; deployment keeps its own explicit user go (`plans/grocery/BRIEF.md:27`).

---

## 9. Decision Check

All product, UX, store, pricing, ranking, memory, voice, seed, and scope decisions are already confirmed in `plans/grocery/BRIEF.md`. No blocking user decision questions remain; routine technical details (record IDs `G1..G4`/`B3`/`F3`, offer IDs `CF1`/`GL1`/`GL2`/`HC1`/`VO1`, per-currency voice cap isolation, parallel peer lifecycle) are inferred cleanly from existing code patterns (`market/contract_review.py`, `market/buyer.py`, `market/memory.py`). Proceeding to the V1 Implementation Plan.
