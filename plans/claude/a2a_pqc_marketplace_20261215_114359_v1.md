# A2A PQC Marketplace with memory: implementation plan v1 (claude)

- Plan v1, written 2026-12-15 11:44 PST (America/Los_Angeles). Historical draft once v2 exists.
- Repo/worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC`, branch `A2A_PQC`, base `7fb75b8`; main checkout
  `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC` (`main`). Own repository, Entire-native (no GitHub), no remote yet.
- Inputs: handoff `a2a_pqc_marketplace_handoff_20261215_113644.md`; audits `..._platform_audit_20261215_113659.md`
  (pass 1), `..._crypto_audit_20261215_113951.md` (pass 2), `..._memory_audit_20261215_114223.md` (pass 3).
- **User decisions** are marked [USER]; everything else is the planner's **proposal** [PROPOSAL].

## 1. Summary and goals
A local, working prototype of an **agent-to-agent marketplace** where a buyer agent hires third-party seller agents
over the A2A 1.0 protocol, with **two encryption layers**, and where **Cognee memory is the marketplace catalogue and
reputation**: the buyer can only discover, rank and avoid sellers through `cognee.recall`, and it learns from each
deal so that after a restart it hires differently.

Goals
- G1 Meet all five Mandatory Requirements (pass 1 §2) [USER: binding].
- G2 Double encryption, defined concretely [PROPOSAL, pass 2 §2]:
  - Layer 1, transport: TLS 1.3 whose key exchange is the hybrid post-quantum group `X25519MLKEM768`
    (OpenSSL ≥ 3.5 default, measured: pass 2 F1).
  - Layer 2, end-to-end: per-message hybrid KEM (X25519 + ML-KEM-768) → HKDF-SHA256 → AES-256-GCM, signed with
    Ed25519 + ML-DSA-65, opaque to the marketplace broker (pass 2 §3).
- G3 Track 3, Multi-Agent Teams With Shared Memory [PROPOSAL, pass 1 §3].
- G4 Buildable by one implementer in ~150 min with a cut line (§18).
- G5 Performance: crypto+transport per message < 1 ms of CPU; warm hire decision ≈ one LLM round trip (§12).

Non-goals
- Payments, accounts, real vendors, a web UI framework, Docker, GitHub, cloud deploy.
- Standards-track A2A signed cards (JWS) or MLS; key rotation/revocation; multi-host deployment.
- Using a coding-agent LLM inside sellers (sellers are deterministic sample skills).

## 2. User-facing behaviour and acceptance criteria
CLI `python -m a2apqc <command>` from the repo root, venv on Homebrew Python 3.14.

| Id | Behaviour | Acceptance check |
|---|---|---|
| AC1 | `init` creates a demo CA + server cert and every agent's long-term keys under `state/` (gitignored) | files exist, keys 0600; `git status --short` shows nothing under `state/` |
| AC2 | `load` remembers `data/market_listings.md` → dataset `market_listings` and `data/incident_note.md` → `incident_log` (and any `data/checkpoint_*.md` → `build_decisions`) | prints one "Loaded" line per source; M1 |
| AC3 | `ask "<q>" [--datasets ...]` runs `cognee.recall` and prints the answer plus dataset references | after `load`, quit, new terminal: the answer names a detail only in the sample files (problem statement "success check"); M2, M3 |
| AC4 | `serve` starts the broker (`https://127.0.0.1:8443`) and three sellers (`:8444–8446`) over TLS 1.3; sellers register signed Agent Cards with the broker | `probe-tls` prints `Negotiated TLS1.3 group: X25519MLKEM768` for broker and a seller |
| AC5 | `buy "<task>" --tenant acme` recalls a seller choice from memory, verifies the seller card (signature + pin + required extension), sends a sealed A2A `SendMessage` via the broker, opens the sealed reply, prints the result, the **memory behind the choice** (dataset + snippet) and timings | end-to-end run prints result; broker log shows only metadata |
| AC6 | `buy ... --rate N --comment "..."` (or an interactive prompt) remembers the outcome in `deals_<tenant>` and calls `improve` | next `ask`/`buy` recalls the rating |
| AC7 | **Fresh-start demo**: run 1 hires `quickdraft` (cheapest seller without incidents), user rates 1/5 ("truncated the clause"); restart; run 2 of the same task hires `lexisecure` and the printed memory cites the bad rating | demo script `scripts/demo.sh` shows both runs; M3, M5 |
| AC8 | The buyer refuses: unknown seller id from recall; seller card without `urn:a2apqc:e2e:v1`; changed key for a pinned id; tampered or replayed envelope | tests (§16) |
| AC9 | `bench` prints seal/open µs, relayed round-trip ms (keep-alive vs new connection), and the hire recall time | numbers recorded in the phase report |
| AC10 | Entire: one decision checkpoint documented in README (id, tried / learned / changed); stretch: its excerpt loaded as `build_decisions` and answered by `ask` | `entire checkpoint explain <id>` works; `ask --datasets build_decisions "Why ...?"` cites the id |

