# Score of Claude v2.1 Plan (`a2a_pqc_marketplace_20261215_120129_v2.1.md`)

- **Scorer:** Antigravity (`Gemini 4 Neon (XHigh)`)
- **Target plan:** `plans/claude/a2a_pqc_marketplace_20261215_120129_v2.1.md` (revision `v2.1`)
- **Timestamp:** `2026-12-15 12:11:21 PST (-0800)`
- **Branch / HEAD:** `A2A_PQC` @ `71da73cb93e107ad0580999fa79613ce491cd54b`
- **Method:** Computed per `plans/SCORING.md` & `feature-implementation/references/orca-dual-agent.md` §2 (start `10.00`, subtract every empirically verified deduction, two decimals, never round).

---

## Computed Score

- **Starting score:** `10.00`
- **Total deductions:** `-0.55`
- **Final score:** **`9.45 / 10`** (**CLEARS `>= 9.00` BAR**)

---

## Round 1 Deductions Resolution Check

| Round 1 Deduction | Weight | Status in v2.1 | Verification |
|---|---:|---|---|
| **D1** Multi-dataset `response_model=HireChoice` fan-out & broken fallback | -0.65 | **FIXED (R1)** | Replaced with 3 parallel single-dataset `SearchType.CHUNKS` recalls (`cognee-1.6.13` `chunks_retriever.py:83-95` & `normalize_search_payload.py:35,59-66` verified) + pure deterministic `policy.decide(parse(evidence))` (`§4:95-98`, `§7:231-246,276-283`). Zero LLM calls in hire path! |
| **D2** `cheapbot` (`e2e=False`) missing card signing keys | -0.45 | **FIXED (R2)** | Split `capabilities.extensions` into `urn:a2apqc:identity:v1` (`ed25519`, `mldsa65`, `card_sig`, always present) and `urn:a2apqc:e2e:v1` (`x25519`, `mlkem768`, omitted on `cheapbot`); `PinStore` hashes both (`§5:127-132`, `§7:192-201`). |
| **D3** Unflagged GitHub vs Entire submission conflict | -0.20 | **PARTIALLY FIXED (R7)** | Added `U2b` organizer check, but misquoted verbatim wording (see new `D3` `-0.10` below). |
| **D4** Security 5% SAST/SCA omitted from core | -0.15 | **FIXED (R14)** | Added `pip-audit` + `bandit -r a2apqc` to `pyproject.toml:138`, `§9:375`, `P5:566`, and `DoD:579`. |
| **D5** Checkpoint scope/filename drift on `01M9XKH5H5YY585Y41Q11Z83ZR` | -0.10 | **FIXED (R13)** | Noted rename in `7aeaa53` and accurately attributed Python `<3.15` to `01M9XKMHNZZ0AS6WDP3CX5EAH6` (`§9:346-354`). |
| **Additional Improvements** | — | **VERIFIED STRONG** | Empirically verified `OPENSSL_CONF=config/openssl_pq.cnf` enforcing `X25519MLKEM768` on Python 3.14 (`NO_SUITABLE_KEY_SHARE` for classical clients, R6), added `reply_to` request-reply binding (R4), broker `validate_wire` on BOTH directions (R5), `!.env.example` (R8), `ask --tenant` isolation (R3), zero-`innerHTML` web console + Luxor contract (R15). |

---

## Remaining Deductions (Evidence-Backed)

### D1 (`-0.20`) — LUXTR Deploy Env-Var Mismatch & Unverified Linux Sandbox OpenSSL 3.5 Hard Startup Refusal
- **Plan references:** `plans/claude/a2a_pqc_marketplace_20261215_120129_v2.1.md:397-412` (§11).
- **Repo evidence:** `deploy/luxor_deploy.sh:13-17,31-33` and `deploy/luxor_remote.sh:24,55,88-90`.
- **Detail:**
  - `deploy/luxor_remote.sh:88-90` exports `HOST=0.0.0.0`, `PORT=$APP_PORT` (`8000`), `APP_STATE_DIR=/home/tenki/state`, and checks `HEALTH_PATH=/health` by default (`luxor_deploy.sh:32`), whereas `§11:397-412` reads custom variables `A2APQC_WEB_HOST`, `A2APQC_WEB_PORT`, `A2APQC_STATE_DIR`, and `/api/health` without listing `HOST`/`PORT`/`APP_STATE_DIR` fallbacks (note: `SYSTEM_ROOT_DIRECTORY`/`DATA_ROOT_DIRECTORY` DO inherit cleanly via `setdefault`).
  - `§11:400-401` requires Python 3.14 + OpenSSL >= 3.5 in Luxor and specifies *"`up` refuses to start the broker if the `OPENSSL_CONF` group is unsupported"*, whereas `deploy/luxor_remote.sh:24,55` defaults to `PYTHON_VERSION=3.13` via `uv python install` (Linux `python-build-standalone` may ship OpenSSL < 3.5). Hard-refusing to start without a verified Linux probe or fallback creates a deployment failure risk in Luxor.

