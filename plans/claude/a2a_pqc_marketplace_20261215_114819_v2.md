# A2A PQC Marketplace with memory: implementation plan v2 (claude, canonical)

- Plan v2, 2026-12-15 11:48 PST (America/Los_Angeles). Canonical; v1 (`a2a_pqc_marketplace_20261215_114359_v1.md`) is
  the historical draft.
- Repo/worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC`, branch `A2A_PQC`, base `7fb75b8`; main checkout
  `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC` (`main`). Own repository, Entire-native (no GitHub), no remote yet.
- Evidence: audits `…_platform_audit_20261215_113659.md` (pass 1), `…_crypto_audit_20261215_113951.md` (pass 2),
  `…_memory_audit_20261215_114223.md` (pass 3); second audit `…_second_audit_20261215_114733.md` (SA1–SA16);
  handoff `…_handoff_20261215_113644.md`. All under `plans/claude/`.
- [USER] = the user's decision; everything else is the planner's **proposal**. Planning only: nothing here is approved
  for implementation until the Orca cross-scoring selects a plan (`orca-dual-agent.md`), and the brief restricts
  this session to planning.

## 0. The user's words and the binding brief
- "I want to contemplate the posibility of buildign a A2A marketplace with double layer of encryption."
- "make sure we use entire instead of github and cognee."
- [USER] Binding: "Agentic AI Hackathon 2.0: Official Problem Statement". All five Mandatory Requirements are hard
  constraints. Submissions close **16:30 PST today**. One implementer, ~150 min. Sample data only, `.env` never
  committed, no Docker unless justified.

## 1. Summary and goals
A local, working prototype of an **agent-to-agent marketplace**. Buyer agents for two tenants hire third-party seller
agents over the A2A 1.0 protocol, through a broker, with **two encryption layers**. **Cognee memory is the
marketplace's catalogue and reputation**: a buyer can only discover, rank and avoid sellers through
`cognee.recall`. It learns from each deal and from its own security refusals, so after a restart it hires
differently.

Goals
- G1 Meet all five Mandatory Requirements (pass 1 §2).
- G2 Double encryption, defined concretely (proposal, pass 2 §2):
  - **Layer 1, transport:** TLS 1.3 whose key exchange is the hybrid post-quantum group `X25519MLKEM768`. It is the
    default in OpenSSL ≥ 3.5, and it was measured on this runtime with a uvicorn server on Python 3.14 (pass 2 F1,
    SA4).
  - **Layer 2, end-to-end:** each message runs a hybrid KEM (ephemeral X25519 + ML-KEM-768), then HKDF-SHA256 and
    AES-256-GCM. It is signed with Ed25519 + ML-DSA-65 and is opaque to the broker (pass 2 §3).
  - **PQC is in scope**, for four reasons:
    - it adds no new dependency: `cryptography` already ships ML-KEM and ML-DSA (pass 2 F2);
    - it measured under 0.3 ms per message (F3);
    - layer 1 gets it for free;
    - it is the repo's name.
- G3 Track 3, **Multi-Agent Teams With Shared Memory** (proposal, pass 1 §3). One Cognee store is shared by three
  agents: the registrar writes the market, and buyers `acme` and `globex` read the market and keep their own deals.
  Isolation is by tenant (SA7).
- G4 Buildable in ~150 min by one implementer, with a cut line (§18).
- G5 Performance:
  - crypto plus transport per message ≈ 1 ms;
  - the warm hire decision costs about one LLM round trip;
  - numbers are measured, not claimed (§12).

Non-goals
- Payments, real vendors, accounts, a web UI framework, Docker, GitHub, cloud deployment.
- Standards-track JWS card signatures, MLS, key rotation or revocation, multi-host deployment.
- LLMs inside the sellers: sellers are deterministic sample skills.

## 2. User-facing behaviour and acceptance criteria
Commands run as `.venv/bin/python -m a2apqc <command>` from the repo root, on Homebrew Python 3.14.

| Id | Behaviour | Acceptance check |
|---|---|---|
| AC1 | `init` creates a demo CA (`state/tls/ca.pem`), one combined `state/tls/server.pem`, and every agent's long-term keys in `state/keys/<id>.json` (mode 0600) | files exist; `git status --short` shows nothing under `state/` |
| AC2 | `load` remembers `data/market_listings.md` → `market_listings` and `data/incident_note.md` → `incident_log`, seeds `deals_acme` and `deals_globex`, and loads any `data/checkpoint_*.md` → `build_decisions` | one "Loaded …" line per source (M1) |
| AC3 | `ask "<q>" [--datasets a,b]` calls `cognee.recall` and prints each answer with its `dataset_name`. On an empty store it prints "memory is empty: run … load" and exits 2 (SA3) | load, quit, new terminal, ask: the answer names `INC-4471`, which appears only in the sample file (M2, M3) |
| AC4 | `serve` starts the broker on `https://127.0.0.1:$A2APQC_PORT_BASE` (default **9443**) and sellers on +1..+3. If a port is busy it fails fast and names the port (SA1). Sellers register signed Agent Cards with the broker | `probe-tls` prints `Negotiated TLS1.3 group: X25519MLKEM768` for the broker and one seller |
| AC5 | `buy "<task>" --tenant acme` runs the hire end to end (detail in §7 buyer) | prints the result, then "Why this seller (from memory)" with dataset and snippet, then timings (recall, crypto, network). The broker log shows only metadata |
| AC6 | `buy … --rate N --comment "…"` remembers the outcome in `deals_<tenant>`, then runs `improve` (bounded to 60 s) | the next recall cites the rating |
| AC7 | **Fresh-start demo** (`scripts/demo.sh`): see the five steps below this table | all five steps run (M3, M5, isolation) |
| AC8 | Refusals, each a printed reason and never a crash: an unknown seller id from recall; a card without `urn:a2apqc:e2e:v1` (followed by one re-ask, SA6); a changed key for a pinned id; a tampered, replayed, skewed or misaddressed envelope; a plaintext part at the broker | tests (§16) |
| AC9 | `bench` prints seal and open µs (1000 iterations), relayed round-trip ms (keep-alive vs new connection), and the cold import time | numbers in the phase report |
| AC10 | README names the decision checkpoint (§9) with what was tried, learned and changed. Stretch: its excerpt is loaded as `build_decisions`, and `ask --datasets build_decisions "Why does the marketplace encrypt twice, and which checkpoint shows it?"` cites the ID | `entire checkpoint explain 01M9XKH5H5YY585Y41Q11Z83ZR` works |

