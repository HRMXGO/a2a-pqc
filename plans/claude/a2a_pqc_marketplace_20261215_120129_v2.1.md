# A2A PQC Marketplace with memory: implementation plan v2.1 (claude, canonical)

- Plan v2.1, 2026-12-15 12:01 PST (America/Los_Angeles). Replaces v2 (`a2a_pqc_marketplace_20261215_114819_v2.md`).
  Round-1 scores of v2: antigravity 8.45 (`plans/antigravity/score_claude_v2_0_20261215_115835.md`) and codex 8.00
  (`plans/codex/score_claude_v2_0_20261215_115646.md`). Every deduction is answered in §21.
- Repo/worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC`, branch `A2A_PQC`, base `7fb75b8`; main checkout
  `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC` (`main`). Own repository, Entire-native, no remote yet.
- Evidence: audits pass 1 `…_platform_audit_20261215_113659.md`, pass 2 `…_crypto_audit_20261215_113951.md`, pass 3
  `…_memory_audit_20261215_114223.md`; second audit `…_second_audit_20261215_114733.md` (SA1–SA16); the round-1
  verification in §21 (R1–R14). All under `plans/claude/`.
- [USER] = the user's decision; everything else is the planner's **proposal**. Planning only until the cross-scoring
  selects a plan.
- **Coordinator update (12:02, binding), folded in as R15:**
  - hard finish 16:10 PST, demo 16:30;
  - build window about 12:40–15:30;
  - UI: our own small web page served by the app;
  - deployment target: a Luxor cloud sandbox that LUXTR is setting up. `deploy/` and `plans/deploy/` are LUXTR's
    folders, and this plan never writes there.

## 0. The user's words and the binding brief
- "I want to contemplate the posibility of buildign a A2A marketplace with double layer of encryption."
- "make sure we use entire instead of github and cognee."
- [USER] Binding: "Agentic AI Hackathon 2.0: Official Problem Statement". All five Mandatory Requirements are hard
  constraints. **Hard finish 16:10 PST** (demo 16:30). One implementer, build window about 12:40–15:30. Sample data
  only, `.env` never committed, no Docker.
- [USER, coordinator] UI: our own small web page served by the app. Deployment: a Luxor cloud sandbox run by LUXTR.

## 1. Summary and goals
A local, working **agent-to-agent marketplace**. Buyer agents for two tenants hire third-party seller agents over
A2A 1.0, through a broker, with **two encryption layers**. **Cognee memory is the marketplace's catalogue and
reputation.** A buyer gets every candidate, price, incident and rating from `cognee.recall`, then a small
deterministic policy decides. It learns from each deal and from its own security refusals, so after a restart it
hires differently.

Goals
- G1 Meet all five Mandatory Requirements (pass 1 §2).
- G2 Double encryption (proposal):
  - **Layer 1, transport:** TLS 1.3 with key exchange **`X25519MLKEM768` enforced on every hop**. The `serve`
    process runs with `OPENSSL_CONF=config/openssl_pq.cnf` (`MinProtocol = TLSv1.3`, `Groups = X25519MLKEM768`).
    Measured on Python 3.14: a classical-only client (`openssl s_client -groups X25519`) is refused with
    `NO_SUITABLE_KEY_SHARE`, and a default client negotiates `X25519MLKEM768` (R6).
  - **Layer 2, end-to-end:** each message runs a hybrid KEM (ephemeral X25519 + ML-KEM-768), then HKDF-SHA256 and
    AES-256-GCM. It is signed with Ed25519 + ML-DSA-65, opaque to the broker, and each reply is bound to its request.
  - **PQC is in scope**, for three reasons: it adds no new dependency (`cryptography` already ships ML-KEM and
    ML-DSA); it measured under 0.3 ms per message; and layer 1 enforcement is one config file.
- G3 **Track 3, Multi-Agent Teams With Shared Memory** (proposal). One Cognee store is shared by three agents: the
  registrar writes the market, and buyers `acme` and `globex` read the market and keep their own ledgers. Every
  reader is isolated by tenant (R3).
- G4 Buildable in ~150 min, with a cut line (§18).
- G5 Performance:
  - crypto plus transport ≈ 1 ms per message;
  - the hire decision makes **no LLM call**: three parallel chunk recalls plus a pure function;
  - numbers are measured under identical startup conditions (§12).

Non-goals
- Payments, real vendors, accounts, a front-end framework (the UI is one static page), Docker, GitHub.
- Deployment scripts: LUXTR owns `deploy/` and `plans/deploy/`. This plan delivers the deploy contract in §11.
- JWS card signatures, MLS, key rotation or revocation, multi-host deployment.
- LLMs inside the sellers.

## 2. User-facing behaviour and acceptance criteria
Commands run as `.venv/bin/python -m a2apqc <command>` from the repo root, on Homebrew Python 3.14.

| Id | Behaviour | Acceptance check |
|---|---|---|
| AC1 | `init` creates `state/tls/ca.pem`, a combined `state/tls/server.pem`, and every agent's keys in `state/keys/<id>.json` (mode 0600) | files exist; nothing under `state/` appears in `git status` |
| AC2 | `load` remembers `data/market_listings.md` → `market_listings` and `data/incident_note.md` → `incident_log`, seeds `deals_acme` and `deals_globex`, loads `data/checkpoint_*.md` → `build_decisions`, and always passes `self_improvement=False` | one "Loaded" line per source (M1) |
| AC3 | `ask "<q>" --tenant <t> [--datasets …]` calls `recall` with the default routing and prints each answer with its `dataset_name`. Allowed datasets: `market_listings`, `incident_log`, `build_decisions`, `deals_<t>`. Any other dataset is refused with exit 4. An empty store gives the load hint and exit 2 | the success check: load, quit, new terminal, ask, and the answer names `INC-4471` (M2, M3); `--tenant globex --datasets deals_acme` is refused |
| AC4 | `serve` re-executes itself with `OPENSSL_CONF` set, then starts the broker on `https://127.0.0.1:$A2APQC_PORT_BASE` (default 9443) and sellers on +1..+3. A busy port fails fast. All three sellers register | `probe-tls` prints `X25519MLKEM768` for the broker and one seller, **and** `probe-tls --classical` shows a handshake failure |
| AC5 | `buy "<task>" --tenant acme` runs the hire end to end (detail in §7 buyer) | the broker log shows only metadata |
| AC6 | `--rate N --comment "…"` writes `OUTCOME …` to `deals_<tenant>` with `self_improvement=False`, then runs `improve(dataset=deals_<tenant>)` | the next `buy` evidence shows the line |
| AC7 | **Fresh-start demo** (`scripts/demo.sh`): see the four steps below this table | M3, M5 and isolation, deterministic given the recalled evidence |
| AC8 | Refusals, each with a reason and never a crash: an unknown seller id; a card without `urn:a2apqc:e2e:v1` (then the next ranked candidate); a changed key for a pinned id; tampered, replayed, skewed, misaddressed, swapped or unsolicited replies; a broker body that is not a valid envelope, in either direction | tests (§16) |
| AC9 | `bench` prints seal and open µs, relay ms (keep-alive vs new connection), the evidence-recall ms, and the provider-call count per hire | phase report |
| AC11 | **Web console**: `up` starts `serve` (as a child process, with `OPENSSL_CONF`) and the buyer web app on `A2APQC_WEB_HOST:A2APQC_WEB_PORT` (default `127.0.0.1:8080`). The page is a single HTML file using `fetch`. It has: a tenant selector; a task box and a Hire button (`POST /api/buy`); the result; a "Memory behind this hire" panel listing the evidence lines with their dataset names; refusal reasons; timings; a layer badge per hop (TLS group from the startup probe, E2E envelope ok); rating buttons 1–5 (`POST /api/rate`); and an Ask-memory box (`POST /api/ask`, tenant-scoped) | the AC7 sequence runs from the page, with the app restarted between runs (M3) |
| AC10 | README names the decision checkpoint (§9). Stretch: `ask --tenant acme --datasets build_decisions "Why …?"` cites the ID | `entire checkpoint explain 01M9XKH5H5YY585Y41Q11Z83ZR` |

