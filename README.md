# Caption Desk · Private Workshop A2A Caption Marketplace

**Track 7 — Open Innovation** · Built natively on **Entire** (`et/a2a-pqc/a2a-pqc`) with **Cognee 1.6.13** runtime graph memory, **A2A 1.0 JSON-RPC** persistent agents, and **two independent encryption layers**.

## Problem & Solution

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
   - Three large demo controls: **Restart buyer** (replaces the isolated Cognee-owning child process with a verified new PID), **Cut Cognee** / **Restore Cognee** (reversible persisted disconnect proving refusal with zero seller traffic), and **Ask about our build** (fresh Cognee recall on `caption_build_v1`).

## Second Product: Contract Review (same marketplace)

Search **contract review** and Harbor finds two more seller agents on the same broker, directory, A2A, TLS 1.3 and sealed AES-256-GCM path. Only the sellers and what they deliver are new:

- **Cedar Contract Review**: `C1` Quick risk scan (3 credits), `C2` Full clause review (6 credits).
- **Willow Legal Review**: `W1` Full clause review (5 credits).

Harbor sends `market/samples/sample_mutual_nda.txt` inside the sealed order. This is a fictional mutual NDA, sample data only, with deliberate problems: a 3-year auto-renewal with 180 days' notice, one-sided termination, uncapped one-way liability, a Delaware-only venue with a waiver, and more. The broker sees only ciphertext. The seller returns a review from `market/contract_review.py`: fixed rules, offline, no model calls, so it gives the same findings on stage every time. Each finding gives the clause, risk level, a plain-English reason, a suggested fix and the quoted text. The quick scan runs 4 checks. The full review runs 8 and adds a sign-or-negotiate summary. Because the rules are deterministic, Harbor reruns them on the contract it sent and rejects any review that differs. The page shows the findings as a table, with **Download review** (.txt).

**Contract memory lives in Cognee, with the same proof as captions.** `data/contracts.txt` holds the seller bulletin (`C1 Cedar offers quick contract review for 3 credits.`, `C2 Cedar offers full contract review for 6 credits.`, `W1 Willow offers full contract review for 5 credits.`) and Harbor's brief (`B2 Harbor needs a quick contract review within 6 credits.`). `python -m market load-contracts` adds them to a loaded run, once, in two more datasets: `contract_offers_v1` and `contract_rules_v1`, each with its own UUID. Before the run is marked ready, the records are read back as CHUNKS, the decision is computed, and each dataset must return a real graph edge. Every contract search and purchase recalls them live. Strict record formats sit beside the unchanged caption formats.

- **Before the correction**, B2 allows a quick review, so Cedar's quick scan (3 credits) wins.
- **The correction** (`F2 v1 Harbor requires a full contract review within 6 credits for B2, saved 2026-12-15T17:02:00Z.`) goes into Cognee from the page (**Change my preferences**, or `/api/feedback` with `{"product": "contract_review", "mode": "full", "cap": 6}`) or from `python -m market feedback full --cap 6`. Why a producer would ask for it: the quick scan skips the confidentiality checks that matter most in an NDA, such as the missing exclusions and the never-ending secrecy duty. Willow's full review (5 credits) then wins, also after **Restart buyer**. A later rule (for example `feedback scan --cap 5`) is stored as `F2 v2` and replaces it; see **Rule history** below.
- **Cut Cognee** refuses contract searches, purchases and corrections with no seller traffic. A run without contract memory lists the contract sellers but does not score them or let Harbor buy from them.


### Rule history: the latest rule replaces the old one

The user's rule: the latest rule replaces the old one, and the history is kept. Each product has one correction record, `F1` for captions and `F2` for contract review, and every rule you save becomes its next version in Cognee:

```
F1 v1 Harbor requires speakers WebVTT within 5 credits for B1, saved 2026-12-15T17:02:00Z.
F1 v2 Harbor requires basic WebVTT within 4 credits for B1, replacing v1, saved 2026-12-15T17:05:30Z.
F2 v1 Harbor requires a full contract review within 6 credits for B2, saved 2026-12-15T17:02:00Z.
```

- **The latest version is the rule Harbor follows.** The brief (`B1`, `B2`) stays the base, and its cap is the ceiling for every version. A version may choose either level: `speakers` or `basic` for captions, `full` or `scan` (written `quick`) for contract review.
- **The history stays in Cognee and is checked on every recall.** `ready.json` counts the brief plus every version (`expected_rule_count`, `contract_expected_rule_count`, 1 to 21). Recall must return exactly `v1` to `vN`, each naming the version it replaces, saved in time order and within the brief's cap; a missing, extra, conflicting or out-of-order version fails closed. A restarted buyer recalls the same history.
- **Saving the rule Harbor already follows is a no-op**: nothing is written (`mutated: false`). Going back to an earlier rule writes a new version; history is never rewritten.
- **The page shows the history** in **What Harbor remembers**, for example `Your correction v2 (replaced v1 from 17:02). History in Cognee: B2 · v1 17:02 · v2 17:05.` Times are shown in the browser's local time. **Change my preferences** stays available after a correction and saves only a changed rule.
- **Limits**: 20 versions per product per run (`too_many_corrections`, HTTP 409, nothing written). Records written before versioning (`F1 Harbor requires speakers WebVTT within 5 credits for B1.`, no version or time) still read as `v1`, so an existing run continues with `v2`.
- **One-off requests are not rules.** "Just this time" requests are never stored in Cognee; that lives in the chat flow.