AC7, the fresh-start demo, in order:
1. `buy` for `acme` hires `quickdraft`, the cheapest seller with E2E and no incident.
2. The user rates it 1/5: "truncated the clause".
3. The process exits.
4. A new process runs the same task for `acme`. It hires `lexisecure`, and the printed memory cites the 1/5 rating.
5. `globex` runs the same task and still hires `quickdraft`. It cannot see `acme`'s private rating, but it does see
   the shared incident that rules out `cheapbot`.

## 3. Conventions
- Greenfield. The only existing rule is `.gitignore:1-4` (`.env`, `.env.*`, `.venv/`, `__pycache__/`).
- Layout: a flat package `a2apqc/`, `tests/`, sample data in `data/`, runtime state in gitignored `state/`, and
  scripts in `scripts/`.
- Python 3.14 only. Cognee 1.6.13 needs `<3.15`: pip found no matching distribution on 3.15 (pass 3 M-F2).
- Pin `cryptography>=48,<51`. Cognee pins `<51`, and ML-KEM was verified on 50.0.2 (M-F10).
- Commit small and often, and commit any real decision on its own, so each gets an Entire checkpoint. The worktree
  index is shared: commit with a pathspec (`git commit -- <paths>`).

## 4. Architecture and data/control flow
```text
 user ─► buy (CLI, buyer process; the ONLY importer of cognee — 8.5 s import)
          │ 1 recall(task, datasets=[market_listings, incident_log, deals_<tenant>], response_model=HireChoice)
          │      ─► Cognee files in state/cognee/{system,data}  (env set before import, SA2)
          │ 2 GET https://broker/agents/{id}            ── TLS 1.3 X25519MLKEM768 (layer 1, hop 1)
          │ 3 verify card self-signature + TOFU pin + required extension; refusal → remember + re-ask once (SA6)
          │ 4 POST https://broker/agents (own card, idempotent); seal(task) → A2A SendMessage
          ▼
   Broker :9443 (FastAPI/uvicorn TLS): registry = exact-id lookup only (no list/search); refuses plaintext parts;
          │ relays with a keep-alive httpx.AsyncClient; logs {from,to,msg_id,bytes,ms}
          │ 5 POST https://seller/ (layer 1, hop 2; payload still layer-2 ciphertext)
          ▼
   Seller :9444-9446: GET broker/agents/{from} → pin → open → skill → seal reply → JSON-RPC result Message
          ▲ 6 reply relayed back
 buyer: 7 open reply → print result + memory references + timings
        8 rating → remember(outcome, deals_<tenant>) → improve(deals_<tenant>) (≤ 60 s)
 restart → step 1 recalls the rating → different seller
```
- `serve` runs the broker and three sellers in one process: four `uvicorn.Server`s as asyncio tasks. This was
  verified with two servers (SA4).
- The broker and sellers never import Cognee (SA9).