AC7, the fresh-start demo (from `scripts/demo.sh` or from the web console with an `up` restart):
1. `acme` hires `quickdraft`: the cheapest E2E seller with no incident and no low rating.
2. The user rates it 1/5. The process exits.
3. A new process runs the same task for `acme` and hires `lexisecure`, printing the `OUTCOME` line as the reason.
4. `globex` runs the same task and still hires `quickdraft`: it sees the shared incident but not `acme`'s ledger.

## 3. Conventions
- Greenfield.
- `.gitignore` gains `state/`, `.coverage`, `htmlcov/`, `*.egg-info/` and **`!.env.example`**, because `.gitignore:2`
  (`.env.*`) otherwise ignores the template (R8).
- Python 3.14 only: Cognee needs `<3.15`. Pin `cryptography>=48,<51`.
- Commit small and often, with a pathspec (the index is shared), and commit any real decision on its own.

## 4. Architecture and data/control flow
```text
 user ─► web console (buyer process `up`/`web`, Python 3.14; the only importer of cognee; one long-lived process, so
         the 8.5 s import is paid once per start) — or the CLI `buy`
   1 evidence = gather( recall(q, query_type=CHUNKS, datasets=[market_listings]),
                        recall(q, query_type=CHUNKS, datasets=[incident_log]),
                        recall(q, query_type=CHUNKS, datasets=[deals_<tenant>]) )   # 3 searches, 0 LLM calls
   2 ranked = policy.decide(parse(evidence))   # pure: E2E only, minus incidents, minus ratings <= 2, by price
   3 for id in ranked[:2]: GET https://broker/agents/{id} → verify identity sig + pin + E2E extension
        refusal → remember "REFUSAL …" in deals_<tenant> → next id
   4 POST broker/agents (own card); seal(task) → A2A SendMessage → POST https://broker/relay/{id}
          ▼  TLS 1.3, X25519MLKEM768 enforced by the serve process (layer 1, hop 1)
   Broker :9443 — exact-id registry; validates the full envelope schema on the request and the response
          ▼  hop 2, same enforcement; the payload is still layer-2 ciphertext
   Seller :9444-9446 — fetch the sender card, pin, open, skill, seal the reply with reply_to = request msg_id
   5 buyer opens the reply; checks from == id and reply_to == outstanding msg_id
   6 prints result, evidence lines with dataset names, timings
   7 rating → remember OUTCOME (self_improvement=False) → improve(deals_<tenant>) under a 60 s limit
```
Every candidate, price, incident and rating comes only from recall: the registry has no list route and the code holds
no seller facts (MI3). Recall evidence also carries the source tag, so the evidence lines double as visible memory.

## 5. Cross-domain contracts and owners
| Contract | Owner | Consumers |
|---|---|---|
| Envelope `a2apqc/v1` (§7). The header adds `reply_to`: `null` on requests, the request's `msg_id` on replies | `envelope.py` | buyer, seller, broker (schema only) |
| `validate_wire(obj)`: exact key set, types, base64 decoding, lengths. It is shared by the broker and `open_` | `envelope.py` | broker, buyer, seller |
| Agent Card (see the note below this table) | `cards.py` | broker, buyer, seller |
| A2A wire subset: JSON-RPC 2.0 `SendMessage`; headers `A2A-Version: 1.0` and `A2A-Extensions: urn:a2apqc:e2e:v1`; `Message{messageId, role, parts, extensions}`; part = `{"data": {"a2apqc": wire}}` | `a2a.py` | all |
| Broker HTTP: `POST /agents`, `GET /agents/{id}`, `POST /relay/{id}`; no list or search route | `broker.py` | buyer, seller |
| Evidence line grammar (§8) and `policy.decide` | `policy.py` | memory, buyer, data files |
| Dataset allowlist per tenant (shared datasets + `deals_<t>`); every recall goes through it | `memory.py` | buyer, cli `ask` |
| Seller table (id → port offset, skill) | `seller.py` only (R9) | serve |