## 3. Repository conventions the implementation follows
- Greenfield; no existing conventions beyond `.gitignore:1-4`. Flat package `a2apqc/`, tests in `tests/`, sample data
  in `data/`, runtime state in `state/` (gitignored), plans in `plans/claude/`.
- Python 3.14 only: Cognee 1.6.13 requires `<3.15` (pass 3 M-F2). `cryptography>=48,<51` (Cognee pins `<51`; ML-KEM
  verified on 50.0.2, pass 3 M-F10).
- Commit small and often; every commit of agent work becomes an Entire checkpoint. Commit only own paths.

## 4. Architecture and data/control flow
```text
 (user) ── CLI buy ──► Buyer agent (process, Python 3.14, imports cognee)
                         │ 1 recall(task, datasets=[market_listings, incident_log, deals_acme]) ──► Cognee (state/cognee, files)
                         │ 2 GET https://broker/agents/{id}   (TLS 1.3, X25519MLKEM768)            ◄── HireChoice{agent_id, reason}
                         │ 3 verify card sig + TOFU pin + required extension
                         │ 4 seal(task) → A2A SendMessage {parts:[{data:{a2apqc: wire}}]}
                         ▼
                Broker (FastAPI/uvicorn TLS :8443)  registry: exact-id lookup only; relay; logs metadata only
                         │ 5 POST https://seller/  (TLS 1.3 hop 2) — payload still layer-2 ciphertext
                         ▼
                Seller agent (FastAPI TLS :8444-8446): fetch buyer card from broker, pin, open, run skill,
                         seal reply to buyer → JSON-RPC result Message
                         ▲ 6 reply relayed back through broker
 Buyer: 7 open reply → print result + memory references + timings
        8 rating → remember(outcome, deals_acme) → improve(deals_acme)
 Restart → step 1 now recalls the rating → different seller.
```
Processes: `serve` runs broker + 3 sellers in one Python process (`asyncio.gather` of four `uvicorn.Server`s); the
buyer is a separate CLI process (the only importer of Cognee; 8.5 s import, pass 3 M-F1).