## 5. Cross-domain contracts and owners
| Contract | Owner | Consumers |
|---|---|---|
| Envelope `a2apqc/v1` (§7 crypto) | `a2apqc/envelope.py` | buyer, seller, tests |
| Agent Card, A2A 1.0 (see the note below this table) | `a2apqc/cards.py` | broker, buyer, seller |
| Agent id = card `name` (lowercase slug, unique) | `cards.py` | all |
| A2A wire subset: JSON-RPC 2.0 `SendMessage`; headers `A2A-Version: 1.0` and `A2A-Extensions: urn:a2apqc:e2e:v1`; `Message{messageId, role: ROLE_USER\|ROLE_AGENT, parts, extensions}`; part = `{"data": {"a2apqc": wire}}` (no `kind` field in 1.0) | `a2apqc/a2a.py` | buyer, broker, seller |
| Broker HTTP (detail in §7 broker): `POST /agents`, `GET /agents/{id}`, `POST /relay/{id}`; **no list or search endpoint** | `a2apqc/broker.py` | buyer, seller |
| Datasets `market_listings`, `incident_log`, `deals_acme`, `deals_globex`, `build_decisions`; one recall call site | `a2apqc/memory.py` | buyer, cli |
| State layout `state/{tls,keys,pins,seen,cognee}`; port base | `a2apqc/__init__.py` | all |

Agent Card note:
- Top-level fields: `name`, `description`, `version`, `supportedInterfaces`, `capabilities`, `defaultInputModes`,
  `defaultOutputModes`, `skills`.
- `capabilities.extensions` carries `{uri: "urn:a2apqc:e2e:v1", required: true, params: {x25519, mlkem768, ed25519,
  mldsa65}}`, each value base64.
- `signatures: [{alg: "Ed25519+MLDSA65", ed25519, mldsa65}]` signs the canonical card minus `signatures`. This is
  not JWS; the README says so.
- `supportedInterfaces` item fields are verified against the spec in P2 (SA12).

## 6. Touchpoint map (all new files unless marked)
| File | Purpose | Est. lines | Evidence |
|---|---|---|---|
| `pyproject.toml` | deps `cognee==1.6.13`, `cryptography>=48,<51`, `fastapi`, `uvicorn`, `httpx`, `trustme`, `python-dotenv`; dev `pytest`, `pytest-cov`; markers `live`, `integration` | 30 | M-F1, M-F10, SA5 |
| `.gitignore` (edit) | `+ state/`, `.coverage`, `htmlcov/`, `*.egg-info/` | +4 | C8, MI1 |
| `.env.example` | `LLM_API_KEY=` and `LLM_MODEL=openai/gpt-4o-mini`, no values | 6 | M-F13 |
| `a2apqc/__init__.py`, `__main__.py` | `ROOT`, `STATE`, `PORT_BASE` (env, default 9443), `EXT_URI`, seller table (id → port offset) | 25 | SA1 |
| `a2apqc/envelope.py` | `seal`, `open_`, `ReplayStore`, constants | 130 | pass 2 §3 |
| `a2apqc/cards.py` | `AgentKeys` gen/load (0600), card build/sign/verify, `PinStore` | 100 | pass 2 §4 |
| `a2apqc/tls.py` | `trustme` CA plus combined `server.pem`; `client_context()` (TLS ≥ 1.3, CA file) | 25 | SA5 |
| `a2apqc/a2a.py` | JSON-RPC builders and parsers, `send_message()` | 60 | pass 2 §5 |
| `a2apqc/broker.py` | registry and relay app | 80 | |
| `a2apqc/seller.py` | seller app factory and 3 skills | 80 | |
| `a2apqc/memory.py` | env/.env before `import cognee`; `load_sources`, `ask`, `choose_seller`, `record_outcome`; error mapping; timeouts | 100 | pass 3, SA2, SA3, SA14 |
| `a2apqc/buyer.py` | hire flow, refusal and re-ask, timings | 120 | SA6 |
| `a2apqc/cli.py` | `init, load, ask, serve, buy, probe-tls, bench` | 110 | |
| `data/market_listings.md`, `data/incident_note.md` | the two sample sources | 50 | M1 |
| `scripts/demo.sh` | the AC7 sequence | 30 | |
| `tests/…` | §16 | 380 | |
| `README.md` | setup, demo, submission summary (§9), security notes | 100 | SA15 |

Totals: about 1,050 source, data and doc lines; about 380 test lines; 0 removed.

## 7. Changes per surface
### Core: crypto (layer 2), `envelope.py`
Constants: `V="a2apqc/v1"`, `KEM="X25519+MLKEM768"`, `AEAD="A256GCM"`, `SIG="Ed25519+MLDSA65"`, `MAX_SKEW=300`.
`canon(obj) = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()`.

`seal(sender: AgentKeys, recipient_card: dict, plaintext: bytes) -> dict`:
1. Ephemeral X25519 key; `ss_x = eph.exchange(R.x25519)`.
2. `ss_k, kem_ct = R.mlkem768.encapsulate()`. The return order is `(shared_secret, ciphertext)`, verified.
3. `key = HKDF(SHA256, 32, salt=None, info=b"a2apqc/v1"+epk+kem_ct+R.x25519_raw).derive(ss_x + ss_k)`.
4. Build the header `{v, kem, aead, sig, from, to, msg_id: uuid4, ts: int(time), epk, kem_ct, nonce}`, with binary
   fields in base64url. `aad = canon(header)`.