Agent Card note:
- A2A 1.0 top-level fields.
- `capabilities.extensions` has two entries:
  - `urn:a2apqc:identity:v1` (`required: false`). Its params are `ed25519` and `mldsa65` (base64) plus `card_sig`
    `{ed25519, mldsa65}`, a signature over the canonical card with `card_sig` removed. Every card carries it,
    including `cheapbot` (R2).
  - `urn:a2apqc:e2e:v1` (`required: true`). Its params are `x25519` and `mlkem768`. `cheapbot` omits it.
- The A2A `signatures` field (reserved for JWS) is **not used** (R10).
- The `supportedInterfaces` item fields are verified against the spec in P2.

## 6. Touchpoint map (all new files unless marked)
| File | Purpose | Est. lines |
|---|---|---|
| `pyproject.toml` | deps `cognee==1.6.13`, `cryptography>=48,<51`, `fastapi`, `uvicorn`, `httpx`, `trustme`, `python-dotenv`; dev `pytest`, `pytest-cov`, `pip-audit`, `bandit`; markers `live`, `integration` | 32 |
| `.gitignore` (edit) | the additions in §3 | +5 |
| `.env.example` | `LLM_API_KEY=` and `LLM_MODEL=openai/gpt-4o-mini` | 6 |
| `config/openssl_pq.cnf` | `MinProtocol = TLSv1.3`, `Groups = X25519MLKEM768` (verified, R6) | 9 |
| `a2apqc/__init__.py`, `__main__.py` | `ROOT`, `STATE`, `PORT_BASE`, `EXT_E2E`, `EXT_ID` | 20 |
| `a2apqc/envelope.py` | `seal`, `open_`, `validate_wire`, `ReplayStore` | 150 |
| `a2apqc/cards.py` | keys (0600), cards with two extensions, sign/verify, `PinStore` | 110 |
| `a2apqc/tls.py` | `trustme` CA plus `server.pem`; `client_context()`; the `serve` re-exec helper | 35 |
| `a2apqc/a2a.py` | JSON-RPC builders and parsers, `send_message()` | 60 |
| `a2apqc/broker.py` | registry and relay, schema checks in both directions | 90 |
| `a2apqc/seller.py` | the seller table, app factory and 3 skills | 85 |
| `a2apqc/policy.py` | evidence parser and `decide()` (pure) | 50 |
| `a2apqc/memory.py` | env set before import; `load_sources`, `evidence`, `ask`, `record`; allowlist; timeouts; error mapping | 110 |
| `a2apqc/buyer.py` | the hire loop, reply binding, printing | 110 |
| `a2apqc/cli.py` | `init, load, ask, serve, buy, web, up, probe-tls, bench` | 130 |
| `a2apqc/web.py` | FastAPI buyer console: `GET /` (static page), `POST /api/buy`, `/api/rate`, `/api/ask`, `GET /api/health`; optional `A2APQC_WEB_TOKEN` | 80 |
| `a2apqc/static/index.html` | one page, vanilla JS, `textContent` only | 120 |
| `data/market_listings.md`, `data/incident_note.md` | sample sources in the §8 grammar | 50 |
| `scripts/demo.sh` | AC7 | 30 |
| `tests/…` | §16 | 430 |
| `README.md` | setup, demo, submission fields, security notes | 110 |

Totals: about 1,390 source, data and doc lines; about 470 test lines; 0 removed.

## 7. Changes per surface
### Crypto, `envelope.py`
- Constants: `V="a2apqc/v1"`, `KEM="X25519+MLKEM768"`, `AEAD="A256GCM"`, `SIG="Ed25519+MLDSA65"`, `MAX_SKEW=300`.
- `canon(obj) = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()`.

`seal(sender, recipient_card, plaintext, reply_to=None)`:
1. Ephemeral X25519 key; `ss_x = eph.exchange(R.x25519)`.
2. `ss_k, kem_ct = R.mlkem768.encapsulate()`. The return order is `(shared_secret, ciphertext)`, verified.
3. `key = HKDF(SHA256, 32, salt=None, info=b"a2apqc/v1"+epk+kem_ct+R.x25519_raw).derive(ss_x+ss_k)`.
4. Header `{v, kem, aead, sig, from, to, msg_id: uuid4, reply_to, ts, epk, kem_ct, nonce}`; `aad = canon(header)`.
5. `ct = AESGCM(key).encrypt(nonce, plaintext, aad)`.
6. Sign `aad + ct` with Ed25519 and ML-DSA-65, using the identity keys.

`validate_wire(w)` checks the structure only:
- the keys are exactly `{header, ct, sigs}`;
- the header keys are exactly the set above, with the right types;
- every base64 field decodes;
- `epk` is 32 B, `kem_ct` is 1088 B, `nonce` is 12 B, `ct` is at least 16 B, and both signatures are present.

`open_(me, wire, sender_card, seen)`:
1. `validate_wire`.
2. The constants must match; `to` must equal `me`; `|now - ts| <= 300`.
3. Both signatures must verify against the sender card's identity keys. The card is already pin-checked.
4. `msg_id` must be unseen.
5. Derive the key and decrypt.
6. Persist `msg_id` to `state/seen/<me>.jsonl`.
7. Return `(header, plaintext)`.

Any failure raises `EnvelopeError`.

### Cards and keys, `cards.py`
- `AgentKeys` holds the identity keys (Ed25519, ML-DSA-65) and the E2E keys (X25519, ML-KEM-768).
- `build_card(keys, …, e2e=True)` always adds the identity extension. It adds the E2E extension only if `e2e` is true.
- `sign_card` and `verify_card` work on the identity extension's `card_sig`.
- `PinStore(owner)` maps `id → sha256(canon(identity params minus card_sig) + canon(e2e params or {}))`. The first
  verified contact pins the id; a mismatch raises `PinError`.

### Broker, `broker.py`
- `POST /agents` verifies the identity signature (422 if bad). A known id with a different pin hash gets 409.
  `cheapbot` registers fine (R2).
