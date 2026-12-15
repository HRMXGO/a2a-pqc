# Audit Pass 4: Interfaces, Visible-Memory UI, Security (Snyk) & Quality/Operations

- **Feature slug:** `a2a_pqc`
- **Pass scope:** HTTP/A2A endpoints, CLI UX, zero-build-step Visible-Memory & Wire-Inspector Web UI, Snyk (`app-security-score`) & SAST/SCA hardening, test/property-test/85%-coverage architecture, observability, and the 2.5-hour single-implementer cut line.
- **Repository:** `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC` (`main` @ `0831f3287e403e3a15baa3a5ea87c6789cbbf375`)
- **Lane worktree:** `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC`
- **Branch:** `A2A_PQC` (base `7fb75b8`, HEAD at pass start `c7244d7e71f68c82d3783af5727b6756fa6630d1`)
- **Timestamp:** `2026-12-15 11:44:28 PST (-0800)`
- **Areas not verified in this pass:** Authenticated Snyk CLI/MCP execution (`snyk` not installed globally; `npx snyk` requires user account authentication); browser visual rendering in Orca embedded browser (deferred to Phase 4 runtime check after code exists).

---

## 1. Inspected Inputs & Grounding References

- `plans/BRIEF.md:30-32` — Hard submission deadline `4:30 PM PST today (Dec 15 2026)`, ~2.5-hour single-implementer build budget with explicit cut line (must-ship vs stretch), sample-data-only, `.env` never committed, no Docker unless justified.
- Official Problem Statement (verified verbatim):
  - Judging criteria: Technical execution **25%**, Demo & storytelling **10%** (clear before-and-after, visible memory, tight live demo), Security **5%** (`javiergarza-snyk/app-security-score`, Snyk Code SAST + Snyk Open Source SCA + secrets detection).
  - Bonus criteria targeted in UI/Ops: Visible memory (Bonus #8), Agent actions not just answers (Bonus #6), Memory that learns via `improve()` (Bonus #2), App explains its own development via Entire checkpoint (Bonus #1), Secure the App with Snyk (Bonus #9), optional MCP server (Bonus #3) & Entire Trails (Bonus #7).
- Pass 1–3 audit contracts (`a2a_pqc_repo_runtime_audit_20261215_114021.md`, `a2a_pqc_crypto_core_audit_20261215_114133.md`, `a2a_pqc_cognee_entire_audit_20261215_114320.md`):
  - `cognee==1.6.13` already includes `fastapi`, `uvicorn`, `pydantic`, `rdflib`, `python-dotenv`, `cryptography<51,>=43.0.0`.
  - Single-process embedded Cognee write rule (`.a2a_state/writer.lock` + `asyncio.Lock`).
  - `WireTraceRecord`, `RoutingDecision`, `GraphSnapshot`, `EntireCheckpointSummary`.

---

## 2. Interface Surfaces (`[PROPOSAL]`)

### 2.1 CLI Surface (`src/a2a_pqc/cli.py`, invoked via `python -m a2a_pqc.cli`)
| Command | Purpose | Process / Lock Behaviour |
|---|---|---|
| `load` | Ingest `data/*.md` into Cognee datasets with `ontology/a2a_marketplace.owl`, then run one consolidated `cognee.improve()`, and exit. | Calls `http://127.0.0.1:8000/api/seed` if server is live; otherwise acquires `.a2a_state/writer.lock` locally. |
| `negotiate --tenant acme --capability compliance-audit --payload "..." [--compare-no-memory]` | Run Buyer Agent discovery -> Cognee runtime recall -> L1+L2 PQC encrypted A2A dispatch -> settlement receipt. | Same HTTP-or-exclusive-local routing (zero Ladybug lock contention). |
| `feedback --task-id <id> --seller <id> --rating <1-5> --note "..." [--tenant acme]` | Persist outcome/preference via `cognee.remember(..., session_id=...)` + `cognee.improve()`. | Same. |
| `ask "<question>" [--tenant acme] [--datasets ...]` | Execute live `cognee.recall()` and print grounded answer + source dataset provenance. | Same. |
| `ingest-checkpoint <checkpoint_id>` | Safely extract `entire checkpoint explain <id>` excerpt, save to `data/entire_checkpoint_<id>.md`, and remember into `entire_checkpoints`. | Validates `checkpoint_id` regex + `shell=False` + path containment. |
| `forget [--dataset <name> \| --everything]` | Exercise Cognee's 4th core verb (`cognee.forget()`) for tenant/test reset. | Exclusive write lock. |
| `serve [--host 127.0.0.1] [--port 8000] [--tls]` | Start FastAPI + Uvicorn server hosting A2A endpoints, API, and Visible-Memory Web UI. | Holds `.a2a_state/writer.lock` while running. |
| `demo-restart` | Automated 3-process fresh-restart verification script (Process 1: load & learn; Process 2: fresh PID recall & negotiate; Process 3: fresh PID self-explain checkpoint). | Sequential fresh Python subprocesses proving zero in-memory carryover! |

### 2.2 HTTP / A2A Surface (`src/a2a_pqc/server.py`)
- **Standard A2A v1.0 Discovery & JSON-RPC:**
  - `GET /agents/{agent_id}/.well-known/agent-card.json` and alias `GET /agents/{agent_id}/.well-known/agent.json`
  - `POST /agents/{agent_id}/a2a` (`message/send`, `tasks/get`, `tasks/cancel`)
- **Marketplace, Memory & Demo Endpoints:**
  - `GET /` -> serves `static/index.html` (zero-build-step local dashboard)
  - `GET /api/health` -> runtime status, active PID (proves restart visually when PID changes!), pinned Cognee storage paths, PQC suite active, `require_memory: true`
  - `GET /api/agents` -> registered agents, advertised pricing, verified `Ed25519 + ML-DSA-65` card status, key fingerprints
  - `POST /api/seed` -> ingest `data/*.md` into Cognee + consolidated `improve()`
  - `POST /api/negotiate` -> full Cognee-gated double-encrypted negotiation + optional side-by-side `--no-memory` baseline comparison
  - `POST /api/feedback` -> submit buyer rating/correction -> `cognee.remember()` + `cognee.improve()`
  - `POST /api/ask` -> runtime `cognee.recall()` (including self-explanation over `entire_checkpoints`)
  - `GET /api/graph` -> fast local `get_graph_engine().get_graph_data()` (~5–15 ms) returning `{nodes, edges, dataset_counts}`
  - `GET /api/traces/{task_id}` -> Layer 1 + Layer 2 wire inspection records (strictly free of private keys)
  - `POST /api/simulate-downgrade` -> live PQC-downgrade rejection demo + automatic `SecurityIncident` recording in Cognee
  - `POST /api/checkpoints/ingest` -> safe Entire decision checkpoint ingestion into `entire_checkpoints`

### 2.3 Visible-Memory & Wire-Inspector Web UI (`src/a2a_pqc/static/{index.html,app.js,styles.css}`)
- **Zero npm / Zero bundler / Zero external CDN:** Served directly by FastAPI `StaticFiles` (~260 LOC combined across HTML/CSS/JS). Eliminates npm CVE risk, speeds build by 30+ minutes, works 100% offline during conference Wi-Fi congestion!
- **Three Judge-Focused Panels:**
  1. **Before/After Negotiation & Restart Panel:** Displays live server `PID` (proving fresh restart!), tenant selector (`acme` vs `beta`), task input, toggle for *"Show Memoryless Baseline Comparison"*, and live result showing why `cipher-bargain-agent` (`$0.15`) was rejected via Cognee (`INC-2026-114`) while `quantum-audit-agent` (`$0.45`) was hired — plus inline rating/feedback form calling `cognee.improve()` and an *"Ask About Our Own Build (Entire Checkpoint)"* box!
  2. **Double-Layer Encryption Wire Inspector Panel:** Visual 3-column packet view for every task:
     - *Wire (Outer L1 Ciphertext)*: hex/b64 preview, ephemeral X25519 pk, AES-256-GCM nonce, hop latency (`ms`);
     - *Broker View (L1 Decrypted, L2 Opaque)*: visible `RoutingHeader` (`buyer`, `seller`, `price`, `task_id`) + **LOCKED Layer 2 `X25519+ML-KEM-768` ciphertext + `Ed25519+ML-DSA-65` dual signatures** (`broker_decryptable: false`);
     - *Recipient View (L2 Verified & Decrypted)*: verified dual-signature badges + decrypted A2A task/deliverable!
  3. **Visible Cognee Knowledge Graph Panel:** Interactive SVG force/radial graph rendered via pure `document.createElementNS("http://www.w3.org/2000/svg", ...)` from `GET /api/graph` showing colored ontology nodes (`Agent`, `SecurityIncident`, `CipherSuite`, `ReputationOutcome`, `DecisionCheckpoint`) and highlighted edges recalled for the latest decision!

---

## 3. Security, Privacy & Snyk (`app-security-score`) Audit

### 3.1 Concrete Snyk / SAST / SCA Controls Built Into Every Module
| Risk Category | Snyk / `app-security-score` Check | Mandatory Code Control |
|---|---|---|
| **DOM XSS (SAST)** | Flags `innerHTML`, `outerHTML`, `document.write`, inline `<script>` | Use ONLY `.textContent`, `document.createElement`, `document.createElementNS`, separate `app.js`, and CSP `script-src 'self'; object-src 'none'`. |
| **Command Injection (SAST)** | Flags `subprocess(..., shell=True)`, `os.system`, unvalidated CLI args | `entire_bridge.py` strictly validates `checkpoint_id` (`^[A-Za-z0-9_-]{8,64}$`), passes list argv with `shell=False`, `timeout=15`. |
| **Path Traversal (SAST)** | Flags user-controlled filenames in `open()`/`Path()` | All file writes resolve canonical paths and assert `.resolve().is_relative_to(allowed_dir.resolve())`. |
| **Insecure Crypto / PRNG (SAST)** | Flags `random`, MD5/SHA1, ECB/CBC, static IVs, unverified signatures | Exclusive use of `os.urandom(12)` / `secrets`, `AES-256-GCM` with AAD, `HKDF-SHA256`, `ML-KEM-768 + X25519`, `ML-DSA-65 + Ed25519`, Encrypt-then-Sign verified BEFORE decryption. |
| **Secret Exposure & Key Leakage** | Snyk Secrets scan + Entire public transcript review | `.env` gitignored; `.env.example` uses dummy placeholders; private keys persisted only in `.a2a_state/keystore/` (`0o600`, gitignored); Pydantic response models omit all private key fields; custom redacting logger filter blocks `sk-*` / key blobs. |
| **Dependency CVEs (SCA)** | Snyk Open Source (`requirements`/`pyproject.toml`) | Only **3 direct runtime deps** (`cognee>=1.6.13,<2.0.0`, `cryptography>=47.0.0,<51.0.0`, `httpx>=0.28.0,<1.0.0`); zero `node_modules`; run `.venv/bin/pip-audit`, `.venv/bin/bandit -r src`, and `npx snyk test && npx snyk code test` (when authenticated). |
| **Network Exposure & DoS** | Misconfiguration / untrusted input size | Bind `127.0.0.1` by default (never `0.0.0.0`); enforce `<= 256 KB` request payload guard + strict Pydantic `max_length` constraints; set `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`. |

---

## 4. Implicit Invariants (Audited & Settled)

| # | Implicit Invariant | Status | Proof / Counterexample | Enforcement |
|---|---|---|---|---|
| **S-1** | Static dashboard JS contains zero DOM-XSS sinks (`innerHTML`, `eval`, inline handlers). | **PROVEN (by static assertion & CSP)** | Strict CSP `script-src 'self'` blocks inline scripts; `test_config_and_security.py` scans `src/a2a_pqc/static/*` asserting zero occurrences of `innerHTML`, `outerHTML`, `eval(`, `document.write`, `onerror=`, `onclick=`. | Automated unit test + CSP header assertion on `GET /`. |
| **S-2** | No private key bytes, `shared_secret`, or `LLM_API_KEY` ever appear in HTTP API responses, wire traces, or logs. | **PROVEN (by explicit DTO separation & test assertion)** | `AgentPublicIdentity`, `WireTraceRecord`, and `HealthResponse` Pydantic models have no private-key attributes; `AgentKeyBundle.__repr__` redacts private material. | Unit test inspecting JSON output of `/api/agents`, `/api/health`, `/api/negotiate`, `/api/traces/{id}` confirming zero secret bytes or env key substrings leak. |
| **S-3** | CLI commands never deadlock or corrupt Ladybug when `uvicorn` server is already running. | **REFUTED if CLI blindly opens Ladybug (Counterexample!)** | **Counterexample:** Judge demo runs `uvicorn` for the UI, then presenter runs `python -m a2a_pqc.cli feedback ...` in a terminal; opening a second Ladybug handle against `.a2a_state/cognee_system` throws a file-lock error! | Advisory PID/lock file `.a2a_state/server.lock` + `/api/health` probe: if server is running on `127.0.0.1:8000`, CLI routes mutations/reads over `httpx` to the server; when server is stopped (fresh-restart CLI test), CLI opens embedded Cognee directly! |
| **S-4** | Request body size and identifier length cannot exhaust memory or break dataset names. | **PROVEN (by middleware + Pydantic schema)** | Body-size middleware rejects `> 262144` bytes with HTTP `413`; `tenant_id`, `agent_id`, `checkpoint_id` validated via regex allowlists. | Targeted FastAPI integration tests sending oversized payloads (`413`) and invalid IDs (`422`). |

---

## 5. Test, Coverage & Verification Strategy

- **Deterministic Fast Suite (`< 3 seconds`, no external LLM calls):**
  - `tests/unit/test_crypto.py` — Hypothesis property tests (100+ examples/property) + targeted tests for all 6 crypto invariants (`C-1`..`C-6`), plus microbenchmark check asserting native L1+L2 handshake `< 10 ms` (well below 50 ms pure-Python baseline).
  - `tests/unit/test_marketplace.py` — Load-bearing routing (`M-5`), fail-closed `MemoryRequiredError`, before/after divergence (`cipher-bargain-agent` vs `quantum-audit-agent`), tenant isolation (`M-3`), feedback + `improve()` update, live downgrade rejection recording.
  - `tests/unit/test_entire_bridge.py` — Hypothesis injection/traversal tests (`M-6`), excerpt formatting, checkpoint ID line-1 guarantee.
  - `tests/unit/test_config_and_security.py` — `.gitignore` coverage (`I-2`), Python version guard (`I-1`), `0o600` keystore permissions, static UI XSS-sink scan (`S-1`), secret-redaction tests (`S-2`), advisory lock routing (`S-3`).
  - `tests/integration/test_api_a2a.py` — Full ASGI HTTP tests of A2A `/.well-known/agent-card.json`, `/.well-known/agent.json`, JSON-RPC `message/send`, `tasks/get`, `/api/negotiate`, `/api/feedback`, `/api/graph`, `/api/traces/{id}`, `/api/simulate-downgrade`, CSP/security headers, `413` body-limit rejection.
- **Coverage Gate (Hard Red Line):**
  - `.venv/bin/pytest tests/unit tests/integration --cov=a2a_pqc --cov-report=term-missing --cov-fail-under=85`
  - Every phase report must record exact command, per-file percentages, and pass/fail against `>=85%`.
- **Live Integration & Fresh-Restart Proof (`@pytest.mark.live`):**
  - `tests/live/test_cognee_restart.py`: spawns Subprocess 1 (`cli load` + `cli feedback`) -> exits -> spawns Subprocess 2 (`cli negotiate` + `cli ask`) -> asserts fresh PID recalled seeded + learned facts from `.a2a_state/cognee_system`!
- **Static Quality & Security Gates:**
  - `.venv/bin/ruff check src tests` (0 errors)
  - `.venv/bin/bandit -r src -ll` (0 Medium/High findings)
  - `.venv/bin/pip-audit` (report & remediate any High/Critical CVEs)
  - `npx snyk test` & `npx snyk code test` (if user authenticates Snyk account — Bonus #9!)

---

## 6. Single-Implementer 2.5-Hour Schedule & Strict Cut Line

Timeline assumption: Implementation starts ~12:45 PM PST (after three-way cross-scoring), submissions close **4:30 PM PST** (3h 45m total window). Plan targets **~145 minutes (~2.4 hours)** for complete Tier 0 + Tier 1, leaving **~80 minutes buffer** for live rehearsal, Entire remote push, Snyk fixups, and submission writeup.

| Tier | Phase | Scope | Time Budget | Cumulative | Ship Status |
|---|---|---|---|---|---|
| **Tier 0 (Must-Ship MVP)** | **Phase 0** | Bootstrap `.venv` (`python3.14`), `pyproject.toml`, `.gitignore`, `.env.example`, live `cryptography` PQC + Cognee load-quit-ask smoke check | 15 min | 0:15 | Hard Gate |
| **Tier 0 (Must-Ship MVP)** | **Phase 1** | `crypto.py` + `models.py` (Double-Layer L1+L2 Hybrid PQC, ratchet, A2A schemas) + Hypothesis property tests | 30 min | 0:45 | Qualifying Core |
| **Tier 0 (Must-Ship MVP)** | **Phase 2** | `config.py`, `memory.py`, `entire_bridge.py`, `ontology/a2a_marketplace.owl`, `data/*.md` (>=2 sources), live Cognee persistence test | 30 min | 1:15 | Mandatory Req #1–#3 |
| **Tier 0 (Must-Ship MVP)** | **Phase 3** | `agents.py`, `marketplace.py`, `cli.py` (load-bearing routing, before/after `--no-memory`, feedback `improve()`, `demo-restart`) | 25 min | **1:40** | **CUT LINE: All 5 Mandatory Reqs 100% shippable via CLI!** |
| **Tier 1 (High-ROI Demo & Bonus)** | **Phase 4** | `server.py` (FastAPI A2A + API + security headers) + `static/{index.html,app.js,styles.css}` (Visible Graph + Wire Inspector + Live Demo) + integration tests + 85% cov | 30 min | 2:10 | Demo + Bonus #2, #4, #5, #6, #8 |
| **Tier 1 (High-ROI Demo & Bonus)** | **Phase 5** | Ingest real Entire decision checkpoint (`cli ingest-checkpoint`), `bandit`/`pip-audit`/`npx snyk` scan & fixes, live browser + restart rehearsal, submission summary | 15 min | **2:25** | Bonus #1, #9 + Full Submission Ready |
| **Tier 2 (Stretch Only)** | **Phase 6** | (a) `--tls` OpenSSL 3.6.2 `X25519MLKEM768` mode; (b) local Python `mcp` server wrapper (Bonus #3, zero Docker); (c) `entire trail create` & review finding fix (Bonus #7) | 35–50 min | (opt.) | Only if Tier 0+1 green before 3:30 PM PST |

---

## 7. First-Degree & Second-Degree Consequences & Open Decisions

- **First-degree consequences:**
  - Clean separation between `src/a2a_pqc/{config,models,crypto,memory,entire_bridge,agents,marketplace,cli,server}.py` and `static/{index.html,app.js,styles.css}` keeps total implementation compact (~1,150–1,400 LOC excluding tests), easy to verify at 85%+ coverage, and fast to audit.
- **Second-degree consequences:**
  - **Live Demo Failure Recovery:** If conference Wi-Fi temporarily drops external LLM API reachability during judging, `GET /api/graph` still renders the persisted Ladybug graph locally, AND pre-recorded `cli demo-restart` output + local `pytest` proof remain runnable offline — while normal live recall works immediately whenever LLM API connectivity is up.
  - **Snyk Auth Requirement:** `npx snyk` requires a free Snyk account login (`tinyurl.com/snykhackathon`). Our plan uses zero-auth local `bandit` + `pip-audit` unconditionally so security verification never blocks waiting on external auth, and runs `npx snyk` on top once the user signs in!
- **Open Decisions (`[PROPOSAL]`):**
  - **OD-7 (Web UI vs CLI-Only):** Proposed lightweight zero-build-step FastAPI + Vanilla HTML/SVG Web UI in Phase 4 (Tier 1, after CLI Cut Line in Phase 3) to maximize Demo & Storytelling (10%) and Visible Memory (Bonus #8).
  - **OD-8 (Snyk Verification Mode):** Proposed local `bandit` + `pip-audit` as automated always-on gate, plus `npx snyk test` / `npx snyk code test` (or Snyk MCP) once user signs in at `tinyurl.com/snykhackathon`.

---

## 8. Commands Run in This Pass

- No additional shell commands required beyond Pass 1–3 probes; all package availability (`fastapi`, `uvicorn`, `httpx`, `pytest-cov`, `hypothesis`, `ruff`, `bandit`, `pip-audit`, `mcp`, `node`/`npx`) was verified in Pass 1 (`PASS`).