## 5. Cross-domain contracts and owners
| Contract | Owner module | Consumers |
|---|---|---|
| Envelope `a2apqc/v1` (header fields, aad, KDF info, sigs) — pass 2 §3 | `a2apqc/envelope.py` | buyer, seller, tests |
| Agent Card (A2A 1.0 fields + extension `urn:a2apqc:e2e:v1` with params `x25519, mlkem768, ed25519, mldsa65` (b64) + `signatures[{alg, ed25519, mldsa65}]` over the canonical card without `signatures`) | `a2apqc/cards.py` | broker (verify on register), buyer, seller |
| Agent id = card `name` (lowercase slug, unique) | `cards.py` | all |
| A2A wire subset: JSON-RPC 2.0 `SendMessage`; headers `A2A-Version: 1.0`, `A2A-Extensions: urn:a2apqc:e2e:v1`; `Message{messageId, role, parts, extensions}` | `a2apqc/a2a.py` | buyer, broker, seller |
| Broker HTTP: `POST /agents` (register signed card; refuses a key change for an existing id), `GET /agents/{id}` (exact), `POST /relay/{id}` (forward JSON-RPC); **no list/search endpoint** | `a2apqc/broker.py` | buyer, seller |
| Memory datasets and call sites (`market_listings`, `incident_log`, `deals_<tenant>`, `build_decisions`) | `a2apqc/memory.py` | buyer, cli |
| State layout `state/{tls,keys,pins,seen,cognee}` | `a2apqc/paths.py` (constants in `__init__` acceptable) | all |

## 6. Touchpoint map (all new files)
| File | Purpose | Est. lines | Audit link |
|---|---|---|---|
| `pyproject.toml` | deps: `cognee==1.6.13`, `cryptography>=48,<51`, `fastapi`, `uvicorn`, `httpx`, `trustme`; dev: `pytest`, `pytest-cov`; pytest markers `live`, `integration` | 30 | pass 3 M-F1, M-F10 |
| `.gitignore` (edit) | add `state/`, `.coverage`, `htmlcov/`, `*.egg-info/` | +4 | pass 2 C8, pass 3 MI1 |
| `.env.example` | `LLM_API_KEY=`, `LLM_MODEL=openai/gpt-4o-mini` (no values) | 6 | pass 3 M-F13 |
| `a2apqc/__init__.py` | paths/constants (`ROOT`, `STATE`, ports, `EXT_URI`) | 20 | |
| `a2apqc/envelope.py` | seal/open, replay store, constants | 130 | pass 2 §3, §6 |
| `a2apqc/cards.py` | key gen/load (0600), card build/sign/verify, pins (TOFU) | 100 | pass 2 §4 |
| `a2apqc/tls.py` | `trustme` CA + server cert to `state/tls/`; client `ssl.SSLContext` (TLS ≥ 1.3, CA file) | 30 | pass 2 F1 |
| `a2apqc/a2a.py` | JSON-RPC request/response builders, `send_message()` over `httpx.AsyncClient` | 60 | pass 2 §5 |
| `a2apqc/broker.py` | registry + relay app | 80 | |
| `a2apqc/seller.py` | seller app factory + 3 sample skills | 80 | |
| `a2apqc/memory.py` | Cognee config (absolute roots), load, ask, choose, record outcome, timeout wrapper | 90 | pass 3 §3, §5 |
| `a2apqc/buyer.py` | hire flow + refusals + timings | 110 | |
| `a2apqc/cli.py` + `a2apqc/__main__.py` | `init, load, ask, serve, buy, probe-tls, bench` | 100 | |
| `data/market_listings.md`, `data/incident_note.md` | sample sources (two distinct sources) | 50 | M1 |
| `scripts/demo.sh` | the fresh-start demo sequence | 25 | AC7 |
| `tests/*` | §16 | 350 | |
| `README.md` | setup, demo, project summary, decision checkpoint, security notes | 90 | submission |
Total ≈ 1,000 source+data lines, ~350 test lines, 0 removed.

## 7. Changes per surface
### Core: crypto (layer 2)
Exactly pass 2 §3. Constants: `V="a2apqc/v1"`, `KEM="X25519+MLKEM768"`, `AEAD="A256GCM"`, `SIG="Ed25519+MLDSA65"`,
`MAX_SKEW=300`. `seal(sender: AgentKeys, recipient_card, plaintext: bytes) -> dict`; `open_(self_keys, wire,
sender_card, seen: ReplayStore) -> bytes`. Canonical JSON = `json.dumps(obj, sort_keys=True, separators=(",", ":"))`.
`ReplayStore` appends `msg_id` to `state/seen/<agent>.jsonl` and loads it on start.