- `GET /agents/{id}` returns the card, or 404.
- `POST /relay/{id}`:
  1. The `A2A-Extensions` header must contain `EXT_E2E`.
  2. There must be exactly one part, `{"data": {"a2apqc": w}}`, with `validate_wire(w)` passing, and
     `header.to == id`. Anything else gets **422**.
  3. Forward with the keep-alive client.
  4. The seller's response must be a JSON-RPC result whose message has one part that passes `validate_wire`, with
     `header.to` equal to the requester and `reply_to` present. Otherwise **502** with a fixed error body. The
     seller's body is never relayed unchecked (R5).
  5. Log one line: `from`, `to`, `msg_id`, `bytes`, `ms`.
- **Scope of the confidentiality claim:** the broker can never be handed plaintext that it relays, because it refuses
  any body that is not a well-formed envelope. Whether an endpoint encrypts correctly is that endpoint's job; the
  buyer enforces it for sellers through the E2E extension check.

### Sellers, `seller.py` (sample, deterministic; proposal)
| id | Listing line (in `market_listings.md`) | Skill | Port |
|---|---|---|---|
| `quickdraft` | `LISTING id=quickdraft skill=clause-summary price=0.02 e2e=yes` | the first 60 characters + "…" (low quality by design) | base+1 |
| `lexisecure` | `LISTING id=lexisecure skill=clause-summary price=0.05 e2e=yes` | the first sentence + risk flags | base+2 |
| `cheapbot` | `LISTING id=cheapbot skill=clause-summary price=0.01 e2e=no` | it is also named in `INCIDENT INC-4471 seller=cheapbot …` | base+3 |

`POST /` (`SendMessage`):
1. Fetch the sender's card and pin it.
2. `open_`, then run the skill.
3. `seal(..., reply_to=header.msg_id)` back to the sender.
4. Return a JSON-RPC result Message. Errors go back as a JSON-RPC `error` with a fixed reason code.

`GET /.well-known/agent-card.json` serves the card. Each seller registers with the broker on startup.

### Policy, `policy.py` (pure)
`parse(evidence)` extracts:
- `LISTING id= skill= price= e2e=`;
- `INCIDENT <id> seller= …`;
- `OUTCOME tenant= seller= rating= …`;
- `REFUSAL tenant= seller= reason=…`.

Each record keeps its `dataset_name`. `decide(records, tenant, skill)`:
1. Keep listings with the matching skill and `e2e=yes`.
2. Drop sellers with any `INCIDENT`.
3. Drop sellers with an `OUTCOME` rating of 2 or lower, or a `REFUSAL`, **for this tenant only**. Records whose
   `tenant=` differs are ignored, which is defence in depth (R3).
4. Sort by price, then by id.
5. Return `[(id, reasons)]`.

With the same evidence, it always gives the same answer (R1).

### Buyer, `buyer.py`
1. `records, refs, t_recall = await memory.evidence(task, tenant)`, then `ranked = decide(records, tenant, skill)`.
   An empty list means "no candidate in memory" and exit 3 (MI3).
2. For each `id` in `ranked[:2]`:
   - Fetch the card: 404 is a refusal.
   - Check the identity signature and the pin.
   - Check that `EXT_E2E` is present.
   - On refusal, `memory.record(tenant, f"REFUSAL tenant={tenant} seller={id} reason={r}")` and try the next id.
   - If both are refused, exit 3.
3. Register the buyer's own card `buyer-<tenant>`. Seal the task, keep its `msg_id` as outstanding, then relay.
4. `open_` the reply and require `header.from == id` and `header.reply_to == outstanding` (R4). Otherwise refuse,
   with no rating and no display.
5. Print the result, the evidence lines that decided it (each with its `dataset_name`), and the timings (recall,
   crypto, network).
6. If a rating is given:
   - `memory.record(tenant, f"OUTCOME tenant={tenant} seller={id} rating={n} comment={c}")`;
   - then `improve`, bounded by `wait_for(60)`; on timeout print a warning, since the line is already stored.

### Memory, `memory.py`
At import, **before** `import cognee`:
- `load_dotenv(ROOT/".env")`;
- `os.environ.setdefault("SYSTEM_ROOT_DIRECTORY", …state/cognee/system)` and the same for `DATA_ROOT_DIRECTORY`.

This was proven in SA2.

`allowed(tenant) = ["market_listings", "incident_log", "build_decisions", f"deals_{tenant}"]`. Every public function
takes `tenant` and refuses datasets outside `allowed(tenant)`.

`evidence(task, tenant)`:
- Runs `asyncio.gather` of three `recall(query, query_type=SearchType.CHUNKS, datasets=[ds], top_k=20)`, one per
  dataset (`market_listings`, `incident_log`, `deals_<tenant>`), each under `wait_for(45)`.
- **No LLM call.** It does need the provider's embedding call.
- Per-dataset calls match Cognee's per-dataset fan-out under access control (R1), and each line keeps its source.
- **P3 checks live first** that CHUNKS returns the raw lines. The sample files are a few hundred bytes, so each is
  one chunk.
- Fallback: `only_context=True`, with the same parser.

`record(tenant, line)`: `remember(line, dataset_name=f"deals_{tenant}", self_improvement=False)` under `wait_for(60)`
(R11).

`ask(question, tenant, datasets)`: default routing over `datasets ⊆ allowed(tenant)`. It prints each entry with its
`dataset_name`. This is the narrative and graph view; it is not part of the decision.

Error mapping: Cognee's "no database/default user found" error becomes `MemoryEmpty`, exit 2.

### Web console, `web.py` and `static/index.html` (R15)
- The app is created inside the buyer process, and it reuses the `buyer.buy` and `memory.ask` functions unchanged.
  The CLI and the web call the same code.
- `POST /api/buy {tenant, task}` returns JSON: `seller`, `result`, `evidence[{dataset, line}]`, `refusals[]`,
  `timings`, `layers{tls_group, e2e:"a2apqc/v1"}`, and `msg_id`.
