# Score of Codex v2.1 Plan (`a2a_market_20261215_120859_v2.1.md`)

- **Scorer:** Antigravity (`Gemini 4 Neon (XHigh)`)
- **Target plan:** `plans/codex/a2a_market_20261215_120859_v2.1.md` (revision `v2.1`)
- **Timestamp:** `2026-12-15 12:11:21 PST (-0800)`
- **Branch / HEAD:** `A2A_PQC` @ `71da73cb93e107ad0580999fa79613ce491cd54b`
- **Method:** Computed per `plans/SCORING.md` & `feature-implementation/references/orca-dual-agent.md` §2 (start `10.00`, subtract every empirically verified deduction, two decimals, never round).

---

## Computed Score

- **Starting score:** `10.00`
- **Total deductions:** `-0.70`
- **Final score:** **`9.30 / 10`** (**CLEARS `>= 9.00` BAR**)

---

## Round 1 Deductions Resolution Check

| Round 1 Deduction | Weight | Status in v2.1 | Verification |
|---|---:|---|---|
| **D1** `100×` performance target misapplied, per-purchase fork, zero baselines | -0.45 | **MOSTLY FIXED** | Replaced per-purchase fork with persistent local peers (`broker`, `mint`, `pine`) + `aiohttp` reuse; measured real host TLS-context baseline (`19.136 ms -> 0.0664 ms`, `288×`); replaced `load+ask` comparison with paired same-operation comparisons (`§7:198-208`). Minor scope gap remains (see `D3` `-0.15`). |
| **D2** Security 5% SAST/SCA omitted | -0.25 | **FIXED** | Added `bandit -r market -ll`, `pip-audit`, `pip check` to `requirements-dev.txt`, `§3`, `§7:189-191,196`, and DoD (`§8:228`). |
| **D3** Unverified `__node_content_start__` chunk-body parser deferred to min 45 | -0.25 | **FIXED** | Switched primary reader to `cognee.recall(..., query_type=SearchType.CHUNKS, top_k=8, only_context=False)` verified in wheel (`chunks_retriever.py:83-95`, `normalize_search_payload.py:35-36,59-66`), keeping `GRAPH_COMPLETION` cleanly as a separate graph-build proof on load (`§4:101-106`). |
| **D4** Redundant `PyNaCl` + external `openssl req` fork | -0.20 | **FIXED** | Dropped `PyNaCl` and `openssl req`; switched exclusively to `cryptography==50.0.2` (`AESGCM` + in-process `cryptography.x509`) and `aiohttp==3.14.5`, both already pulled in by `cognee==1.6.13` (`§4:85`, `§5:133-134`). |
| **D5** Thin loopback same-endpoint trust boundary | -0.15 | **FIXED** | Added persistent independent TLS relay (`peer broker :9443`) forwarding opaque AES-256-GCM A2A 1.0 `SendMessage` envelopes to separate persistent sellers (`:9444`, `:9445`) with zero application keys in the relay (`§5:124-137`). |
| **D6** Single-dataset layout + no property-based tests | -0.10 | **FIXED** | Split into two distinct domain datasets (`caption_offers_v1`, `harbor_rules_v1`) + Hypothesis `>=100`-example property tests (`§4:92-98`, `§7:179`). |
| **LUXTR Integration** | — | **VERIFIED EXACT** | Verified directly against `deploy/luxor_deploy.sh:11-20,87-115,145-158`, `deploy/luxor_remote.sh:15-35,67-101,128-136`, `deploy/smoke_app.py:15-24`, and `plans/deploy/luxor_runbook.md:3-7,19-43` — every env var (`APP_STATE_DIR`, `HOST`, `PORT`, `HEALTH_PATH=/health`, `app=caption-market` rejecting `app=deploy-smoke`, `PYTHON_VERSION=3.13`) matches line-for-line! |

---

## Remaining Deductions (Evidence-Backed)

