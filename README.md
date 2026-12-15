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
     - `data/offers.txt` -> `caption_offers_v1` (`M1`, `P1`)
     - `data/brief.txt` -> `harbor_rules_v1` (`B1`, plus producer correction `F1`)
   - One isolated build-decision dataset (`caption_build_v1`) loaded strictly from the reviewed single-line excerpt `data/build_decision.txt`, never queried during seller selection.
   - Deterministic buyer evaluation joins per-dataset `SearchType.CHUNKS` records (never parsing generated prompts) and fails closed on missing facts, conflicting IDs, provider drift, or disconnected memory.
2. **Two independent encryption layers (`market/wire.py`, `market/peers.py`)**:
   - **Layer 1 (Transport):** Verified **TLS 1.3** (`minimum_version = maximum_version = TLSv1_3`, `CERT_REQUIRED`, pinned in-process P-256 leaf certs) on both buyer → broker and broker → seller hops, with a pure-Python RFC 8446 ServerHello group observer (observed `TLSv1.3 / TLS_AES_256_GCM_SHA384 / X25519MLKEM768` on macOS OpenSSL 3.6.2).
   - **Layer 2 (Application E2E):** Independent pre-provisioned 256-bit directional **AES-256-GCM** keys per seller (`order` and `receipt` directions), fresh 12-byte random nonces with per-epoch replay guards, and canonical JSON AAD bound to `{v, buyer, seller, epoch, order_id, direction, suite, extension}`. The relay holds **zero** application keys and sees only ciphertext previews.
   - **Scope & Trust Limit:** Single-operator demo on loopback peers with pre-provisioned per-seller symmetric keys; no post-quantum application KEM, third-party JWS signatures, or isolation against a compromised OS account.
3. **App-served one-page UI (`market/web.py`, `market/static/`)**:
   - Vanilla HTML, CSS, and JS served directly by aiohttp (no frontend toolchain, no external CDN, restrictive CSP, no `innerHTML` or `localStorage`).
   - Three columns: **Marketplace** (job + seller cards + Buy captions + Update workshop rule), **Decision timeline** (measured timings, **Connection** & **Sealed message** badges, cue preview + WebVTT download), and **Memory** (sources, returned excerpts, clickable graph links).
   - Three large demo controls: **Restart buyer** (replaces the isolated Cognee-owning child process with a verified new PID), **Cut Cognee** / **Restore Cognee** (reversible adapter-boundary disconnect proving refusal with zero seller traffic), and **Ask about our build** (fresh Cognee recall on `caption_build_v1`).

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

Then open `http://127.0.0.1:8000` (exposed mode `HOST=0.0.0.0` requires `MARKET_DEMO_PASSWORD` for HTTP Basic Auth; only `GET /health` is unauthenticated and returns `{"status": "ok", "app": "caption-market", ...}`).

CLI demo commands share the same buyer logic:
- `python -m market ask` — live Cognee recall & ranking (exits `0` on selection, non-zero on refusal/error)
- `python -m market buy --launch-peers` — live Cognee recall + encrypted A2A order + validated WebVTT
- `python -m market feedback speakers --cap 5` — append `F1` correction to `harbor_rules_v1`
- `python -m market ask-build` — recall the reviewed build decision checkpoint from `caption_build_v1`

## Testing, Coverage, Security & Measured Performance

```bash
python -m pytest -q --ignore=tests/test_restart.py --cov=market --cov-report=term-missing --cov-fail-under=85
python -m coverage json -o .market-state/coverage.json
python -m bandit -r market -ll
python -m pip_audit
python -m pip check
git diff --check
```

- **Offline + multi-process loopback suite:** 37 tests (including 330 Hypothesis property/tamper/fuzz cases), **90.90% total statement coverage** (every module `>= 87%`), **0 Bandit findings**.
- **SCA disclosure (`pip-audit`):** 4 open advisories on transitive `orjson==3.13.0` (`PYSEC-2026-4403..4406`, latest on PyPI, pulled by `dlt` under `cognee==1.6.13`; unused by `market/`).
- **Measured same-operation encrypted order latency (`n = 20`, full verified 2-hop TLS 1.3 + AES-256-GCM + A2A + VTT validation):**
  - Fresh server & TLS per order vs persistent peers + reused TLS 1.3 session: median **`5.626 ms -> 0.844 ms`** (**`6.67×`**; p95 `6.723 ms -> 0.966 ms`, one-time startup `3.196 ms`).
  - Persistent peers reconnect vs keepalive reuse: median **`2.179 ms -> 0.844 ms`** (**`2.58×`**; p95 `2.360 ms -> 0.966 ms`).
- **Live Cognee restart suite (opt-in after provider authorization):** `python -m pytest -q tests/test_restart.py`.

## Deployment (Luxor Sandbox)

Cloud deployment to Luxor (`deploy/` and `plans/deploy/`) is owned by **LUXTR**; see [plans/deploy/luxor_runbook.md](plans/deploy/luxor_runbook.md) for the live sandbox interface and verification steps.