- `POST /api/rate {tenant, seller, msg_id, rating, comment}` is accepted only for a `msg_id` this process completed
  (an in-memory map), and only once.
- `POST /api/ask {tenant, question, datasets?}` goes through `allowed(tenant)`.
- The tenant must be in `{"acme", "globex"}`; anything else gets 400.
- Optional token: if `A2APQC_WEB_TOKEN` is set, every `/api/*` call needs `Authorization: Bearer <token>`.
- The page renders all memory and result text with `textContent`, never `innerHTML` (W1).
- `tls_group` comes from a startup probe: `up` runs the same check as `probe-tls` once. If the `openssl` CLI is
  missing, as it may be in the sandbox, it shows "TLS 1.3, hybrid enforced by config" with the probe marked unavailable.
- `up`:
  1. Spawn `python -m a2apqc serve` as a child process. It re-executes itself with `OPENSSL_CONF`.
  2. Wait for the broker's `/agents/quickdraft` to answer 200.
  3. Run the web app with uvicorn in the main process.
  4. On exit, terminate the child.

### TLS, `tls.py` (layer 1 enforcement, R6)
- `init` uses `trustme` to write `state/tls/ca.pem` and `server.pem`.
- `serve`: if `os.environ.get("OPENSSL_CONF") != ROOT/"config/openssl_pq.cnf"`, it calls `os.execve(sys.executable,
  [sys.executable, "-m", "a2apqc", "serve", …], env | {"OPENSSL_CONF": …})`. OpenSSL reads the config when `ssl`
  first loads, so it must be set before the process starts.
- The buyer process does **not** set it: its outbound provider calls must keep default TLS. Its hop to the broker is
  still enforced by the broker's server.
- `client_context()` is `create_default_context(cafile=ca.pem)` with `minimum_version=TLSv1_3`.
- `probe-tls [--classical]` runs `openssl s_client` with `-groups X25519` for the classical variant. It prints the
  negotiated group, or the handshake failure.

## 8. Data model
- Envelope and card as above.
- The broker registry is in memory and rebuilt at `serve`.
- Pins and seen-sets persist under `state/`.
- **Evidence grammar**: one record per line, key=value, written as-is into the sample files and by `record()`:

```text
LISTING id=<slug> skill=<slug> price=<decimal> e2e=<yes|no> note="<text>"
INCIDENT <INC-id> seller=<slug> date=<iso> summary="<text>"
OUTCOME tenant=<slug> seller=<slug> rating=<1-5> comment="<text>"
REFUSAL tenant=<slug> seller=<slug> reason=<code>
```

- The prose around these lines stays in the files, so the graph view (`ask`, `cognee-cli -ui`) is meaningful.
- `INC-4471` makes the success check verifiable.
- Reset: `rm -rf state/`, then `init` and `load`.