5. `ct = AESGCM(key).encrypt(nonce, plaintext, aad)`.
6. Sign `aad + ct` with Ed25519 and with ML-DSA-65.
7. Return `{header, ct, sigs}`.

`open_(me: AgentKeys, wire, sender_card, seen: ReplayStore) -> bytes`:
1. `v`, `kem`, `aead` and `sig` must equal the constants.
2. `to` must equal `me.id`.
3. `|now - ts| <= 300`.
4. Both signatures must verify with the sender card's keys. The caller has already pin-checked that card.
5. `msg_id` must not be in `seen`.
6. Derive the key and decrypt.
7. Record `msg_id` in `state/seen/<me>.jsonl`.

Every failure raises `EnvelopeError(reason)`.

### Core: cards and keys, `cards.py`
- `AgentKeys.load_or_create(id)` writes raw keys, base64-encoded, with `os.open(path, O_CREAT|O_WRONLY, 0o600)`.
- `build_card(keys, description, skills, url, e2e=True)` builds the card. `cheapbot` passes `e2e=False`, so its card
  has no extension.
- `sign_card` / `verify_card` sign and check the canonical card minus `signatures`.
- `PinStore(owner)` keeps `state/pins/<owner>.json`, mapping `id → sha256(canon(extension params))`. The first
  verified contact pins the id; a later mismatch raises `PinError`.

### Interfaces: broker, `broker.py`
- `POST /agents` verifies the self-signature (422 if bad). If the id is known with a different key hash it returns
  409; otherwise it stores the card.
- `GET /agents/{id}` returns the card, or 404.
- `POST /relay/{id}`:
  1. The `A2A-Extensions` header must contain `EXT_URI`.
  2. Every part of `params.message.parts` must be exactly `{"data": {"a2apqc": …}}`. Anything else gets 422: the
     broker enforces layer 2.
  3. Forward to the card's interface URL with a module-level `httpx.AsyncClient(verify=client_context())`, which
     keeps connections alive.
  4. Return the seller's JSON-RPC body unchanged.
  5. Log one line: `from`, `to`, `msg_id`, `bytes`, `ms`.
- No `GET /agents` list route.

### Interfaces: sellers, `seller.py` (sample, deterministic; proposal)
| id | Listing claim (in `market_listings.md`) | Skill | Port |
|---|---|---|---|
| `quickdraft` | contract-clause summary, E2E, $0.02 (the cheapest with E2E) | the first 60 characters + "…" (low quality by design) | base+1 |
| `lexisecure` | contract-clause summary + risk flags, E2E, $0.05 | the first sentence + flags for `indemnif`, `terminat`, `confidential`, `liabil` | base+2 |
| `cheapbot` | summaries, $0.01, **no** E2E | named in `incident_note.md` (INC-4471: it wrote an NDA clause to plaintext logs; suspended until it supports E2E) | base+3 |

`POST /` (JSON-RPC `SendMessage`):
1. `GET broker/agents/{header.from}` to fetch the sender's card, then pin-check it.
2. `open_`, then run the skill.
3. `seal` the reply to the sender.
4. Return `{"jsonrpc":"2.0","id":…,"result":{"message":{"messageId":…,"role":"ROLE_AGENT","parts":[{"data":{"a2apqc":…}}],"extensions":[EXT_URI]}}}`.
   Errors go back as a JSON-RPC `error` with a reason string.

`GET /.well-known/agent-card.json` serves the signed card. On startup each seller registers with the broker.

### Interfaces: buyer, `buyer.py`
`async buy(task, tenant, rate=None, comment=None, memory=default)`:
1. `choice, refs = await memory.choose_seller(task, tenant, exclude=[])`. `HireChoice` has `agent_id` (lowercased
   and stripped) and `reason`.
2. Fetch the card from the broker. A 404 means memory proposed an unknown seller: refuse (MI5).
3. Check the card's signature and pin, and that `EXT_URI` is present with `required: true`.
4. If step 2 or step 3 refuses:
   - `memory.record_outcome(tenant, id, task, rating=None, note=f"refused: {reason}")`;
   - `exclude.append((id, reason))`, then go back to step 1, at most once (SA6);
   - if the second choice is refused too, stop with exit 3 and print both reasons.
5. Register the buyer's own card `buyer-<tenant>` (idempotent), seal the task, `POST broker/relay/{id}`, and open the
   reply.
6. Print:
   - the result;
   - "Why this seller (from memory)": `choice.reason`, plus each reference's `dataset_name` and its first 160 chars;
   - timings: recall, seal/open and network.
7. If `rate` is set, or interactively when stdin is a TTY, call `memory.record_outcome(…)`. That remembers the
   outcome, then runs `improve` under a 60 s `wait_for` with a timer. On timeout it prints a warning; the outcome is
   already stored (SA14).

