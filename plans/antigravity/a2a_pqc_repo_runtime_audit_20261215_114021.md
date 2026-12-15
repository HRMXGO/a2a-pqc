# Audit Pass 1: Repository Profile, Git/Entire Infrastructure & Runtime Environment

- **Feature slug:** `a2a_pqc`
- **Pass scope:** Repository Profile, checkout/worktree identity, Git & Entire hook/checkpoint infrastructure, local OS/runtime toolchains, PyPI dependency & wheel compatibility for `cognee` and PQC cryptography, baseline latency measurements, and submission/hosting constraints.
- **Repository:** `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC` (main checkout on `main` @ `0831f3287e403e3a15baa3a5ea87c6789cbbf375`)
- **Lane worktree:** `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC`
- **Branch:** `A2A_PQC` (base setup commit `7fb75b8a694c4dee3a28c30ca0e7e845308e7805`, current HEAD at audit time `3ad55973a5d89a2fb0f8c97392fee0dffefd42a8`)
- **Timestamp:** `2026-12-15 11:40:21 PST (-0800)`
- **Areas not verified in this pass:** Live LLM API key validity (no `.env` file or exported LLM keys exist in this shell), live `cognee.remember()`/`recall()` execution (planning-only phase; no `.venv` created or dependencies installed yet), live `entire repo create` / `entire trail create` remote operations (no git remote configured yet; `entire agent-help` explicitly marks `auth`/`repo` as user-run commands), and Snyk account authentication (`snyk` CLI not installed globally).

---

## 1. Repository Profile

| Item | Recorded Value (Verified Fact vs `[PROPOSAL]`) |
|---|---|
| **Checkout** | Main checkout: `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC` (`main` @ `0831f32`). Lane worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` (`A2A_PQC`, `branch.A2A_PQC.base=refs/heads/main`). Remotes: **none configured** (`git remote -v` empty). Existing open lanes: single shared planning worktree `A2A_PQC` hosting 3 blind planners (`plans/claude/`, `plans/codex/`, `plans/antigravity/`). |
| **Ownership** | **own** — user-owned greenfield repository (`user.name=Pedro Mendez`, `user.email=pmendez00@gmail.com`). |
| **Branches** | Integration/base branch: `main` (`0831f32`). Active lane branch: `A2A_PQC`. No production/release branch exists yet. |
| **Toolchain** | Host: macOS `Darwin 25.4.0` (`arm64` Apple Silicon `RELEASE_ARM64_T6050`). Installed binaries: `/opt/homebrew/bin/python3` (**Python 3.15.2**, links `OpenSSL 4.1.0`), `/opt/homebrew/bin/python3.14` (**Python 3.14.3**, links `OpenSSL 3.6.2`), `/usr/bin/python3` (`Python 3.9.6`), `/opt/homebrew/bin/node` (`v25.9.0`, OpenSSL `3.6.2`), `/opt/homebrew/bin/npm` & `npx`, `/opt/homebrew/bin/entire` (`Entire CLI 0.14.1`), `/opt/homebrew/bin/docker` (`29.4.0`), `openssl@3` (`3.6.2`) & `openssl@4` (`4.1.0`). Missing globally: `uv`, `snyk`, `ruff`, `pytest`, `cargo`, `go`, `python@3.12`, `python@3.13`. **Setup `[PROPOSAL]`:** `/opt/homebrew/bin/python3.14 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"` (MUST NOT use bare `python3` because Python 3.15.2 violates `cognee==1.6.13` `requires_python=<3.15,>=3.10`). |
| **Commands** | Greenfield repo — no `pyproject.toml`, `Makefile`, or CI workflows exist yet. Verified existing repo commands: `git status -sb` (`ran OK`), `entire status` (`ran OK`), `entire checkpoint list` (`ran OK`), `entire agent-help` (`ran OK`). Planned commands (`not yet run`, greenfield `[PROPOSAL]`): targeted tests `.venv/bin/pytest tests/unit/ -q`, full suite `.venv/bin/pytest -q`, coverage `.venv/bin/pytest --cov=a2a_pqc --cov-report=term-missing --cov-fail-under=85`, lint `.venv/bin/ruff check src tests`, SAST/SCA `.venv/bin/bandit -r src` + `.venv/bin/pip-audit` (+ optional `npx snyk test` & `npx snyk code test`), runtime check `.venv/bin/uvicorn a2a_pqc.server:app --host 127.0.0.1 --port 8000` and CLI fresh-restart check `.venv/bin/python -m a2a_pqc.cli demo-restart`. |
| **Gates** | Coverage threshold: **85%+ targeted on changed code** (skill default; no repo override exists). Security gate: zero High/Critical vulnerabilities on `bandit` / `pip-audit` / Snyk (`app-security-score`, 5% judging weight) and zero committed secrets (`.env` gitignored). Performance gate: no regression against measured crypto/API baselines; 100x target mindset documented on hot paths. |
| **Planning folder** | `plans/antigravity/` (mandated by `plans/BRIEF.md:35` for blind three-way planning; own-mode inside lane worktree so artifacts travel with branch `A2A_PQC` and are checkpointed by Entire). |
| **Invariants** | (1) Entire tracking active on every coding-agent commit (`refs/entire/checkpoints/`, `.entire/settings.json:1-8`). (2) `.env` and `.env.*` never committed (`.gitignore:1-2`). (3) Sample data only — no real PII/secrets in code, `data/`, or Entire transcripts (`plans/BRIEF.md:32`; Problem Statement §4). (4) No Docker introduced unless justified (`plans/BRIEF.md:32`; skill rule). (5) Entire-native repo (no GitHub required unless submission portal requires mirror — see Open Decisions). (6) All 5 Hackathon Mandatory Requirements are hard constraints. |
| **Live actions** | Installing PyPI packages (network read), configuring Entire remote & pushing (`entire repo create` / `git push`), calling external LLM provider API via Cognee (`remember`/`recall`/`improve`, paid API tokens), running `npx snyk` (account auth). Each keeps its own explicit user/implementer go. |

