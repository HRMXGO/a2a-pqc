# Luxor sandbox deployment runbook (A2A_PQC)

Owner: LUXTR (deployment). Scope: `deploy/` and `plans/deploy/` only. The app plan is still being selected,
so the deploy is app-agnostic: it runs whatever uvicorn target (`APP_MODULE`) or command (`START_CMD`) the
chosen plan ships, and falls back to `deploy/smoke_app.py` (a FastAPI `/health` app) until the app exists.

Status: step 1 (CLI + docs) done; step 2 (sandbox) done; step 3 public /health done 12:33 PST.

## Live deployment

| Item | Value |
|---|---|
| Public URL | https://onpc6orhoecjhrkcs26levhc6nbzw2fg--ednmwp.us.sb.luxor.sh (health: `/health`) |
| Sandbox | name `a2a-pqc`, id `01a27b66-4b4d-77e6-985c-061f3aafe62a`, 2 vCPU / 4096 MB / 10 GiB, created 2026-12-15 12:30 PST |
| Lifetime | `timeout_at` 2026-12-16 20:30 UTC (24h, not sticky); after that it pauses (disk + memory kept) |
| Credits | $100.00 event credits, $0 paid (12:30 PST); no payment, top-up or upgrade done |
| Network | `RESTRICTED` (`NEVER_PURCHASED`): an allowlist, not a block. Verified 200/401 from pypi.org, github.com, api.openai.com, generativelanguage.googleapis.com; example.com does not resolve. An LLM/embedding provider not on the list will fail: test it with `luxor sandbox exec --session a2a-pqc -c 'curl -sS -o /dev/null -w %{http_code} https://HOST'` before relying on it. Full network needs a credit purchase: coordinator decision. |
| Guest | Ubuntu 24.04.5 x86_64, user `tenki`, HOME `/home/tenki`, system Python 3.12.3, `uv` preinstalled; app venv is uv Python 3.13.14 |

## 1. Luxor CLI facts (luxor v2.27.2, `~/.local/bin/luxor`, API https://api.luxor.ai)

Luxor Agent Cloud is the rebranded Tenki sandbox service (help text still says `tenki`, preview hosts end in
`.sb.tenki.sh`). Docs: https://luxor.ai/docs/ (sandbox/quickstart, sandbox/sessions, sandbox/volumes, pricing).

| Need | Command |
|---|---|
| Login state | `luxor status` (shows `Logged in`/`Logged out`); `luxor auth token >/dev/null` exits 0 when signed in |
| Log in | `luxor login` (browser) or `luxor login --no-browser`; headless: `luxor login --api-key <key>` |
| Credits | `luxor billing balance`; per-day spend `luxor billing usage`; per-sandbox `luxor sandbox cost <name>` |
| Create | `luxor sandbox create --name a2a-pqc --max-duration 24h --cpu 2 --memory-mb 4096 --disk-size-gb 10` |
| List / get | `luxor sandbox list`, `luxor sandbox get <name> --json` |
| Run a command | `luxor sandbox exec --session <name> -c '<shell line>'` (without `-c` it is execve: no pipes/redirects) |
| Start a daemon | `exec -c 'cmd >log 2>&1 &'` - BOTH streams must be redirected or exec blocks until the process exits |
| Copy a file in | `luxor sandbox write --session <name> --path /home/tenki/x --data-file ./x` (rooted at `/home/tenki`) |
| Public HTTPS URL | `luxor sandbox expose <port> --session <name>` (deprecated but works) or `luxor sandbox preview-url create --session <name> --port <port>`; use the returned URL, the host pattern is not a stable contract |
| List exposures | `luxor sandbox ports --session <name>` |
| Pause / resume | `luxor sandbox pause <name>` / `luxor sandbox resume <name>` (memory + disk kept; connections dropped) |
| Persistent volume | `luxor sandbox volume create --name x --size 1GiB`; attach at create `--volume <id>:/home/tenki/state` |
| Teardown | `luxor sandbox terminate <name>` (deletes its preview URLs too) |

## Limits and billing (read before creating anything)

- Default sandbox: 2 vCPU, 4096 MB, 5 GiB root disk; about $0.17/hour at list price, drawn from credits.
- New accounts get $100 free credits only when a payment method is added; adding one also turns on
  auto-reload ($20 when the balance drops below $5). Rule for this repo: free credits only. Never top up,
  upgrade, or buy. If the balance is low, or the CLI asks for a purchase, stop and tell the coordinator.
- Docs: "new sandboxes stay restricted until the workspace buys credits" (network). If outbound HTTPS is
  blocked without a purchase, that is a coordinator decision, not ours.
- Lifetime: a session without `--max-duration` times out 30 minutes after create (running commands do not
  extend it). Max at create is 24h; `--sticky` runs until terminated (costs credits continuously). We use
  `--max-duration 24h` (covers the 4:30 PM PST submission) instead of sticky.
- Storage (volumes, snapshots) is $0.20/GiB/month from the first byte, from the same credit pool.
- Exposing a port needs inbound allowed (default true). Each workspace has a preview-URL cap; terminating a
  session deletes its preview URLs.