### Runtime and integrations: memory, `memory.py`
At import, **before** `import cognee`:
- `load_dotenv(ROOT/".env")`;
- `os.environ.setdefault("SYSTEM_ROOT_DIRECTORY", str(STATE/"cognee/system"))`;
- `os.environ.setdefault("DATA_ROOT_DIRECTORY", str(STATE/"cognee/data"))`.

This mechanism was proven in SA2.

`load_sources()`:
- Per file, `remember(f"Source: {name}\n\n{text}", dataset_name=ds, self_improvement=False)`.
- Seed `deals_acme` and `deals_globex` with "Deal ledger for tenant <t>."
- Load `data/checkpoint_*.md` into `build_decisions` if present.

`choose_seller(task, tenant, exclude)`:
- This is the **single recall call site** for hiring.
- It calls `recall(prompt, datasets=["market_listings", "incident_log", f"deals_{tenant}"],
  response_model=HireChoice, include_references=True)`, wrapped in `asyncio.wait_for(…, 45)`.
- The prompt policy:
  - only sellers supporting `urn:a2apqc:e2e:v1`;
  - exclude sellers named in an incident, or rated 2 or lower by this tenant;
  - exclude the listed ids, with their reasons;
  - choose the lowest price among the rest.
- **P3 verifies `response_model` live first** (pass 3 §3). If it is not honoured, the fallback is `only_context=True`
  plus a regex over the returned text for a known listing id from `market_listings`. That stays recall-driven.

`record_outcome(tenant, seller, task, rating, note)`:
- `remember("Deal outcome for tenant <t>: seller <s> rated <r>/5 for <task kind>: <note>.",
  dataset_name=f"deals_{tenant}")`, then `improve(dataset=…)` under the 60 s limit.

`ask(question, datasets=None)` calls recall with `include_references=True`.

Error mapping: Cognee's `CogneeValidationError` with "no database/default user found" becomes `MemoryEmpty`. The CLI
prints the load hint and exits 2 (SA3).

### Runtime: TLS, `tls.py`
- `init` runs `ca = trustme.CA()`, `ca.issue_cert("localhost", "127.0.0.1")`, and writes
  `.private_key_and_cert_chain_pem` to `state/tls/server.pem` and `ca.cert_pem` to `state/tls/ca.pem`.
- Servers use `uvicorn.Config(app, host="127.0.0.1", port=p, ssl_certfile=server.pem)`, as verified in SA5.
- `client_context()` is `ssl.create_default_context(cafile=ca.pem)` with `minimum_version=TLSv1_3`.
- `probe-tls` runs `openssl s_client -connect 127.0.0.1:<p> -CAfile state/tls/ca.pem` with stdin set to DEVNULL and
  prints the `Negotiated TLS1.3 group` line. Python 3.14 has no `SSLSocket.group()` (pass 2 F1).

## 8. Data model
- Envelope and card: as in §5 and §7.
- Broker registry: an in-memory dict, rebuilt when the sellers re-register at `serve` start. Buyers register on
  every `buy`.
- Client-side pins and replay sets live in `state/pins/` and `state/seen/` and persist across restarts (C4, C5).
- Cognee datasets are listed in §5; their files live under `state/cognee/` (gitignored).
- Sample data (proposal):
  - `market_listings.md` has three listings: id, skills, price, E2E support and port offset.
  - `incident_note.md` holds INC-4471, dated 2026-11-28: `cheapbot` logged a customer NDA clause in plaintext, and the
    marketplace suspended it pending E2E support.
  - The unique tokens make the success check verifiable.
- No migrations. Reset with `rm -rf state/`, then `init` and `load`.

## 9. Entire: decision story, submission and security
**Decision checkpoint (proposal, U5): `01M9XKH5H5YY585Y41Q11Z83ZR`**, commit `9ed4f3e`, "audit pass 2: two encryption
layers, measured". It sits in this planner's tracked session, and Entire redacted it automatically (SA10, SA11).
- **Tried:** treating "double encryption" and PQC as a transport problem we would have to build.
- **Learned:** this machine's TLS 1.3 stack already negotiates `X25519MLKEM768`, and `cryptography` already ships
  ML-KEM-768 and ML-DSA-65 at about 0.3 ms per message. Cognee needs Python below 3.15.
- **Changed:** layer 2 became an end-to-end envelope against the marketplace broker, with no new dependency. The
  runtime was pinned to Python 3.14, and the hybrid group is proven by a probe.

The implementer may add a build-time decision checkpoint (for example the `response_model` fallback, if it is
needed), committed on its own. Stretch AC10:
1. `entire checkpoint explain 01M9XKH5H5YY585Y41Q11Z83ZR` (the default view).
2. Copy the relevant excerpt to `data/checkpoint_01M9XKH5H5YY585Y41Q11Z83ZR.md`, with the ID on line 1.
3. Run `load`.
4. Run `ask --datasets build_decisions "…"`.