---

## 2. Inspected Files & Configurations (`path:line`)

- `plans/BRIEF.md:1-37` — Blind three-way planning rules, verbatim user quotes (`:6-8`), binding Hackathon Problem Statement reference (`:9-11`), greenfield Entire-native scope (`:22-23`), Cognee load-bearing & Entire checkpoint mandates (`:24-25`), double-layer encryption & PQC justification requirement (`:26-28`), track choice requirement (`:29`), 4:30 PM PST deadline & ~2.5h single-implementer build budget with cut line (`:30-31`), sample-data/no-`.env`/no-unjustified-Docker constraints (`:32`), `plans/antigravity/` output rule (`:35-37`).
- `.gitignore:1-4` — Ignores `.env`, `.env.*`, `.venv/`, `__pycache__/`. **Gap found:** Does NOT yet ignore `.a2a_state/` (pinned Cognee SQLite/LanceDB/Ladybug DB files), `.pytest_cache/`, `.coverage`, `htmlcov/`, `.ruff_cache/`, `*.egg-info/`, or local TLS dev certs (`*.pem`/`*.key`).
- `.entire/settings.json:1-8` — `"enabled": true`, `"checkpoints": { "primary": { "type": "git-refs" } }`.
- `.entire/.gitignore:1-5` — Ignores `tmp/`, `settings.local.json`, `metadata/`, `logs/`, `redactors/local/`.
- `.agents/hooks.json:1-34` — Entire Antigravity lifecycle hooks (`SessionStart`, `PreToolUse`, `PreInvocation`, `Stop`) executing `entire hooks antigravity <event>`.
- `.claude/settings.json:1-132` — Entire Claude Code hooks (`SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `SubagentStart`, `SubagentStop`, `Stop`, `StopFailure`, `SessionEnd`).
- `.codex/hooks.json:1-88` — Entire Codex hooks (`SessionStart`, `UserPromptSubmit`, `PostToolUse`, `SubagentStart`, `SubagentStop`, `Stop`, `SessionEnd`).
- `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC/.git/hooks/prepare-commit-msg:1-3` — Invokes `entire hooks git prepare-commit-msg "$1" "$2"`.
- `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC/.git/hooks/commit-msg:1-4` — Invokes `entire hooks git commit-msg "$1"`.
- `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC/.git/hooks/post-commit:1-4` — Invokes `entire hooks git post-commit` to condense session transcripts into `refs/entire/checkpoints/`.
- `/Users/pmendez_hrmxgo/orca/projects/A2A_PQC/.git/hooks/pre-push:1-5` — Invokes `ENTIRE_PRE_PUSH_STDIN_REFS=1 entire hooks git pre-push "$1"` to push checkpoint refs alongside branch commits.

---

## 3. Current Behaviour, Environment Findings & Ownership Boundaries

1. **Greenfield Repository with Active Entire Capture:**
   - The repository contains zero application source code, tests, or packaging manifests.
   - `entire status` confirms **Enabled on branch `A2A_PQC`** with `git-refs` checkpoint backend and active tracked sessions for Antigravity, Claude Code, and Codex.
   - Because all three planners share one worktree (`A2A_PQC`), each planner strictly owns only its own `plans/<planner>/` subfolder and must stage/commit with pathspec isolation (`git add plans/antigravity/ && git commit -m '...' -- plans/antigravity/`).
2. **Critical Finding — Bare `python3` (3.15.2) Breaks `cognee==1.6.13`:**
   - Verified via PyPI JSON API: `cognee==1.6.13` declares `requires_python="<3.15,>=3.10"`, and its graph backend dependency `ladybug==0.22.3` also declares `requires_python="<3.15,>=3.10"`.
   - On this machine, `/opt/homebrew/bin/python3` resolves to **Python 3.15.2**, whereas `/opt/homebrew/bin/python3.14` resolves to **Python 3.14.3**.
   - Verified macOS `arm64` precompiled wheels for **Python 3.14 (`cp314` / `abi3` / `py3-none-any`)** across EVERY native dependency of `cognee==1.6.13`:
     - `cognee==1.6.13` (`py3-none-any`), `ladybug==0.22.3` (`cp314-cp314`), `lancedb==0.42.1` (`cp311-abi3`), `pylance==12.0.0` (`cp310-abi3`), `onnxruntime==1.32.0` (`cp314-cp314`), `tokenizers==0.22.2` (`cp39-abi3`), `cryptography==50.0.0` (`cp311-abi3` + `cp314`), `numpy==2.5.5` (`cp314`), `pandas==3.1.2` (`cp314`), `pydantic-core==2.50.5` (`cp314`), `tiktoken==0.14.0` (`cp314`), `aiohttp==3.14.5` (`cp314`), `cbor2==6.3.0` (`cp314`), `sqlalchemy==2.1.10` (`cp314`), `psutil==7.2.2` (`cp36-abi3`), `fastembed` (`py3-none`), `rdflib` (`py3-none`).
   - **Actionable result:** Using `/opt/homebrew/bin/python3.14 -m venv .venv` works immediately with zero Homebrew installs and zero Rust/C source compilation! (Fallback if any transitive wheel fails during Phase 0: `brew install python@3.13` — bottled `3.13.18` verified via `brew info`).
3. **Critical Finding — Native NIST FIPS 203 & FIPS 204 PQC Ships Inside `cognee`'s Existing `cryptography` Dependency:**
   - `cognee==1.6.13` already depends on `cryptography<51,>=43.0.0`, `fastapi<1.0.0,>=0.116.2`, `uvicorn<1.0.0,>=0.34.0`, `pydantic>=2.13`, `rdflib<7.2.0,>=7.1.4`, `networkx<4,>=3.4.2`, `python-dotenv<2.0.0,>=1.0.1`, and `aiosqlite<1.0.0,>=0.20.0`.
   - `pyca/cryptography >= 47.0.0` (verified up to `50.0.0`, satisfying `<51`) bundles OpenSSL 3.5+ in its macOS `arm64` binary wheel and natively exposes:
     - `cryptography.hazmat.primitives.asymmetric.mlkem.MLKEM768PrivateKey` (FIPS 203)
     - `cryptography.hazmat.primitives.asymmetric.mldsa.MLDSA65PrivateKey` (FIPS 204)
     - plus classical `X25519PrivateKey`, `Ed25519PrivateKey`, `AESGCM`, and `HKDF`.
   - Additionally, `/opt/homebrew/opt/openssl@3/bin/openssl` (`OpenSSL 3.6.2`, linked by Python 3.14 `ssl`) natively supports `X25519MLKEM768` hybrid TLS 1.3.
   - **Actionable result:** Pinning `cryptography>=47.0.0,<51.0.0` gives audited, native C-speed NIST PQC with **zero extra crypto dependencies** (and `pqcrypto==1.0.0` `cp39-abi3-macosx_11_0_arm64` is a verified backup wheel if ever needed).
4. **Critical Finding — No Git Remote Configured (`origin` missing):**
   - `git remote -v` returned empty; `entire agent-help` explicitly warns: `Current repo: not auto-detectable here (no origin remote / detached HEAD); pass --repo explicitly.`
   - Local checkpoints (`refs/entire/checkpoints/`) work immediately on `git commit`, but pushing checkpoints (`git push`) and using `entire trail create` require the user to create/attach an Entire remote (`entire repo create` + `entire repo remote`) — and clarify whether a public GitHub mirror is also needed for the Hackathon submission form.
5. **No Docker Needed (Justified Local-First Stack):**
   - Cognee 1.6 defaults to 100% embedded local storage (`SQLite` + `LanceDB` + `Ladybug`). Docker (`29.4.0`) is installed but NOT required for MVP; omitting Docker saves 15–25 minutes of build/networking friction and honors `plans/BRIEF.md:32` ("no Docker unless the plan justifies it").

---

## 4. Performance & Latency Baseline (Measured on This Machine)

Measured via inline `OpenSSL 3.6.2` benchmark (`node v25.9.0` linking the same `OpenSSL 3.6.2` library as Python 3.14 / `cryptography 50.x`) on `Darwin 25.4.0 arm64`:

| Operation | Measured Baseline (This Host) | Naive Alternative Cost | 100x Mindset Opportunity |
|---|---|---|---|
| `ML-KEM-768` keygen | **0.0241 ms/op** | Pure-Python `kyber-py` (~15–30 ms) | Native C/OpenSSL wheel (~600–1200x faster than pure Python) |
| `ML-KEM-768` encaps + decaps | **0.0400 ms/op** | Pure-Python `kyber-py` (~25–50 ms) | Native wheel + session-key reuse after handshake |
| `ML-DSA-65` sign + verify (1 KB) | **0.4139 ms/op** | Pure-Python `dilithium-py` (~40–80 ms) | Native wheel (~100–190x faster); hybrid session MAC/AEAD for subsequent frames |
| `X25519` ECDH | **0.0184 ms/op** | — | Combined with ML-KEM-768 in ~0.058 ms total key exchange |
| `Ed25519` sign + verify (1 KB) | **0.0575 ms/op** | — | Combined with ML-DSA-65 in ~0.471 ms total hybrid signature |
| `AES-256-GCM` enc + dec (1 KB) | **0.0044 ms/op** | — | Double-layer symmetric data-plane (2x AES-256-GCM) = **~0.009 ms/msg** (~60x faster than per-message asymmetric re-KEM, >5,000x faster than pure-Python PQC) |
| Cold `cognee.recall()` (unmeasured until Phase 0) | External LLM RTT (~1,500–3,500 ms est.) | — | Bounded by external LLM API RTT; local graph UI reads `get_graph_engine().get_graph_data()` (~5–15 ms, >150x faster than LLM summary) while runtime agent routing still executes true `cognee.recall()`. |

---

## 5. Implicit Invariants (Audited & Settled)

| # | Implicit Invariant | Status | Proof / Counterexample | Enforcement in Implementation |
|---|---|---|---|---|
| **I-1** | `python3` in PATH can install `cognee`. | **REFUTED** | **Counterexample:** `/opt/homebrew/bin/python3 --version` is `Python 3.15.2`, while `cognee==1.6.13` PyPI metadata declares `requires_python="<3.15,>=3.10"`. Running `python3 -m venv .venv && pip install cognee` fails immediately at dependency resolution. | Phase 0 setup explicitly uses `/opt/homebrew/bin/python3.14 -m venv .venv` and `pyproject.toml` sets `requires-python = ">=3.11,<3.15"` plus a startup guard test. |
| **I-2** | `.gitignore` prevents accidental commit of runtime state, secrets, and local caches. | **REFUTED** | **Counterexample:** `.gitignore:1-4` only lists `.env`, `.env.*`, `.venv/`, `__pycache__/`. Creating pinned Cognee stores (`.a2a_state/`), `pytest` caches (`.pytest_cache/`, `.coverage`), or local TLS private keys (`*.key`) leaves them untracked and eligible for accidental `git add`. | Phase 0 extends `.gitignore` with `.a2a_state/`, `.pytest_cache/`, `.coverage`, `htmlcov/`, `.ruff_cache/`, `*.egg-info/`, `*.key`, `*.pem` + adds a unit test asserting `.gitignore` covers secrets and DB dirs. |
| **I-3** | Entire automatically captures checkpoints on every agent commit on branch `A2A_PQC`. | **PROVEN (by `path:line` inspection)** | `.entire/settings.json:2-7` enables `git-refs` checkpoints; `.agents/hooks.json:3-32` wires Antigravity lifecycle hooks; `.git/hooks/prepare-commit-msg:3`, `commit-msg:4`, and `post-commit:4` invoke `entire hooks git ...` unconditionally when `entire` is in PATH (`/opt/homebrew/bin/entire` verified). | Phase 0 verifies `entire checkpoint list` shows >=1 checkpoint after the first commit. |
| **I-4** | `git push` automatically syncs Entire checkpoints to a remote. | **REFUTED (currently blocked)** | **Counterexample:** `git remote -v` is empty and `entire agent-help` reports `no origin remote`. Although `.git/hooks/pre-push:5` is installed, pushing fails until an Entire remote is attached. | Documented as an explicit user-run prerequisite before submission; local checkpoints work immediately offline. |
| **I-5** | Running `git add plans/antigravity/ && git commit -m ...` never commits another planner's staged files. | **REFUTED (subtle shared-worktree hazard)** | **Counterexample:** Because 3 planners share one git index in `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC`, if another planner runs `git add plans/claude/...` just before our bare `git commit -m ...`, git commits everything currently staged in the index. | Always pass explicit pathspec: `git add plans/antigravity/ && git commit -m '<artifact>' -- plans/antigravity/` (and verify `git show --stat --oneline -1` only touches `plans/antigravity/`). |

---

## 6. First-Degree & Second-Degree Consequences

- **First-degree consequences:**
  - Must scaffold `pyproject.toml`, `.gitignore` additions, `.env.example`, `src/a2a_pqc/`, `tests/`, `data/`, and `ontology/` from scratch on Python 3.14.
  - Must pin `cryptography>=47.0.0,<51.0.0` alongside `cognee>=1.6.13,<2.0.0` so pip resolves the native PQC-enabled wheel without conflict.
  - Must NOT rely on global `pytest`, `ruff`, or `snyk`; install dev/security tools (`pytest`, `pytest-cov`, `hypothesis`, `ruff`, `bandit`, `pip-audit`) inside `.venv`.
- **Second-degree consequences:**
  - **Compatibility:** macOS `x86_64` machines lack `cryptography 50.x` binary wheels and would need Rust/OpenSSL source builds; our target demo host is verified Apple Silicon `arm64`, and `pqcrypto==1.0.0` provides an explicit documented fallback if porting.
  - **Security & Public Checkpoints:** Entire checkpoints embed full agent prompts and transcripts (`entire checkpoint explain <id> --full`). Never echo `.env` contents or API keys in terminal commands during implementation so secrets never enter Entire transcripts!
  - **Submission Compliance vs Entire-Native Instruction:** The Official Problem Statement states *"Source code: A public GitHub repo, mirrored on Entire, with checkpoints pushed"*, whereas the user wrote *"make sure we use entire instead of github and cognee"* and `plans/BRIEF.md:22` specifies *"Repo: Entire-native (no GitHub)"*. Our plan honors Entire-native by default (`et/<project>/A2A_PQC`) and flags the submission-form GitHub mirror question as an explicit **Open Decision** for the user so there is zero last-minute disqualification risk at 4:30 PM PST.
  - **Failure Modes:** Transient `git index.lock` contention while parallel planners commit; external LLM rate limits or missing `.env` key during live demo (mitigated by clear preflight check + deterministic unit-test mock adapter while keeping live Cognee mandatory for demo!).

---

## 7. Shared Contracts, Cross-Pass Dependencies & Open Decisions

- **Contracts owned by Runtime/Env:**
  - Python runtime: `/opt/homebrew/bin/python3.14` (`>=3.11,<3.15`) in `.venv/`.
  - Pinned persistent storage root: `A2A_STATE_DIR` (default `./.a2a_state`), containing `cognee_system/` (`SYSTEM_ROOT_DIRECTORY`), `cognee_data/` (`DATA_ROOT_DIRECTORY`), and `keystore/` (ephemeral demo agent keys, gitignored).
  - Secret boundary: `.env` holds `LLM_PROVIDER` and `LLM_API_KEY` (only `.env.example` is committed).
- **Questions handed to Pass 2, Pass 3, Pass 4:**
  - Pass 2: Exact wire format and cryptographic invariants for Layer 1 + Layer 2 using `cryptography>=47,<51` (`MLKEM768`, `MLDSA65`, `X25519`, `Ed25519`, `AESGCM`, `HKDF`) and A2A v1.0 JSON-RPC.
  - Pass 3: Exact Cognee 1.6 single-process concurrency design, dataset isolation, OWL ontology grounding, sample sources, and Entire checkpoint self-ingestion loop.
  - Pass 4: FastAPI/CLI/Web UI surfaces, Snyk/`bandit`/`pip-audit` gate, 85%+ coverage setup, and 2.5-hour cut line.
- **Open Decisions (User Decisions vs `[PROPOSAL]`):**
  - **OD-1 (Remote / Submission Hosting):** User said *"use entire instead of github"*; Hackathon Problem Statement says *"public GitHub repo, mirrored on Entire"*. **`[PROPOSAL]`:** Host natively on Entire (`entire repo create` -> `origin`) right away, and confirm with hackathon organizers whether an Entire-only public repo URL is accepted at submission or if a one-command mirror (`entire repo mirror add`) to GitHub is needed at 4:15 PM.
  - **OD-2 (LLM Provider for Cognee):** No API key is set in the current environment. **`[PROPOSAL]`:** User supplies `LLM_PROVIDER` + `LLM_API_KEY` (e.g., `openai` / `gpt-4o-mini` for lowest Cognee extraction latency & cost) in untracked `.env` before Phase 0 smoke test.

---

## 8. Commands Run & Verification Results

| Command | Result | Key Verified Output |
|---|---|---|
| `git status -sb && git log -n 5 --oneline && git show-ref && git config --list --local` | **PASS** | Branch `A2A_PQC`, base `7fb75b8`, no remotes, `branch.A2A_PQC.base=refs/heads/main`. |
| `entire --version && entire status && entire checkpoint list` | **PASS** | `Entire CLI 0.14.1`, enabled on `A2A_PQC`, `git-refs` backend, 3 active sessions, 0 checkpoints yet. |
| `entire agent-help && entire agent-help checkpoint` | **PASS** | Confirmed exact Entire 0.14.1 subcommands and `no origin remote` warning. |
| `/opt/homebrew/bin/python3 --version` & `/opt/homebrew/bin/python3.14 --version` | **PASS** | `Python 3.15.2` (OpenSSL `4.1.0`) vs `Python 3.14.3` (OpenSSL `3.6.2`). |
| PyPI JSON metadata probe (`cognee`, `cryptography`, `ladybug`, `lancedb`, `pylance`, `onnxruntime`, `tokenizers`, `pqcrypto`, `fastapi`, `uvicorn`, `pytest-cov`, `hypothesis`, `ruff`, `bandit`, `pip-audit`) | **PASS** | `cognee==1.6.13` (`<3.15,>=3.10`, requires `cryptography<51,>=43.0.0`); all native deps have `cp314` or `abi3` macOS `arm64` wheels. |
| `/opt/homebrew/opt/openssl@3/bin/openssl list -kem-algorithms / -signature-algorithms` | **PASS** | Native `ML-KEM-512/768/1024`, `X25519MLKEM768`, `ML-DSA-44/65/87`, `X25519`, `ED25519`. |
| Inline OpenSSL 3.6.2 (`node v25.9.0`) PQC & classical crypto microbenchmark | **PASS** | `ML-KEM-768` encaps+decaps `0.0400 ms`, `ML-DSA-65` sign+verify `0.4139 ms`, `AES-256-GCM` `0.0044 ms`. |