### D1 (`-0.25`) — Dropped Cross-Process File Lock on Embedded Ladybug Store & Skipped `cognee.improve()`
- **Plan references:** `plans/codex/a2a_market_20261215_120859_v2.1.md:100,104,126,240`; Official Problem Statement lines 22, 41.
- **Detail:**
  - `§9:240` drops `fcntl.flock` and `§4:100` makes single-process access purely *"an operational constraint"* (*"CLI setup and live CLI tests run only with the web process stopped"*). Without a lightweight nonblocking lock guard, an accidental CLI `ask`/`load` while `serve` is running collides directly on embedded Ladybug/SQLite files.
  - `§4:104` skips `cognee.improve()` completely (`self_improvement=False` everywhere, raw `CHUNKS` append only) while claiming the *"learning bonus under Statement 37 without an extra improve pass"* — leaving Cognee's graph-refinement/conflict-review `improve()` verb unexercised (Official Problem Statement lines 22, 41).

### D2 (`-0.20`) — Pre-Provisioned Static Symmetric Keys Remove Dynamic A2A Key Agreement & Unenforced Layer 1 Hybrid TLS
- **Plan references:** `plans/codex/a2a_market_20261215_120859_v2.1.md:21,124,132,134,139`.
- **Detail:** Replacing asymmetric E2E key agreement with operator-provisioned static symmetric AES-256-GCM keys shared out-of-band (`§5:124`) eliminates public-key agreement, sender non-repudiation, and dynamic key discovery via A2A AgentCards (which carry only a random startup epoch, `§5:132`). Additionally, Layer 1 hybrid TLS (`X25519MLKEM768`) is only observed rather than enforced (`§5:139`). While PQC deferral is honestly disclosed per `BRIEF.md:27-28`, removing all asymmetric E2E cryptography weakens the marketplace architecture's real-world A2A extensibility.

### D3 (`-0.15`) — Measured Host Baseline Isolates Python Interpreter Startup Rather Than End-to-End Crypto/HTTP Path
- **Plan references:** `plans/codex/a2a_market_20261215_120859_v2.1.md:204-206`.
- **Detail:** The sole measured baseline (`§7:204`: `19.136 ms -> 0.0664 ms`, `288×`) compares `python -I -B -c` subprocess startup against an in-process `SSLContext` call and candidly notes it *"excludes leaf loading and handshakes and does not measure a purchase"*, leaving the actual purchase exchange (`10–50×`) and recall (`1–2×`) paths unmeasured until build time.

### D4 (`-0.10`) — `cognee[gliner]` + `torch` Memory Risk Inside Luxor 4096 MB Sandbox Unbounded
- **Plan references:** `plans/codex/a2a_market_20261215_120859_v2.1.md:86,157-158`; `plans/deploy/luxor_runbook.md:19,32`; verified PyPI `cognee[gliner]` requires `torch<3,>=2.1` + `gliner2`.
- **Detail:** Luxor provisions `4096 MB` RAM (`luxor_runbook.md:19,32`). While `§6:157` sensibly notes *"Prefer approved hosted extraction if local models will not fit"*, the plan does not specify an early memory/disk gate before pulling `torch` + `gliner2` + FastEmbed models into the 4 GiB sandbox during the tight 12:40–15:30 build window.

---

## Score Summary Table

| Deduction | Weight | Summary |
|---|---:|---|
| D1 | -0.25 | Dropped cross-process file lock on embedded Ladybug store + skipped `cognee.improve()` |
| D2 | -0.20 | Pre-provisioned static symmetric E2E keys remove dynamic A2A public-key agreement; Layer 1 hybrid TLS only observed, not enforced |
| D3 | -0.15 | Measured host baseline isolates `python -c` startup rather than actual crypto/exchange path |
| D4 | -0.10 | `cognee[gliner]` (`torch` + `gliner2`) memory/disk footprint vs Luxor 4096 MB sandbox unbounded |
| **Total** | **-0.70** | **`10.00 - 0.70 = 9.30 / 10` (PASS >= 9.00)** |