### D2 (`-0.15`) — Missing In-Page Bearer Token Flow for Non-Loopback Luxor UI & Stale LOC Total in §13
- **Plan references:** `plans/claude/a2a_pqc_marketplace_20261215_120129_v2.1.md:75,160,293-303,411-412,451`.
- **Detail:**
  - `§11:411-412` makes `A2APQC_WEB_TOKEN` mandatory when `A2APQC_WEB_HOST` is non-loopback (Luxor), and `§7:302` requires `Authorization: Bearer <token>` on every `/api/*` call — yet `AC11:75` and `§7:293-303` specify no token input field / header attachment in `static/index.html` (which must never hardcode the token in HTML), so browser `fetch("/api/buy")` calls fail with `401` on Luxor as written.
  - Internal contradiction on LOC estimate: `§6:160` states *"about 1,390 source, data and doc lines; about 470 test lines"*, while `§13:451` still states the stale pre-UI figure *"about 1,180 lines, about 430 test lines"*.

### D3 (`-0.10`) — Misquoted "Verbatim" Problem Statement Eligibility Clause
- **Plan references:** `plans/claude/a2a_pqc_marketplace_20261215_120129_v2.1.md:356,615` (`R7`).
- **Evidence:** `§9:356` claims verbatim: *"Source code: A public GitHub repo mirrored on Entire OR a native Entire repo with checkpoints pushed."* Verified against both Antigravity's and Codex's verbatim Problem Statement transcripts (`line 293` / `line 289`), the actual shared Problem Statement reads: *"Source code: A public GitHub repo, mirrored on Entire, with checkpoints pushed. Sample data only."* (Kept minor at `-0.10` because `U2b` still explicitly asks an organizer to confirm the native-Entire route.)

### D4 (`-0.10`) — Omitted `LLM_PROVIDER` / `EMBEDDING_PROVIDER` Guidance for Non-OpenAI Keys
- **Plan references:** `plans/claude/a2a_pqc_marketplace_20261215_120129_v2.1.md:140,279,549` (U1).
- **Evidence:** `.env.example` (`§6:140`) lists only `LLM_API_KEY=` and `LLM_MODEL=openai/gpt-4o-mini`, and `§7:279` assumes provider embeddings; if the user provides an Anthropic or Gemini key under `U1` without setting `EMBEDDING_PROVIDER=fastembed`, Cognee 1.6 throws `ProviderConfigMismatchError`. (Minor because `U1` explicitly recommends OpenAI.)

---

## Score Summary Table

| Deduction | Weight | Summary |
|---|---:|---|
| D1 | -0.20 | LUXTR env-var naming mismatch (`A2APQC_WEB_*`/`A2APQC_STATE_DIR` vs `luxor_remote.sh`'s `HOST`/`PORT`/`APP_STATE_DIR`) + unverified Linux OpenSSL 3.5 hard-fail |
| D2 | -0.15 | Missing in-page Bearer token input/flow for mandatory Luxor `A2APQC_WEB_TOKEN` + stale LOC total in `§13:451` vs `§6:160` |
| D3 | -0.10 | Misquoted "verbatim" Problem Statement line on GitHub vs native Entire |
| D4 | -0.10 | `.env.example` omits `EMBEDDING_PROVIDER` guidance for non-OpenAI keys |
| **Total** | **-0.55** | **`10.00 - 0.55 = 9.45 / 10` (PASS >= 9.00)** |