Captions are unchanged. A search with no matching service (for example "boba tea nearby") still lists no sellers. The new sellers need their own keys and TLS leaves, so a run made before this change must be replaced with a fresh `init`, `load` and `load-build`. To give an existing run contract memory, stop `serve`, run `python -m market load-contracts`, and start `serve` again.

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
python -m market init
python -m market load
python -m market load-build
python -m market ask
python -m market serve
```

**TLS leaf lifetime:** `init` issues short-lived TLS leaves that expire **48 h after `init`** or after the last rotation (`--rotate-tls` prints the new `not_valid_after`). `serve` refuses to start when any leaf has less than 1 h left (`tls_leaf_expiring` / `tls_leaf_expired`), and a peer never serves an expired leaf. To renew, stop `serve` and run `python -m market init --rotate-tls`. This replaces only the three TLS leaves, each with a fresh P-256 key, and keeps the AES-256-GCM key bundles, the run and its Cognee memory. Then start `serve` again: running peers keep the old pinned leaves in memory.

Open `http://127.0.0.1:8000` (exposed mode `HOST=0.0.0.0` requires `MARKET_DEMO_PASSWORD` for HTTP Basic Auth; only `GET /health` is unauthenticated and returns `{"status": "ok", "app": "caption-market", ...}`; the page reads the persisted Cognee cutoff from the authenticated `GET /api/state` on load, so a reload never inverts the memory toggle).

CLI commands share the same buyer logic (`0` = selected/ok, `1` = error, `2` = refused `no_eligible_seller` or argparse usage):
- `python -m market ask` — live Cognee recall, returned source IDs & ranking
- `python -m market buy --launch-peers` — live Cognee recall + encrypted A2A order + validated WebVTT
- `python -m market feedback speakers --cap 5` — store the next version of the caption rule (`F1 vN`) in `harbor_rules_v1`; `basic` also works, and `full` or `scan` store the contract review rule (`F2 vN`) in `contract_rules_v1`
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

- **Offline + multi-process loopback suite:** **163 passed, 1 skipped** (`tests/test_restart.py` gated by `MARKET_LIVE_E2E=1`), **91.69% total statement coverage** (every module `>= 89%`), **0 Bandit findings**, **`pip check` clean**, **`pip-audit` clean under documented 4-ID SCA exception**, **`DLT_USE_JSON=simplejson` verified** (`0` `dlt.common.json._orjson` imports, `1` `dlt.common.json._simplejson` import), and **Luxor deployment contract verified** (`tests/test_luxor_contract.py`, `tests/test_web_t7_fixes.py`).
- **Live M1–M5 integration (`tests/test_restart.py`):** **1 passed** against live Anthropic Opus 5.5 + FastEmbed MiniLM 384d + Cognee 1.6.13 across 5 separate OS PIDs (`load` `54984` → `ask1` `55183` → `buy1` `55218` → `buy2` `55299` → `ask_build` `55494`), seeds deleted after load, 3 distinct dataset UUIDs, **12 real `graph_edge` links**, verified Mint → feedback → Pine switch, verified `01M9XPYBVCY5ZFYDPGT8AR18EP` recall, and M5 missing-store ablation refusing with **0 relay requests**.
- **Live browser walkthrough (`p2lprobe`, `http://127.0.0.1:8010`):** Verified Mint buy, real graph-link click, live F1 write, **Restart buyer** changing OS PID (`56453 → 56930`), Pine buy (`Ana: Doors open.`) with both encryption badges, **Cut Cognee** refusal with zero seller contact, **Restore Cognee**, **Ask about our build** (`01M9XPYBVCY5ZFYDPGT8AR18EP`), desktop & `390×844` mobile layouts, **0 console/CSP errors**.
- **SCA disclosure (`pip-audit`):** 4 open advisories on transitive `orjson==3.13.0` (`PYSEC-2026-4403..4406`, latest on PyPI, pulled by `dlt` under `cognee==1.6.13`; unused by `market/`). They are a documented SCA exception accepted for the 2026-12-15 demo, and the scan above ignores only these four IDs. See [Dependency advisories](#dependency-advisories).
- **Measured same-operation latencies:**
  - Encrypted 2-hop TLS 1.3 + AES-256-GCM + A2A + VTT order (`n = 20`): fresh server `5.626 ms` (p95 `6.723 ms`) → persistent reused `0.844 ms` (p95 `0.966 ms`, **`6.67×`**; one-time startup `3.196 ms`); reconnect `2.179 ms` → reuse `0.844 ms` (**`2.58×`**).
  - Live Cognee CHUNKS recall on ready store (`n = 3`): 2 serial per-UUID calls `85.38 ms` median → 1 scoped multi-UUID call `53.71 ms` median (**`1.59×`**).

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
