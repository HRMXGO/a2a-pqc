# Caption Desk · Phase 6 Report (App-Served Web Page, Three Required Controls, Encryption Badges & Hardened API)

- **Timestamp:** `2026-12-15 13:16:12 PST -0800`
- **Lane / Branch:** `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` on `cd/p6-web-console`
- **Plan used:** `plans/codex/a2a_market_20261215_120859_v2.1.md` (`71da73c`) + `plans/codex/a2a_market_handoff_20261215_121457.md` (`9bb6ece`)
- **Approved scope:** P6 · single app-served responsive three-column web console (`GET /` + vanilla HTML/CSS/JS, zero frontend toolchain), three large exact-label controls (**Restart buyer**, **Cut Cognee** / **Restore Cognee**, **Ask about our build**), two per-order encryption badges (**Connection**, **Sealed message**), interactive Cognee graph-link explorer, WebVTT preview & Blob download, hardened aiohttp API with HTTP Basic Auth for exposed mode, origin/CSRF/size/CSP guards, `python -m market serve`, and comprehensive tests.
- **Code Commit / Entire Checkpoint:** `82ffa47c9bef6716ef9b56ea987ae5982a80eef5` · `01M9XS06WYKNYV52TH6NJZ0G9K` (Antigravity `gemini-4-neon-xhigh`)
- **Entire Trail:** https://entire.com/et/a2a-pqc/-/trails/7 (`a2a-pqc/7`)

## Implementation Summary

- Implemented `market/web.py`:
  - `GET /health` (sole unauthenticated route) returning `{"status": "ok", "app": "caption-market", "run": ..., "buyer_pid": ..., "memory_connected": ...}` (matches LUXTR `EXPECT_APP=caption-market`, distinct from `deploy-smoke`).
  - Fixed static allowlist (`/`, `/static/style.css`, `/static/app.js`) preventing directory traversal; zero secrets in JS bundle.
  - Security middleware enforcing restrictive same-origin CSP (`default-src 'self'`, no inline scripts), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` on `/api/*`, no CORS, no redirects, 4 KiB API body cap, exact `Origin` + `X-Caption-Desk: 1` header check on `POST /api/*`, and constant-time (`hmac.compare_digest`) HTTP Basic Auth (`MARKET_DEMO_USER` / `MARKET_DEMO_PASSWORD`) mandatory whenever `HOST` is non-loopback (refuses startup on `0.0.0.0` without password).
  - Fixed same-origin API routes: `/api/ask`, `/api/buy`, `/api/feedback`, `/api/restart-buyer`, `/api/cognee-access`, `/api/build-answer`.
  - `serve_app` launches `PeerCluster` (3 persistent TLS 1.3 loopback peers) + `BuyerWorkerController` (restartable Cognee-owning buyer child process) on startup and reaps all children on shutdown.
- Built simple, plain-language, responsive one-page UI in `market/static/{index.html,style.css,app.js}`:
  - Three columns (Marketplace, Decision timeline + Order protection badges + Cue preview, Memory with sources, excerpts, and clickable graph links revealing real relationship & dataset in-page), stacking vertically below `960px`.
  - Three prominent top controls with exact labels: **Restart buyer**, **Cut Cognee** (toggles to **Restore Cognee**), and **Ask about our build**.
  - Uses `textContent` / DOM nodes exclusively (zero `innerHTML`, zero `localStorage`), accessible `aria-live="polite"` status banner, keyboard-navigable controls, disabled busy states, and local Blob download for validated `.vtt`.
- Wired `python -m market serve` into `market/__main__.py`.
- Added comprehensive in-process and live multi-process `serve_app` tests in `tests/test_web.py`.

## Files Changed

- `market/web.py` (`+441 / -0`)
- `market/static/index.html` (`+133 / -0`)
- `market/static/style.css` (`+485 / -0`)
- `market/static/app.js` (`+496 / -0`)
- `market/__main__.py` (`+15 / -1`)
- `tests/test_web.py` (`+382 / -0`)
- `tests/test_buyer.py` (`+0 / -4`, removed obsolete `serve` unimplemented stub assertion)

## Tests & Coverage Gate

Exact commands run:
- `.venv/bin/python -m pytest -q --cov=market --cov-report=term-missing --cov-fail-under=85` -> **37 passed in 3.39s, 0 warnings**
- `.venv/bin/python -m coverage json -o .market-state/coverage.json` -> exit 0
- `.venv/bin/python -m bandit -r market -ll` -> exit 0 (0 issues across Low/Medium/High)
- `git diff --check` -> exit 0

Coverage gate (threshold `>= 85%` per file and overall): **PASS (90.90% overall; every module >= 87%)**

| File | Stmts | Miss | Cover |
|---|---:|---:|---:|
| `market/__init__.py` | 0 | 0 | 100% |
| `market/__main__.py` | 150 | 19 | 87% |
| `market/buyer.py` | 243 | 4 | 98% |
| `market/memory.py` | 544 | 59 | 89% |
| `market/peers.py` | 528 | 71 | 87% |
| `market/web.py` | 275 | 18 | 93% |
| `market/wire.py` | 436 | 27 | 94% |
| **TOTAL** | **2176** | **198** | **90.90%** |

Static assets limitation: HTML/CSS/JS are not covered by Python statement coverage; their content, button labels, absence of `innerHTML`/`localStorage`, and CSP compliance are verified in `tests/test_web.py`, and live browser inspection (desktop + mobile widths) runs in P7.

## Performance & Latency

- All 37 tests (including multi-process `PeerCluster`, `BuyerWorkerController`, `serve_app` live restart, 20-iter paired latency benchmark, and 330 Hypothesis examples) completed in `3.39s`. No regression introduced.

## Invariants Verified

1. **Exposed-mode fail-closed auth:** `create_web_app(..., host="0.0.0.0")` without `MARKET_DEMO_PASSWORD` refuses startup (`auth_required`); with password set, anonymous `/` and `/api/*` return `401` while `GET /health` returns `200` (`app="caption-market"`).
2. **CSRF/Origin/Size/Header hardening:** Foreign `Origin` returns `403 forbidden_origin`, missing `X-Caption-Desk: 1` returns `403 missing_csrf_header`, non-JSON or >4 KiB body returns `400`, path traversal returns `404`, and API responses carry `Cache-Control: no-store`.
3. **Full demo control flow:** Initial `ask`/`buy` hires Mint -> `feedback speakers cap 5` -> `restart-buyer` changes PID & recalls Pine -> `buy` delivers labeled VTT (`Ana: Doors open.`) with both encryption badges -> `cognee-access connected=false` refuses `buy` (503) with zero broker hits and persists across restart -> restore + `build-answer` cites checkpoint `01M9XPZNB47866NTK3HW3EGTJF`.
4. **Live subprocess `serve_app`:** Verified real `PeerCluster` + `BuyerWorkerController` startup, `/health` buyer PID, and `POST /api/restart-buyer` producing a distinct new child PID.

## Risks & Follow-Up

- **Pending gate (P2L + P7 live):** All offline/multi-process layers (P1–P6) are now built and green. Live Anthropic Opus 5.5 + Cognee `remember`/`recall`, `tests/test_restart.py`, browser rendering check (desktop + mobile), and final README await coordinator paid-API authorization.

## Completion Verdict

**COMPLETE (GREEN — OFFLINE & MULTI-PROCESS LOCAL)** — Ready to merge Trail #7, then execute P2L + P7 live E2E upon coordinator authorization.