### Core: cards and keys
`AgentKeys` holds X25519, ML-KEM-768, Ed25519, ML-DSA-65 private keys; saved raw/b64 in `state/keys/<id>.json`
with `os.open(..., 0o600)`. Card built per §5 contract; signature over canonical card minus `signatures`. Pins:
`state/pins/<owner>.json` maps `id → sha256(canonical extension params)`; first verified contact pins; mismatch
raises.

### Interfaces: broker
`POST /agents`: verify card self-signature; if id known with a different key hash → 409. `GET /agents/{id}`: 404 if
unknown. `POST /relay/{id}`: require header `A2A-Extensions` ∋ `EXT_URI` and every part to be `{"data": {"a2apqc":
...}}` (refuse plaintext parts with 422 — the broker enforces layer 2); forward with a module-level
`httpx.AsyncClient(verify=ctx)` (keep-alive); log `from, to, msg_id, bytes, ms` only.

### Interfaces: sellers (sample, deterministic) [PROPOSAL]
| id | Listing claim | Skill behaviour | Port |
|---|---|---|---|
| `quickdraft` | contract-clause summary, cheapest E2E seller ($0.02) | returns the first 60 characters + "…" (low quality by design) | 8444 |
| `lexisecure` | contract-clause summary + risk flags ($0.05) | first sentence + flags for `indemnif`, `terminat`, `confidential`, `liabil` | 8445 |
| `cheapbot` | summaries, $0.01, **no** `urn:a2apqc:e2e:v1` | its card omits the extension; listed in `incident_note.md` as having leaked a clause to plaintext logs | 8446 |
Seller `POST /`: parse JSON-RPC `SendMessage`, fetch sender card from broker (`GET /agents/{from}`), pin, `open_`,
run skill, `seal` reply to the buyer, return `{"jsonrpc":"2.0","id":..,"result":{"message":{...}}}`.
`GET /.well-known/agent-card.json` serves the signed card.

### Interfaces: buyer
`buy(task, tenant, rate=None, comment=None)`:
1. `choice, refs, t_recall = await memory.choose_seller(task, tenant)`.
2. `card = GET broker/agents/{choice.agent_id}` (404 → refuse "memory proposed an unknown seller").
3. Verify signature, pin, `EXT_URI` present and `required` → else refuse (and print why).
4. Register own card with the broker (idempotent), seal, `POST broker/relay/{id}`, open reply.
5. Print: result; "Why this seller (from memory)": `choice.reason` + each reference (`dataset_name`, first 160 chars);
   timings (recall, crypto, network).
6. If `rate` (or interactive input when a TTY): `memory.record_outcome(...)`.

### Runtime and integrations: memory
- `configure()`: before any Cognee call, `cognee.config.system_root_directory(str(STATE/"cognee/system"))` and
  `cognee.config.data_root_directory(str(STATE/"cognee/data"))` (absolute paths); load `.env` (Cognee reads cwd `.env`).
- `load_sources()`: for each source, `await cognee.remember(f"Source: {name}\n\n{text}", dataset_name=ds,
  self_improvement=False)`; also seed `deals_acme` with "Deal ledger for tenant acme." so the dataset exists.
- `choose_seller(task, tenant)`: single call site; `datasets=[ "market_listings", "incident_log", f"deals_{tenant}"]`;
  `response_model=HireChoice` (pydantic: `agent_id: str`, `reason: str`), `include_references=True`; wrapped in
  `asyncio.wait_for(..., 45)`; prompt states the policy: "only sellers that support urn:a2apqc:e2e:v1; exclude
  sellers named in an incident or rated 2 or lower for this tenant; among the rest choose the lowest price".