## 9. Entire: decision story, eligibility, security
Checkpoint facts:
- `entire status` shows Entire enabled, with three agents, before any source exists.
- Setup commit `7fb75b8` (the coordinator's `entire enable`) has no checkpoint. The first agent-work commit `859c8d9`
  has checkpoint `01M9XKAG1DSC53KBH84QDD05P7` (R12).

**Decision checkpoint (proposal, U5): `01M9XKH5H5YY585Y41Q11Z83ZR`**, commit `9ed4f3e`. It captured the pass-2 audit,
then named `…crypto_audit_20261215_115017.md` and renamed to `…_113951.md` in `7aeaa53` (R13).
- **Tried:** treating double encryption and PQC as transport work we would have to build.
- **Learned:** local TLS 1.3 already negotiates `X25519MLKEM768`, and `cryptography` ships ML-KEM-768 and ML-DSA-65
  at about 0.3 ms per message.
- **Changed:** layer 2 became an end-to-end envelope against the broker, with no new dependency.

The Python `<3.15` pin came from the next checkpoint, `01M9XKMHNZZ0AS6WDP3CX5EAH6` (commit `754ae1c`, pass 3). It can be
shown as the follow-on step.

**Eligibility** (R7), problem statement line 296, verbatim: "Source code: A public GitHub repo mirrored on Entire OR a
native Entire repo with checkpoints pushed." A native Entire repo is therefore an allowed route. The GitHub steps at
statement lines 171–189 describe the starter-repo path, which this lane does not use. U2b: the user confirms with an
organizer at the table when the remote is created. It is not a blocker.

README submission section, field by field:
- problem solved;
- track (3) and why;
- data sources and Cognee datasets;
- runtime memory use (evidence recall, policy, outcome and refusal writes, `improve`);
- Entire use;
- bonus criteria implemented;
- **checkpoint highlight**.

Pre-push steps (U2, the user's go):
1. `entire checkpoint list --outgoing`.
2. Review `explain <id> --full` for each outgoing checkpoint. Entire auto-redaction is on, but review is still needed.
3. Confirm `git ls-files | grep -E '(^|/)\.env$|^state/'` prints nothing.

**Security, 5% of judging (R14):** P5 runs `pip-audit` (SCA) and `bandit -r a2apqc` (SAST). Neither needs an
account. Findings are fixed or documented. Snyk stays a stretch item, because it needs an account.

## 10. Security, privacy, invariants
- Both layers are hybrid. Layer 1's hybrid group is enforced server-side on every hop.
- The broker holds only schema-valid envelopes.
- Replies are bound to requests.
- Recall supplies facts; keys and endpoints come only from the registry and the pins.
- Every reader is tenant-scoped.
- `.env` and `state/` are never committed.
- Cognee sends remembered text (sample data and evidence lines) to the LLM provider. The README says so.
- Documented limitations:
  - TOFU pins;
  - unauthenticated registration beyond the signature and the pin;
  - the demo CA key sits on disk;
  - localhost only;
  - no key rotation;
  - one Cognee user, so tenant isolation is enforced in code at the allowlist. Per-tenant Cognee users are stretch S2.

## 11. Configuration, compatibility, rollout
- Setup: `python3.14 -m venv .venv && pip install -e '.[dev]'` (about 65 s), then `cp .env.example .env` and add the
  key (U1).
- Environment: `LLM_API_KEY`, `LLM_MODEL`, and optionally `A2APQC_PORT_BASE`, `A2APQC_WEB_HOST`, `A2APQC_WEB_PORT`,
  `A2APQC_WEB_TOKEN` and `A2APQC_STATE_DIR` (default `<repo>/state`).
- **Deploy contract for LUXTR (Luxor sandbox).** This plan writes nothing under `deploy/` or `plans/deploy/`.
  - Runtime: Python 3.14, linked to OpenSSL 3.5 or later. That is required for the hybrid group; `up` refuses to start
    the broker if the `OPENSSL_CONF` group is unsupported, and logs why.
  - Install: `pip install -e .`.
  - Entrypoint: `python -m a2apqc init && python -m a2apqc load && python -m a2apqc up`. `load` is run once per fresh
    state directory, because it makes paid calls.
  - Public port: `A2APQC_WEB_PORT`, with `A2APQC_WEB_HOST=0.0.0.0`. The broker and sellers stay on 127.0.0.1 inside
    the sandbox.
  - Persistence: `A2APQC_STATE_DIR` must point at a disk that survives an app restart. The Cognee store, keys, pins
    and seen-sets all live there (MI1, C5).
  - Secrets: the sandbox provides `LLM_API_KEY` and `A2APQC_WEB_TOKEN`. They are never committed.
  - Health: `GET /api/health` returns `{memory: loaded|empty, serve: up|down}`.
  - A public URL exposes the tenant console, so `A2APQC_WEB_TOKEN` is mandatory when `A2APQC_WEB_HOST` is not
    loopback (W2).
- There is one version, and the envelope `v` constant refuses any other.
- Rollback is a reset to the last green phase commit.
- Close-out on greens: `git -C /Users/pmendez_hrmxgo/orca/projects/A2A_PQC merge --ff-only A2A_PQC`. Pushing, and
  opening a Trail, are the user's go.

## 12. Performance and latency (identical startup conditions, R11)
| Path | Baseline (naive) | Chosen | Factor | Measured by |
|---|---|---|---|---|
| Layer-2 crypto per message | pure-Python ML-KEM and ML-DSA: ~2 ms + 24 ms sign | native: seal ≈ 0.26 ms, open ≈ 0.12 ms (measured) | **≈ 90–100×** | `bench` |
| Relay hop | new connection: 1.36 ms | keep-alive: 0.52 ms (measured) | **2.6× per hop** | `bench` |
| Hire decision, warm (same process, already imported) | one completion per candidate: 3 LLM calls, ≈ 3–6 s | 3 parallel CHUNKS recalls: 0 LLM calls, 3 embedding calls, est. 0.2–0.5 s | **est. 10–30×** | `bench` evidence timer and provider-call count |
| Hire decision, cold (new process each) | 8.5 s import + 3–6 s | 8.5 s import + 0.2–0.5 s | ≈ 1.4× (bounded by the import) | `buy` timers |
| Writes | `remember` defaults to `self_improvement=True` (an extra improve pass per write) | `self_improvement=False` everywhere, then one explicit `improve` per rating | fewer LLM calls | provider-call count |

- 100× is reached on the crypto path.
- The hire path is bounded by the provider's embedding round trips and, cold, by Cognee's import.
- The estimates are replaced with measurements in P3 and P4.

## 13. Code size and rejected designs
- **Minimal design:**
  - a flat package;
  - the A2A subset written by hand;
  - one crypto dependency;
  - a pure policy function;
  - one config file for layer 1 enforcement;
  - an in-memory broker;
  - a CLI.
- **Rejected:**
  - `a2a-sdk` 1.x (heavy and still changing);
  - MLS and JWE/HPKE;
  - `liboqs`, `pqcrypto` and `kyber-py`;
  - custom PQ TLS;
  - running `serve` on Python 3.15 for `set_groups` (a second venv, where `OPENSSL_CONF` works on 3.14);
  - setting `OPENSSL_CONF` in the buyer (it would break provider calls to servers without the group);
  - an LLM `response_model` hire across three datasets (Cognee fans out per dataset, so the answers never join, R1);
  - Docker for MCP;
  - a front-end framework (React and similar): one static page with `fetch` is enough;
  - serving the UI from the broker: the broker must stay blind and memory-free (MI7).
- **Expected size:** about 1,180 lines, about 430 test lines, 0 removed.

## 14. Invariants
| Id | Invariant | Proof | Kept by |
|---|---|---|---|
| C1 | a (key, nonce) pair never repeats | construction: fresh ephemeral X25519 and a fresh encapsulation per message | two seals of the same input differ |
| C2 | every header field is bound | construction: aad is the whole header; signatures cover aad and ct | parametrised tamper test |
| C3 | the key depends on both secrets | construction | swap `kem_ct` / `epk` |
| C4 | sender authenticity | refuted without pins; holds with `PinStore` | substituted-card test |
| C5 | no replay across a restart | persisted seen-set | replay after reload |
| C6 | the broker relays only schema-valid envelopes, in both directions | `validate_wire` on request and response | nested-plaintext request → 422; plaintext seller response → 502; canary absent from logs |
| C7 | no layer-1 downgrade | `OPENSSL_CONF` groups on the serve process (measured, R6) | integration: classical client fails, default gets `X25519MLKEM768` |
| C8 | keys are never committed or remembered | gitignore; memory only receives evidence lines | `git check-ignore`; argument assertion |
| C9 | a reply belongs to its request | `reply_to` is signed and bound in aad; the buyer checks the outstanding id and the sender | swapped-reply and unsolicited-reply tests |
| MI1 | memory survives restarts | env roots set before import | live restart test |
| MI2 | tenant isolation for **every** reader | `allowed(tenant)` in every public memory function, plus the `tenant=` filter in `decide` | foreign-dataset `ask` refused; unscoped `ask` refused; `decide` ignores other tenants' lines |
| MI3 | Cognee is load-bearing | no list route; no seller facts in code outside `seller.py` | empty evidence → exit 3; grep test |
| MI5 | recall never picks keys or endpoints | exact-id lookup | unknown-id refusal |
| MI6 | memory calls never hang | `wait_for` on recall (45 s), remember (60 s) and improve (60 s) | sleeping-fake tests |
| MI7 | the broker and sellers never import Cognee | module boundary | subprocess `sys.modules` test |
| MI8 | the decision is deterministic given the evidence | `decide` is pure | table test, including conflicting evidence |
| W1 | the page never interprets memory or result text as HTML | `textContent` only | test: grep `static/index.html` finds no `innerHTML`; an evidence line containing `<script>` comes back as JSON text |
| W2 | a non-loopback web bind requires a token | `up` refuses to start if `A2APQC_WEB_HOST` is not loopback and no token is set | test |
| W3 | a rating applies to a completed hire, once | in-memory `msg_id` map | test: unknown or repeated `msg_id` → 409 |
| I-P1 | `.env` is never committed and `.env.example` is tracked | gitignore with the `!.env.example` exception | `git check-ignore` on both |

## 15. Observability
- The broker logs one metadata line per relay.
- `buy` prints the evidence lines, their datasets and the timings.
- `probe-tls` prints the group or the failure, and `bench` prints costs and call counts.
- No payloads, keys or `.env` values are ever logged.

## 16. Test and coverage plan
- `test_envelope.py`:
  - the round trip;
  - C1–C3 and C5;
  - `validate_wire` negatives;
  - the wrong recipient;
  - skew;
  - a wrong `v`;
  - `reply_to` bound (tamper it, and the open fails).
- `test_cards.py`:
  - both card shapes sign and verify, `cheapbot` included;
  - the pin on first contact, then a mismatch;
  - mode 0600;
  - `git check-ignore` for `state/keys/x.json` (ignored) and `.env.example` (not ignored).
- `test_market.py` (`TestClient`, seller via `httpx.ASGITransport`):
  - all three sellers register;
  - exact lookup, and no list route;
  - 409 on a key change;
  - 422 for a nested plaintext part, a missing header, or a wrong `to`;
  - 502 for a plaintext seller response;
  - the sealed round trip;
  - the C6 canary.
- `test_policy.py`, a table:
  - listings only;
  - with the incident;
  - with acme's 1/5;
  - with globex's view;
  - with a refusal;
  - with conflicting lines (a good outcome from another tenant is ignored);
  - empty.
- `test_buyer.py` (fake memory and fake broker transport):
  - the happy path;
  - cheapbot refused, then the next candidate;
  - both refused, exit 3;
  - an unknown id;
  - a swapped reply and an unsolicited reply refused;
  - no candidates, exit 3;
  - `MemoryEmpty`, exit 2.
- `test_memory.py` (monkeypatched `cognee.recall`, `remember` and `improve`):
  - exactly 3 CHUNKS recalls, each with a single-dataset list from `allowed`;
  - `self_improvement=False` on every `remember`;
  - foreign and unscoped `ask` refused;
  - the timeouts;
  - the error mapping.
- `test_web.py` (`TestClient`, with fake buyer and fake memory):
  - `/api/buy` returns the JSON shape;
  - a bad tenant gets 400;
  - the token is required when set;
  - W1, W2 and W3;
  - `/api/ask` with a foreign dataset gets 403.
- `test_boundaries.py`: MI7 in a subprocess, and the MI3 grep (allowlist: `data/`, `seller.py`, `tests/`,
  `scripts/`, `README.md`).
- `test_tls_integration.py` (`-m integration`): start `serve` in a subprocess (it re-executes with `OPENSSL_CONF`) on
  a free port base. `openssl s_client` gets `X25519MLKEM768`, and `-groups X25519` fails.
- `test_memory_live.py` (`-m live`, needs the key):
  - `load`, then `ask` in a new process, asserting `INC-4471`;
  - `evidence("contract clause summary", "acme")` returns the LISTING and INCIDENT lines.

Commands:
- `pytest -q -m "not live"`
- `pytest -m "not live" --cov=a2apqc --cov-report=term-missing`

Gate: **85%** on `envelope.py, cards.py, tls.py, a2a.py, broker.py, seller.py, policy.py, buyer.py, memory.py, web.py`.
`cli.py` is reported as indirect.

## 17. Open decisions (the user's; none blocks the build start)
- U1: the provider key (proposal: OpenAI). Only the live steps need it.
- U2: create the Entire repo and remote, review the checkpoints, and push before 16:30.
- U2b: confirm the native-Entire route with an organizer (§9).
- U3: Track 3.
- U4: the stretch order and a Snyk account.
- U5: the demo checkpoint (proposal: `01M9XKH5H5YY585Y41Q11Z83ZR`).
- U6: `entire checkpoint explain --generate`.

## 18. Phases (build window ≈ 12:40–15:30, 170 min; hard finish 16:10) and cut line
| Phase | Content | Budget | Ends ≈ | Needs |
|---|---|---|---|---|
| P0 | Venv; `pyproject`; `.gitignore` (with `!.env.example`); `.env.example`; data files in the §8 grammar; `memory.py` (env, allowlist, `load_sources`, `evidence`, `ask`, `record`); CLI `load` and `ask`; live checks: the success check, and CHUNKS returning raw lines | 25 min | 13:05 | the key for the live part only |
| P1 | `envelope.py` (including `validate_wire` and `reply_to`), `cards.py` (two extensions), tests | 30 min | 13:35 | venv |
| P2 | `config/openssl_pq.cnf`, `tls.py` (re-exec), `a2a.py`, `broker.py` (both-direction checks), `seller.py`; `init`, `serve`, `probe-tls`; market, boundary and integration tests; check the `supportedInterfaces` fields | 35 min | 14:10 | P1 |
| P3 | `policy.py`, `buyer.py`, CLI `buy`; policy, buyer and memory tests; `scripts/demo.sh`; one live AC7 run from the CLI | 30 min | 14:40 | P2, the key |
| P4 | Web console: `web.py`, `static/index.html`, `up`; `test_web.py`; AC7 run from the page with a restart | 25 min | 15:05 | P3 |
| **Cut line** | **P0–P4 is the submission: all five mandatory requirements, both layers enforced, both tenants, the web page** | **145 min** | **15:05** | |
| P5 | README submission fields and the deploy contract (§11) handed to LUXTR; `bench`; coverage; `pip-audit` and `bandit`, with fixes; phase reports | 20 min | 15:25 | P4 |
| Buffer | Fixes, and support for LUXTR's deploy | 5 min | 15:30 | |
| Stretch, only if ahead | S1: the checkpoint excerpt → `build_decisions` (AC10). S2: per-tenant Cognee users. S3: an ontology `.owl`. S4: `cognee-cli -ui`. S5: Cognee MCP on python@3.13. S6: Snyk. S7: a Trail | — | — | S5–S7 need the user |

Commit at the end of each phase. If P3 ends after 15:00, ship P4 as the CLI demo plus the page's buy panel only
(no ask box), and skip the stretch items. Rehearse the demo before 16:00.

## 19. Definition of done
- AC1–AC9 and AC11 pass, and AC10 is documented.
- The deploy contract (§11) is in the README for LUXTR.
- `pytest -m "not live"` is green, and the live tests are green with the key.
- The coverage gate holds on the §16 module list.
- `probe-tls` shows the hybrid group, and the classical client fails.
- `pip-audit` and `bandit` are clean, or their findings are documented.
- `bench` numbers are recorded.
- The README has every submission field.
- `git ls-files` has `.env.example`, no `.env`, and nothing under `state/`.
- The phase reports are written.
- The lane is merged fast-forward into `main` on greens.
- The push happens on the user's go.

## 20. Changes from v1 (kept from v2)
SA1–SA16, all from the second audit, are incorporated:
- the port base;
- env set before import;
- `MemoryEmpty`;
- the measured relay factor;
- the combined PEM;
- refusal recording;
- two tenants in core;
- `memory.py` inside the gate;
- MI7;
- the downgraded S1;
- the named checkpoint;
- the P2 spec check;
- the key-free P1 and P2;
- the bounded `improve`;
- the submission fields;
- the close-out.

## 21. Changes from v2 (round-1 deductions; R = this revision's verification)
| # | Deduction (scorer) | Change in v2.1 | Evidence |
|---|---|---|---|
| R1 | A multi-dataset structured recall fans out per dataset and never joins; the fallback skipped the exclusions (antigravity D1 −0.65, codex #1 −0.25) | Three single-dataset CHUNKS recalls, then a pure `policy.decide` over parsed evidence lines; table tests include conflicting evidence; no LLM in the hire path | scorers' wheel citations (`search.py`, `context_global_variables.py`); §7 policy |
| R2 | `cheapbot` without the extension has no keys (antigravity D2 −0.45, codex #2 −0.25) | An identity extension on every card; E2E keys in a separate extension; the pin hash covers both; a test registers all three sellers | §5, §7 cards |
| R3 | `ask` bypassed the tenant boundary (codex #3 −0.25) | `ask` requires `--tenant`; `allowed(tenant)` on every memory function; `decide` filters `tenant=`; foreign and unscoped tests | §7 memory, MI2 |
| R4 | Replies not bound to orders (codex #4 −0.25) | `reply_to` in the signed header; the buyer checks the outstanding id and the sender; swapped and unsolicited tests | C9 |
| R5 | The broker checked only the outer shape (codex #5 −0.25) | `validate_wire` on request (422) and response (502); fixed error bodies; scoped claim | C6 |
| R6 | The hybrid TLS group was observed, not enforced (codex #6 −0.25) | `config/openssl_pq.cnf` on the serve process. **Measured on Python 3.14 at 12:00:** a classical-only client got `NO_SUITABLE_KEY_SHARE` and a default client got `X25519MLKEM768`. The buyer keeps default TLS | scratch `sa/pq_only.cnf`, `sa/srv.py`, `openssl s_client -groups X25519` |
| R7 | Publication rule unflagged (codex #7 −0.10, antigravity D3 −0.20) | §9 quotes problem statement line 296 ("… OR a native Entire repo with checkpoints pushed"), so a native repo is allowed; U2b organizer confirmation; first-change capture verified (R12) | problem statement line 296 |
| R8 | `.env.example` is ignored by `.gitignore:2` (codex #8 −0.10) | `!.env.example` exception and a test | `git check-ignore -v` (codex) |
| R9 | The seller table location contradicted the grep test (codex #9 −0.10) | The table lives in `seller.py`; the grep allowlist is updated | §5, §16 |
| R10 | `signatures` is reserved for JWS (codex #10 −0.10) | The card proof moves into the identity extension's `card_sig`; `signatures` is unused | §5 |
| R11 | Timing omitted work; `remember` defaults to auto-improve (codex #11 −0.10) | `self_improvement=False` on every write; writes bounded; warm and cold rows compared under the same conditions with call counts | §12 |
| R12 | First-change capture unverified (codex #7) | `7fb75b8` (setup) has no checkpoint; the first agent commit `859c8d9` has `01M9XKAG1DSC53KBH84QDD05P7` | `entire checkpoint list` |
| R13 | Checkpoint scope drift (antigravity D5 −0.10) | The checkpoint's file name at capture time is stated; the Python `<3.15` finding is attributed to `01M9XKMHNZZ0AS6WDP3CX5EAH6` | §9 |
| R14 | Security 5% missing from core (antigravity D4 −0.15) | `pip-audit` and `bandit` in P5 and the DoD | §9, §18, §19 |
| R15 | Coordinator update: hard finish 16:10, window 12:40–15:30, our own web page, Luxor sandbox via LUXTR | Hard finish and window in §0 and §18. Web console in AC11, §7, W1–W3, `test_web.py` and P4; the CLI web UI is no longer rejected. Deploy contract in §11, with `A2APQC_STATE_DIR` and host/port/token env; no writes to `deploy/` or `plans/deploy/`. Phases re-timed: cut line 15:05, P5 15:25 | coordinator message |