Submission (problem statement, "What to submit"; SA15). The README section, field by field:
- problem solved;
- track (3) and why;
- data sources and Cognee datasets (§5);
- how the agent uses memory at runtime (the hire recall, outcome writes, `improve`, refusal learning);
- how Entire was used: sessions for three planners plus the implementer, checkpoints per phase, and the decision
  checkpoint;
- bonus criteria implemented;
- **Checkpoint highlight: `01M9XKH5H5YY585Y41Q11Z83ZR`** (or the build-time one, if chosen).

Before any push (U2, the user's go):
1. Run `entire checkpoint list --outgoing`.
2. Read `entire checkpoint explain <id> --full` for each outgoing checkpoint. Entire's redaction is on, but review is
   still required. Checkpoints also show the git author name and email.
3. Confirm `git ls-files | grep -E '(^|/)\.env$|^state/'` prints nothing.

## 10. Security, privacy, invariants
- Both layers are hybrid, so confidentiality holds if either X25519 or ML-KEM-768 holds.
- The broker never holds plaintext and refuses plaintext parts.
- Recall proposes ids only. Keys and endpoints come only from the registry and the pins.
- No key material goes into memory, and `.env` and `state/` are never committed.
- Cognee sends remembered text to the LLM provider. Only sample data and outcome sentences are remembered, never
  task plaintext; the README documents this.
- Documented limitations:
  - TOFU pins: first contact is trusted;
  - unauthenticated registration beyond the self-signature plus id pinning at the broker;
  - the demo CA key sits on disk;
  - localhost only;
  - no key rotation.

## 11. Deployment, configuration, compatibility, rollout
- Setup: `/opt/homebrew/opt/python@3.14/bin/python3.14 -m venv .venv && .venv/bin/pip install -e '.[dev]'` (about
  65 s, M-F1). Then `cp .env.example .env` and add the key (U1).
- Environment: `LLM_API_KEY`, `LLM_MODEL` and optionally `A2APQC_PORT_BASE`. No deployment exists, so that step does
  not apply.
- There is one version. A future envelope `v` is refused by design, so mixed versions are not a concern.
- Rollback is a reset to the last green phase commit. State resets with `rm -rf state/`.
- Close-out on greens (SA16): `git -C /Users/pmendez_hrmxgo/orca/projects/A2A_PQC merge --ff-only A2A_PQC`. Pushing
  to the Entire remote, and opening a Trail, each need the user's go.

## 12. Performance and latency
| Path | Baseline (naive) | Chosen | Factor | Measured by |
|---|---|---|---|---|
| Layer-2 crypto per message | pure-Python ML-KEM and ML-DSA (`kyber-py` and `dilithium-py`): ~2 ms KEM + 24 ms sign (research) | native `cryptography`: seal ≈ 0.26 ms, open ≈ 0.12 ms (F3) | **≈ 90–100×** | `bench` (1000 iterations) |
| Relay hop | new TLS connection per request: 1.36 ms | keep-alive: 0.52 ms (SA4) | **2.6× per hop**, 2 hops per buy | `bench` (keep-alive vs new) |
| Hire decision | new process (8.5 s import) + one completion per candidate (3 × 1–2 s) ≈ 12–15 s | one structured recall ≈ 1–2 s warm | **≈ 10×**, bounded by one LLM round trip | timer printed by `buy` |
| Load | `self_improvement=True` on every file | `self_improvement=False`, then `improve` only after ratings | fewer LLM calls | `RememberResult.elapsed_seconds` |

- End to end, 100× is out of reach while one LLM call sits in the hire path. The crypto path reaches about 100×
  against the naive design.
- This is a greenfield build, so it has no regression baseline. Each phase reports the numbers it measured.

## 13. Code size and rejected designs
- **Minimal design:**
  - one flat package;
  - the A2A 1.0 subset written by hand;
  - one crypto dependency;
  - an in-memory broker;
  - a CLI;
  - one combined PEM;
  - `trustme` as the demo CA.
- **Rejected:**
  - `a2a-sdk` 1.4.1: its hello world is about 360 lines, it uses protobuf types, and its 1.x API keeps changing;
  - MLS (draft-chapman) and JWE/HPKE: more code and no hybrid suite;
  - `liboqs-python`, `pqcrypto` and `kyber-py`: native builds or slow, and not needed;
  - custom PQ TLS: OpenSSL already does it;
  - Docker for Cognee MCP: no Docker, and it needs Python 3.13;
  - a web UI;
  - a broker database;
  - `run_in_background` for `improve`: the work is lost when the process exits.
- **Expected size:** about 1,050 lines added, about 380 test lines, 0 removed.

## 14. Invariants
| Id | Invariant | Proof | Kept by |
|---|---|---|---|
| C1 | a (key, nonce) pair never repeats | construction: a fresh ephemeral X25519 key and a fresh encapsulation per message | `test_two_seals_differ` |
| C2 | every header field is bound | construction: aad is the whole header, and the signatures cover aad and ct | parametrised tamper test over every header key, `ct` and each signature |
| C3 | the key depends on both KEM secrets | construction: the input keying material is `ss_x + ss_k` | tests swapping `kem_ct` and `epk` |
| C4 | sender authenticity | refuted without pins (a broker could substitute keys); holds with `PinStore` | substituted-card test |
| C5 | no replay across a restart | refuted with an in-memory seen set; holds with the persisted JSONL | replay after building a new `ReplayStore` |
| C6 | the broker holds no plaintext | construction, plus its plaintext-part refusal | canary test over the `caplog` records and the registry |
| C7 | no downgrade | layer 2: constants, a finite domain. Layer 1: TLS 1.3 minimum, plus the probe | wrong-`v` test; `-m integration` probe test |
| C8 | keys are never committed or remembered | `state/` is gitignored; memory only receives sentences | `git check-ignore` test; memory-argument assertion |
| MI1 | memory survives restarts and a re-created venv | env roots are set before import (SA2) | live restart test |
| MI2 | tenant isolation | the single call site builds `datasets` from the caller's tenant | monkeypatched `cognee.recall` asserts `deals_acme` ∉ globex's call |
| MI3 | Cognee is load-bearing | the broker has no list route and the code holds no seller ids | no-candidate refusal; `GET /agents` returns 404/405; grep test |
| MI5 | recall never picks keys or endpoints | exact-id registry lookup | unknown-id test |
| MI6 | recall never hangs | `wait_for` (45 s for recall, 60 s for `improve`) | sleeping-fake test |
| MI7 | the broker and sellers never import Cognee | module boundaries (SA9) | subprocess `sys.modules` test |
| I-P1 | `.env` is never committed | `.gitignore:1-2` | the pre-push check in §9 |

## 15. Observability
- The broker logs one metadata line per relay.
- `buy` prints the memory references and the timings.
- `probe-tls` prints the negotiated group, and `bench` prints per-operation costs.
- No payloads, keys or `.env` values are ever logged.

## 16. Test and coverage plan
- `tests/test_envelope.py` covers:
  - the round trip;
  - C1, C2, C3 and C5;
  - the wrong recipient;
  - skew over 300 s;
  - a wrong `v` or algorithm.
- `tests/test_cards.py` covers:
  - sign and verify;
  - a tampered card;
  - a pin on first contact, then a mismatch;
  - key file mode 0600;
  - `git check-ignore state/keys/x.json`.
- `tests/test_market.py` drives the broker with `TestClient`; the seller is reached via `httpx.ASGITransport`. It
  covers:
  - exact lookup, and no list route;
  - 409 on a key change;
  - 422 on a plaintext part;
  - the sealed round trip;
  - the C6 canary;
  - the cheapbot card having no extension.
- `tests/test_buyer.py` uses a fake memory object. It covers:
  - the happy path;
  - the unknown-id path, which records the refusal and re-asks;
  - cheapbot refused, then a re-ask that picks another seller;
  - both refused, which exits 3;
  - no candidate;
  - a recall timeout;
  - `MemoryEmpty`, which exits 2.
- `tests/test_memory.py` monkeypatches `cognee.remember`, `cognee.recall` and `cognee.improve` (SA8). It checks:
  - the dataset names and `self_improvement=False` at load;
  - per-tenant dataset lists (MI2);
  - outcome text without key material;
  - the timeout wrappers;
  - the error mapping.
- `tests/test_boundaries.py` checks MI7 in a subprocess and runs the MI3 grep (no seller ids outside `data/`,
  `seller.py` and tests).
- `tests/test_tls_integration.py` (`-m integration`) starts the broker on a free port with TLS in a thread, then
  checks that `openssl s_client` reports `X25519MLKEM768`.
- `tests/test_memory_live.py` (`-m live`) is skipped without `LLM_API_KEY`. It runs `load` in one subprocess and
  `ask` in a new one, and asserts `INC-4471`.

Commands:
- `.venv/bin/python -m pytest -q -m "not live"`
- `.venv/bin/python -m pytest -m "not live" --cov=a2apqc --cov-report=term-missing`

Coverage gate: **85%** on `envelope.py, cards.py, tls.py, a2a.py, broker.py, seller.py, buyer.py, memory.py`.
`cli.py` is reported as indirect (the demo and the live test cover it). Phase reports state the exact percentages.

## 17. Open decisions (for the user; none blocks writing this plan)
- **U1:** the LLM provider and key in `.env`. Proposal: OpenAI, with one key for both LLM and embeddings. This blocks
  only the live steps (SA13).
- **U2:** create the Entire-native repo and remote, review the checkpoints, and push before 16:30.
- **U3:** confirm Track 3.
- **U4:** the stretch order, and whether there is a Snyk account.
- **U5:** the demo checkpoint. Proposal: `01M9XKH5H5YY585Y41Q11Z83ZR`.
- **U6:** whether to run `entire checkpoint explain --generate` for an AI summary. It runs Entire's summariser.

## 18. Phases (implementer clock ≈ 150 min) and cut line
| Phase | Content | Budget | Needs |
|---|---|---|---|
| P0 | Venv on 3.14; `pyproject`; `.gitignore`; `.env.example`; data files; `memory.py` (env-before-import, `load_sources`, `ask`, error mapping); CLI `load` and `ask`; live success check (load, quit, ask `INC-4471`), plus how recall treats an unseeded dataset | 25 min | the key for the live part only (SA13) |
| P1 | Layer 2: `envelope.py`, `cards.py`, `test_envelope`, `test_cards` | 30 min | venv |
| P2 | Layer 1 and A2A: `tls.py`, `a2a.py`, `broker.py`, `seller.py`; `init`, `serve` (port base, fail fast), `probe-tls`; `test_market`, `test_boundaries`, the integration probe; check the `supportedInterfaces` fields against the spec (SA12) | 35 min | P1 |
| P3 | Buyer: `buyer.py`; `choose_seller` (verify `response_model` live first) and `record_outcome`; `buy` with refusal and re-ask; `test_buyer`, `test_memory`; `scripts/demo.sh`; one live fresh-start run of AC7 | 35 min | P2, the key |
| **Cut line** | **P0–P3 is the submission: all five mandatory requirements, both layers, both tenants** | **125 min** | |
| P4 | README submission section (§9), `bench` numbers, coverage run, `entire checkpoint list` check, phase reports | 15 min | P3 |
| Stretch, in order | S1: AC10 excerpt → `build_decisions` (Entire extra credit). S2: one Cognee user per tenant (`create_user`, `user=`). S3: an ontology `.owl` via `ONTOLOGY_FILE_PATH`. S4: `cognee-cli -ui` for the graph view. S5: the Cognee MCP server on `brew install python@3.13`. S6: a Snyk scan. S7: an Entire Trail | remaining | P4; S5–S7 need the user |

Commit at the end of each phase, with a pathspec, so each phase gets its own Entire checkpoint.

Schedule guard:
- If implementation starts after 14:00 PST, drop the stretch items and shrink P4 to the README fields alone.
- Rehearse `scripts/demo.sh` once before 16:15.

## 19. Definition of done
- AC1–AC9 pass, and AC10 is documented.
- `pytest -m "not live"` is green and the live test is green with the user's key.
- The coverage gate holds on the §16 module list.
- `probe-tls` shows `X25519MLKEM768`, and the `bench` numbers are recorded.
- The README has every submission field.
- `git ls-files` lists no `.env` and nothing under `state/`.
- The phase reports are written.
- The lane is merged fast-forward into `main` on greens.
- The push to Entire happens on the user's go, after the checkpoint review.

## 20. Changes from v1 (each linked to the second audit)
| v1 → v2 | Finding | Status |
|---|---|---|
| Ports 8443–8446 → `A2APQC_PORT_BASE`, default 9443, fail fast | SA1 | corrected |
| Post-import `cognee.config.*` → env plus `.env` set **before** `import cognee` | SA2 | corrected |
| Empty-store recall crash → `MemoryEmpty`, exit 2; the unseeded-dataset check moved to P0 live | SA3 | corrected (partly open: needs the key) |
| Relay factor "large" → measured 2.6× per hop; the uvicorn-on-3.14 hybrid group confirmed | SA4 | corrected |
| Separate cert and key files → one combined `server.pem` (`trustme` API verified) | SA5 | corrected |
| Refuse-and-stop → record the refusal in memory, then one re-ask | SA6 | corrected |
| Second tenant was stretch → two tenants in core, with an isolation demo step | SA7 | corrected |
| `memory.py` was indirect-only → unit-tested at the real call site and inside the gate | SA8 | corrected |
| Unstated module boundary → MI7 subprocess test | SA9 | corrected |
| S1 high → downgraded (Entire auto-redaction observed); the pre-push review stays the user's | SA10 | kept as a user step |
| Decision checkpoint unnamed → `01M9XKH5H5YY585Y41Q11Z83ZR`, with tried, learned and changed | SA11 | corrected |
| `supportedInterfaces` fields assumed → verified in P2 | SA12 | open until P2 |
| P0 blocked on the key → P1 and P2 proceed without it | SA13 | corrected |
| `improve` timing unknown → blocking after output, with a 60 s limit; `run_in_background` rejected | SA14 | corrected |
| README fields loose → mirrors "What to submit" one to one, with the checkpoint highlight | SA15 | corrected |
| Close-out ambiguous → fast-forward merge in the main checkout on greens; push and Trail on the user's go | SA16 | corrected |
The second audit found no issue in the envelope design, the dependency set, the requirements mapping or the rejected
designs; v1 stands there.