- `record_outcome(tenant, seller, task, rating, comment)`: `remember("Deal outcome for tenant acme: seller
  quickdraft rated 1/5 for contract-clause summary: truncated the clause.", dataset_name=f"deals_{tenant}")` then
  `improve(dataset=f"deals_{tenant}")`.
- `ask(question, datasets=None)`: recall with `include_references=True`, print `text` + `dataset_name` per entry.

### Runtime: TLS
`init` → `trustme.CA()`; `ca.issue_cert("localhost", "127.0.0.1")`; write `ca.pem`, `server.pem`, `server.key`.
Servers: `uvicorn.Config(app, host="127.0.0.1", port=p, ssl_certfile=..., ssl_keyfile=...)`. Client context:
`ssl.create_default_context(cafile=ca.pem)`, `minimum_version = TLSv1_3`. `probe-tls`: run
`openssl s_client -connect 127.0.0.1:<port> -CAfile state/tls/ca.pem` with stdin closed and print the
`Negotiated TLS1.3 group` line (Python 3.14 cannot report the group; pass 2 F1).

## 8. Data model
- Envelope and card: §5/§7. No database. Broker registry: in-memory dict, rebuilt by seller registration at `serve`
  start (sellers re-register; buyer registers per `buy`).
- Cognee datasets: pass 3 §3 table. Cognee files under `state/cognee/` (gitignored).
- Sample data files [PROPOSAL content]: `market_listings.md` (three listings with id, skills, price, E2E support,
  endpoint port); `incident_note.md` (INC-4471, 2026-11-28: `cheapbot` wrote a customer NDA clause to plaintext logs;
  marketplace suspended it pending E2E support). Unique tokens (`INC-4471`) make the success check verifiable.
- No migrations (greenfield). Recovery = `rm -rf state/` then `init`, `load`.

## 9. Security, privacy, invariants
- Two layers as §1 G2. Both hybrid: confidentiality holds if either X25519 or ML-KEM-768 holds.
- The broker never holds plaintext (C6) and refuses plaintext parts. Recall proposes ids; keys/endpoints come only
  from the registry + pins (C8/MI5). No secrets in memory (MI4). `.env`, `state/` never committed (I-P1, C8).
- Cognee sends remembered text to the LLM provider: only sample data and outcome sentences, never task payloads'
  ciphertext/keys; documented in README.
- Known limitations (documented, not fixed): TOFU pinning (first contact trusted); localhost-only; registration
  unauthenticated beyond card self-signature and id pinning; demo CA private key on disk.
- **S1 (pass 1 §5):** a planner transcript contains local Orca hook tokens; every checkpoint must be inspected with
  `entire checkpoint explain <id> --full` before any push; the demo's decision checkpoint must come from a clean
  session or be redacted.

## 10. Deployment and configuration
- No deployment; local demo only. `/opt/homebrew/opt/python@3.14/bin/python3.14 -m venv .venv &&
  .venv/bin/pip install -e '.[dev]'` (~65 s for Cognee, pass 3 M-F1).
- `.env` (never committed) from `.env.example`: `LLM_API_KEY` [USER provides], `LLM_MODEL=openai/gpt-4o-mini`.
- Ports 8443–8446 on 127.0.0.1.

## 11. Compatibility, rollout, rollback
- Greenfield, single version: no mixed-version concerns except the envelope `v` field (a future `v2` is refused,
  explicit by design).
- Rollout = local demo; rollback = `git revert` / reset to the last green checkpoint commit; state reset = `rm -rf state/`.

## 12. Performance and latency
| Path | Baseline (naive design) | Chosen | Expected factor | Measured by |
|---|---|---|---|---|
| Layer-2 crypto per message | pure-Python ML-KEM/ML-DSA (`kyber-py`/`dilithium-py`: ~2 ms KEM + 24 ms sign, research report) | `cryptography` native: seal ≈ 0.26 ms, open ≈ 0.12 ms (pass 2 F3) | ≈ 90–100× | `bench` (1000 iterations) |
| Relay round trip | new TLS connection per message | keep-alive `httpx.AsyncClient` in buyer and broker | handshake amortised; measured | `bench --naive` vs default |
| Hire decision | new process + 8.5 s import + one completion per candidate (3 × 1–2 s) ≈ 12–15 s | one structured recall ≈ 1–2 s warm | ≈ 10× (bounded by one LLM round trip) | timer printed by `buy` |
| Load | `self_improvement=True` per file | `self_improvement=False` at load, `improve` only after ratings | fewer LLM calls | `RememberResult.elapsed_seconds` |
100x end-to-end is out of reach while one LLM call sits in the hire path; the crypto path reaches ~100x against the
naive baseline. No regression is possible (greenfield), but each phase reports its numbers.

## 13. Code size
Minimal design: one flat package, hand-rolled A2A subset, one crypto dependency, in-memory broker, CLI only.
Rejected: `a2a-sdk` 1.4.1 (hello world ~360 lines, protobuf types, 1.x API churn); MLS (draft-chapman) and
JWE/HPKE (no hybrid suite, more code); `liboqs-python`/`pqcrypto`/`kyber-py` (native build or slow; unnecessary);
custom PQ TLS (OpenSSL already does it); Docker Cognee MCP (no Docker; 3.13 interpreter); a web UI (CLI +
optional `cognee-cli -ui`); a broker database. Expected: ~1,000 lines added (source+data+docs), ~350 test lines,
0 removed.

## 14. Invariants
| Id | Invariant | Proof | Kept by |
|---|---|---|---|
| C1 | (key, nonce) never repeats | construction: fresh eph X25519 + fresh ML-KEM encaps per message | test_two_seals_differ |
| C2 | every header field bound | construction: aad = whole header; sigs over aad‖ct | parametrised tamper test |
| C3 | key depends on both KEM secrets | construction: ikm = ss_x ‖ ss_k | swap `kem_ct` / `epk` tests |
| C4 | sender authenticity | needs pins (refuted without: broker key substitution) | substituted-card test |
| C5 | no replay across restart | needs persisted seen-set (refuted in-memory only) | replay-after-reload test |
| C6 | broker holds no plaintext | construction + broker refuses plaintext parts | canary test over broker logs/state |
| C7 | no downgrade | layer 2 constants (finite domain); layer 1 `minimum_version=TLSv1_3` + probe | wrong-`v` test; `probe-tls` integration test |
| C8 | keys never committed or remembered | `.gitignore` `state/`; memory receives only sentences | `git check-ignore` test; memory-fake assertion |
| MI1 | memory survives restart and re-venv | absolute roots under `state/cognee/` (refuted with defaults) | live restart test |
| MI2 | tenant isolation | single recall call site builds `datasets` from the caller's tenant | fake-memory assertion |
| MI3 | Cognee load-bearing | broker has no list endpoint; no seller ids in code | no-candidate refusal test; grep test |
| MI5 | recall cannot pick keys/endpoints | exact-id registry lookup | unknown-id test |
| MI6 | recall cannot hang | `asyncio.wait_for` | sleeping-fake test |
| I-P1 | `.env` never committed | `.gitignore:1-2` | README pre-push check |

## 15. Observability
One structured log line per broker relay (`from, to, msg_id, bytes, ms`); buyer prints timings and memory references;
`probe-tls` prints the negotiated group; `bench` prints per-op costs. No payload logging anywhere.

## 16. Test and coverage plan
- `tests/test_envelope.py`: round trip; C1; C2 (each header key mutated, `ct` flipped, each sig flipped); C3; C4;
  C5 (new `ReplayStore` on the same file); wrong recipient; skew > 300 s; wrong `v`/alg.
- `tests/test_cards.py`: sign/verify; tampered card; pin TOFU then mismatch; key file mode 0600; `git check-ignore
  state/keys/x.json` succeeds.
- `tests/test_market.py` (FastAPI `TestClient` for the broker; seller reached through `httpx.ASGITransport`):
  exact lookup, `GET /agents` not found; register key change → 409; relay refuses plaintext part; full sealed
  round trip; canary absent from broker log records and registry.
- `tests/test_buyer.py` (FakeMemory): happy path; unknown id refused; missing extension (`cheapbot`) refused;
  no-candidate refusal; datasets list = own tenant only; `record_outcome` receives no key material; recall timeout.
- `tests/test_tls_integration.py` (`-m integration`): start broker under uvicorn TLS on a free port in a thread,
  `openssl s_client` → `X25519MLKEM768`.
- `tests/test_memory_live.py` (`-m live`, skipped without `LLM_API_KEY`): `load` in a subprocess, `ask` in a new
  subprocess, assert `INC-4471` in the answer.
- Commands: `.venv/bin/python -m pytest -q -m "not live"`; coverage
  `.venv/bin/python -m pytest -m "not live" --cov=a2apqc --cov-report=term-missing`; gate **85%** on
  `envelope.py, cards.py, broker.py, seller.py, buyer.py, a2a.py, tls.py`; `memory.py` and `cli.py` are covered by
  the live test and the demo run, reported as indirect.

## 17. Open decisions
- U1 [USER] LLM provider and key in `.env` (proposal: OpenAI, one key). Blocks live parts of P0 and P3.
- U2 [USER] Create the Entire-native repo, add the remote, review checkpoints (S1), push before 16:30.
- U3 [USER] Confirm Track 3 (proposal).
- U4 [USER] Stretch order and Snyk account.
- U5 [USER] Which decision checkpoint to demo (proposal: an implementation-time decision committed on its own;
  fallback: the pass-2 audit checkpoint after `--full` review/redaction).

## 18. Phases (implementer clock ≈ 150 min) and cut line
| Phase | Content | Budget | Prereq |
|---|---|---|---|
| P0 | Bootstrap: venv 3.14, `pyproject`, `.gitignore`, `.env.example`, data files, `memory.configure/load/ask`, CLI `load`/`ask`; live success check (load, quit, ask) | 25 min | U1 |
| P1 | Layer 2: `envelope.py`, `cards.py`, tests C1–C5, C8 | 30 min | P0 venv |
| P2 | Layer 1 + A2A: `tls.py`, `a2a.py`, `broker.py`, `seller.py`, `serve`, `probe-tls`, market tests | 35 min | P1 |
| P3 | Buyer: `buyer.py`, `memory.choose_seller/record_outcome`, `buy`, refusals, buyer tests, `scripts/demo.sh`, live fresh-start run | 35 min | P2, U1 |
| **Cut line** | **P0–P3 = the submission (all five mandatory requirements, both layers)** | 125 min | |
| P4 | Submission pack: README (project summary, track, datasets, runtime memory use, Entire use, bonus list), decision checkpoint section, `bench` numbers, coverage run | 15 min | P3 |
| Stretch (in order) | S1 checkpoint excerpt → `build_decisions` + `ask` (bonus "explains its own development"); S2 per-tenant Cognee users + second tenant; S3 ontology `.owl` via `ONTOLOGY_FILE_PATH`; S4 `cognee-cli -ui`; S5 Cognee MCP on python@3.13; S6 Snyk; S7 Entire Trail | remaining | P4 |
Commit at the end of each phase (and at any real decision) so each gets its own Entire checkpoint.

## 19. Definition of done
- AC1–AC9 pass; AC10 documented; tests green (`-m "not live"`), live test green with the user's key; coverage gate
  met on the listed modules; `probe-tls` shows `X25519MLKEM768`; `bench` numbers recorded; README complete;
  `git ls-files` contains no `.env` and nothing under `state/`; phase reports in `plans/claude/` (or the
  implementer's folder per handoff); lane branch merged to `main` locally on greens; push to Entire = user's go
  after the S1 checkpoint review.
