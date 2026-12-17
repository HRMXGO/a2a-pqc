# Luxor sandbox deployment runbook (A2A_PQC)

Owner: LUXTR (deployment). Scope: `deploy/` and `plans/deploy/` only. Implementer: AGYBLD (Caption Desk,
`plans/codex/a2a_market_build_state_20261215_121457.md`, handoff `plans/codex/a2a_market_handoff_20261215_121457.md:195-205`).

Status 18:28 PST, 2026-12-16: **`demo4` live again** after the timeout pause: resumed, restarted, TLS leaves
rotated, 12/12 read-only checks passed (see the 18:24 log). The sandbox serves `2d6a80b028dfaa58368b39e71aa778027258423e`,
final main at 01:00 (Trail #44, the 💡House rename, on top of chat, voice, session
memory, pinned notes, rule history, the lighthouse avatar and contract memory) on the fresh run
`MARKET_RUN=demo4`: captions and contract review in Cognee, uncorrected, and the chat reads messages with
Gemini Decision 2. Main has moved on since (the grocery agents); that is not deployed. Nothing was deleted:
`demo`, `demo2`, `demo3` and `stage` are kept. See "Demo run log". The P8 review fixes (trail_13 B1/I1/I2, trail_1 I4, trail_8_9_10 I2) are in Trails 23-25.

## Live deployment

| Item | Value |
|---|---|
| Public URL | Not recorded in the repo. Print it with `deploy/luxor_deploy.sh url`. The coordinator has it. `GET /health` is open; everything else needs the demo Basic Auth. |
| Release | `2d6a80b028dfaa58368b39e71aa778027258423e` on `MARKET_RUN=demo4` (previous release `dc0d464`, for rollback; it has no chat, and it was never run against `demo4`'s store, so prefer a fresh run over a rollback). `dc0d464` served `demo3`; `4fb0139` served `stage` at P8. |
| Chat intent reader | Gemini Decision 2: `GEMINI_API_KEY` reaches the release's `.env` through `~/.deploy/intent.env` (600), the only place the app reads it (see the 00:59 log). Without the key the chat uses keyword rules. `deploy/luxor_deploy.sh status` prints which. |
| Sandbox | name `a2a-pqc` (id: `luxor sandbox get a2a-pqc`; not recorded here), 2 vCPU / 4096 MB / 10 GiB, created 12:30 PST |
| Lifetime | `timeout_at` 2026-12-18 02:24:58 UTC (18:24 PST Dec 17; 24 h from the last resume, not sticky). At the timeout the sandbox pauses and keeps **disk only**: a resume is a cold boot, no process survives, and the app stays down until `deploy/luxor_deploy.sh restart` (then run the read-only verifier). Tested at the first timeout, 2026-12-16 20:30 UTC; see the 18:24 log. |
| Credits | $100.00 in event credits and $0 paid at 12:30. At 22:06: $98.41 available, $1.58 spent, $0 paid. At 00:59 on 2026-12-16: $97.94 available, $2.06 spent, $0 paid. At 18:28: $96.02 available, $3.97 spent, $0 paid. (Cognee's LLM calls bill the provider key, not Luxor.) No payment, top-up or upgrade. |
| Guest | Ubuntu 24.04.5 x86_64, user `tenki`, HOME `/home/tenki`, system Python 3.12.3, `uv` preinstalled. The venv uses uv Python 3.13.14. |
| Verified | cognee 1.6.13 installs and imports; `cognee[anthropic]==1.6.13` comes from requirements. MiniLM is warm: 384 dims, 87 MB in `~/state/models`. Disk is 4.4 of 9.8 GB used. |

### Network: `RESTRICTED` (`NEVER_PURCHASED`) is an allowlist, not a block

These hosts were verified from inside the sandbox:

| Host | Result |
|---|---|
| pypi.org (and package downloads) | 200 |
| github.com, including uv's Python download | 200 |
| api.anthropic.com | 405 to GET, so it is reachable |
| huggingface.co | 307 to `us.aws.cdn.hf.co`. The full 90 MB `model.onnx` downloaded (200). |
| api.openai.com | 401, reachable |
| example.com | does not resolve |

Inbound, the preview host answers HTTPS only: plain `http://` on the same host times out (no listener, no
redirect), so Basic Auth credentials never cross a cleartext hop (checked 14:50 PST).

A host that is not on the allowlist fails DNS. Test a new host before relying on it:
`luxor sandbox exec --session a2a-pqc -c 'curl -sS -o /dev/null -w %{http_code} https://HOST'`.
Full network access needs a credit purchase, which is the coordinator's decision, not ours.

## Commands (from the repo root, on the Mac)

```bash
deploy/luxor_deploy.sh                 # deploy: release HEAD, install, inject .env, warm model, start, check, print PUBLIC_URL
deploy/luxor_deploy.sh status          # release SHA, served run, supervisor, local health, sizes, preview URL
deploy/luxor_deploy.sh config          # show the saved app.conf (changes only keys you set explicitly)
deploy/luxor_deploy.sh logs            # tail ~/.deploy/logs/app.log (LINES_N=200 for more)
deploy/luxor_deploy.sh restart         # restart with the SAVED app.conf; no sync, no .env refresh
deploy/luxor_deploy.sh stop            # stop the app (before CLI init/load: single Cognee owner)
deploy/luxor_deploy.sh run CMD...      # one-off command in ~/app with the app's exact env
deploy/luxor_deploy.sh bootstrap-run R # check-config + init (--grocery-seed demo if protected) + load (+ load-contracts + load-groceries) + load-build; never feedback
deploy/luxor_deploy.sh switch-run R    # serve run R (MARKET_RUN in app.conf), restart, /health must say run=R
deploy/luxor_deploy.sh reset-run R     # move a broken run's state aside (nothing deleted)
deploy/luxor_deploy.sh run-state R     # initialized / loaded / built / contracts / groceries / corrected (F1, F2 or F3) / checkpoint
deploy/luxor_deploy.sh rollback        # previous release back + restart with the same app.conf; ~/state untouched
deploy/luxor_deploy.sh warm            # re-download/load MiniLM into ~/state/models (0.1 s when cached)
deploy/luxor_deploy.sh verify          # Python, egress (pypi/anthropic/huggingface/github), cognee import, warmup
deploy/luxor_deploy.sh url | ssh
```

**The served app's config lives in the sandbox** (`~/.deploy/app.conf`: `START_CMD`, `APP_EXTRA_ENV` with
`MARKET_RUN`, `EXPECT_APP`, `PROTECTED_RUNS`, port, health path). `deploy`, `restart`, `rollback` and
`switch-run` change only the keys set explicitly in the calling shell, so a restart or rollback from a fresh
terminal keeps `market serve` on the same run (trail_13 I1: it used to swap in the smoke app). A config with
no `START_CMD`/`APP_MODULE` is refused unless `SMOKE=1`, and the public health check must match the saved
`EXPECT_APP` and `MARKET_RUN`.

**Write guards (trail_13 B1, F4).** `run ... feedback` (stores the next F1, F2 or F3 rule version; versions are never removed) needs `ALLOW_WRITES=1` and is
always refused on a protected run (`PROTECTED_RUNS`, default `demo`), whether the run comes from `MARKET_RUN`
or `--run`. The verifier reads the served run from `/health` before any step; its write steps (`feedback`,
`cut`, `restore`, and `purchase:` when the selected offer is a `grocery_basket`, which advances the demo week in `grocery_orders.json`) need `--allow-writes` and are always refused when the served run is protected. On a protected demo
run only read-only steps (`anon`, `page`, `health`, `state`, `ask`, caption/contract `buy`/`purchase`, `search`, `chat`, `build`) are possible.

`run-state` reads the app's own markers (`loading.json` is written when a load starts and never cleared,
`ready.json` when it finishes, `build_checkpoint_id` after load-build, `expected_rule_count`/`contract_expected_rule_count`/`grocery_expected_rule_count` +1 per saved F1/F2/F3 version, and `grocery_orders.json` `delivered`).
`bootstrap-run` passes `--grocery-seed demo` for protected runs and refuses a name that already had a load attempt; `switch-run` refuses a run that is not
loaded and built, and a protected run that is already corrected or has `grocery_delivered>0`.

Each run of `deploy` does the following, in about 10 s once the venv is warm:

1. Checks the login (`luxor auth token`) and prints the balance.
2. Creates the sandbox if it is missing, resumes it if it is paused, or reuses it.
3. Gets the preview URL for :8000, reusing an existing one, before the app starts.
4. Uploads `deploy/luxor_remote.sh` and `~/.deploy/app.conf`.
5. Builds the release with `git archive DEPLOY_REF` (default HEAD). It holds committed files only, minus
   `plans/`, agent config directories and any `.env*` except `.env.example`.
6. Uploads the release and swaps it into `~/app`, keeping the old one at `~/app.prev`.
7. Uploads the local `.env` to `~/.deploy/app.env` (mode 600).
8. Installs `requirements.txt` with `uv pip`, plus `-e .` if there is a `pyproject.toml`.
9. Runs `warm`, then `start`. The app runs under a detached (`setsid`) supervisor loop that restarts it if
   it exits.
10. Waits for local health, then public health (up to 120 s).

Uncommitted changes are not deployed. Commit first, or set `DEPLOY_REF=<sha>`.

## Agreed app interface (AGYBLD handoff:195-205)

| Setting | Value |
|---|---|
| `START_CMD` | `exec python -m market serve`, run from `~/app` with `~/venv` first on PATH (`~/app/.venv` links to it) |
| Port and health | `APP_PORT=8000`, `HEALTH_PATH=/health` |
| Health check | `EXPECT_APP=caption-market`. Any non-smoke deploy also fails if `/health` still says `app=deploy-smoke`. |
| Python | `PYTHON_VERSION=3.13` |
| Supervisor exports | `HOST=0.0.0.0`, `PORT`, `APP_STATE_DIR=/home/tenki/state`, `SYSTEM_ROOT_DIRECTORY`, `DATA_ROOT_DIRECTORY`, `COGNEE_LOGS_DIR`, `FASTEMBED_CACHE_PATH`, `HF_HOME`, `PUBLIC_ORIGIN` and `MARKET_ORIGIN` (both set to the public URL) |
| Non-secret extras | `APP_EXTRA_ENV='MARKET_RUN=demo'` (live demo); `stage` is the corrected rehearsal store |
| Secrets | The local `.env` (provider keys and the coordinator's `LLM_*`/`EMBEDDING_*` settings) is parsed with python-dotenv and exported into the app process. Values are never printed. Keys that are local paths are stripped from the copy: the Cognee roots, `COGNEE_ENV_FILE`, `FASTEMBED_CACHE_PATH`, `HF_HOME` and `APP_STATE_DIR`. |
| `COGNEE_ENV_FILE` | Points at the empty `~/.deploy/cognee.env` (mode 600). Cognee 1.6.13 loads a dotenv with override=True, so no dotenv may override the roots. `~/app/.env` does not exist. |
| Exposure | Only :8000 is exposed, over HTTPS. **Access control is the demo Basic Auth password, not the URL.** Treat the preview URL as public: Luxor adds no auth layer, the repo goes public, and commits before trail_1 I4 named the host. Per v2.1 only `GET /health` (status, app id, run name, buyer pid) is anonymous; every page and API call needs the password. Rotate it (new `deploy/.env.luxor`, redeploy) if it ever leaks. |

### Demo login (HTTP Basic Auth)

`market serve` refuses to bind `0.0.0.0` without `MARKET_DEMO_PASSWORD`. The local `.env` has only the six
provider keys, so the deploy appends a second private file, `deploy/.env.luxor`. It is mode 600, gitignored
by `.env.*`, and generated with `secrets.token_urlsafe(18)`. It holds `MARKET_DEMO_USER=producer` and
`MARKET_DEMO_PASSWORD`. Only `GET /health` is anonymous. To read the password locally, without it reaching
any log, run `grep MARKET_DEMO_PASSWORD deploy/.env.luxor` yourself. Through the Luxor edge (HTTP/2), an
anonymous request gets `401` with `www-authenticate: Basic realm="Caption Desk"`, so browsers show a login
prompt.

## Runs (one sandbox, separate Cognee stores per `MARKET_RUN`)

| Run | State | Use |
|---|---|---|
| `demo4` | Loaded at 00:59 on 2026-12-16 on release `2d6a80b`: captions (`rules=1`) and contract memory (`contracts=1 contract_rules=1`), built, uncorrected. Protected. | **Served now.** |
| `demo3` | Loaded at 22:04 on release `dc0d464` with contract memory. A caption rule was saved through the app after 22:06 (`rules=2 corrected=1` at 00:58; no tooling wrote it). Protected. | Served from 22:05 to 00:59. Kept; never serve it for a fresh demo. |
| `demo2` | Loaded and built at 16:51 on release `cab8100`, uncorrected (`rules=1`), no contract memory. Protected. | Served from 16:52 to 22:04 (the demo restart). Kept. |
| `demo` | Loaded and built on `6b2a29e`; **corrected during the live demo** (`rules=2` at 21:35). Protected. | Served the demo until 16:50. Kept as evidence; never serve it for a fresh demo. |
| `stage` | Loaded at P8 on `4fb0139`, then **corrected** (F1 written by the P8 verifier), so it picks Pine. | Rehearsal of writing steps only (`--allow-writes`). Never serve it for the demo. |
| `rehearsal` | Initialized, never loaded. | Spare name for a bootstrap. |
| `*.aborted-*`, `*.reset-*` | Moved-aside state. | Evidence only; delete after the demo. |

Corrections are versioned per run (README "Rule history"): a different rule is stored as the next version
(`F1 v2`, ...) and becomes 💡House's rule, the same rule is a no-op, and no version is ever removed (at most 20
per product per run). A corrected run can be taught back to the brief's rule as a new version, but its
history keeps every step, so a new run name is still the only clean reset.

**What "protected" covers.** `PROTECTED_RUNS` (now `demo demo2 demo3 demo4`, saved in `app.conf`) makes the deploy tooling
and the verifier refuse `feedback`, `cut` and `restore` on those runs. It does not and must not block the app:
the page saves a rule into the served run by design (since `2d6a80b`: teach 💡House in the chat or by voice,
then **Make this a permanent rule**). That is the live learning moment, and it is how `demo` and `demo3`
became corrected. To show the demo again from the start, reset as below.

**Reset the demo to the beginning (about 70 s of downtime; nothing deleted):**

```bash
deploy/luxor_deploy.sh stop
deploy/luxor_deploy.sh bootstrap-run demo5           # fresh name: check-config, init (--grocery-seed demo), load, load-contracts, load-groceries, load-build; never feedback
PROTECTED_RUNS='demo demo2 demo3 demo4 demo5' deploy/luxor_deploy.sh switch-run demo5
python3 -I deploy/luxor_verify_app.py --expect-run=demo5 --protected-runs=demo,demo2,demo3,demo4,demo5 \
  "$(deploy/luxor_deploy.sh url)" health state:gemini search:captions:Mint "search:contract review:Cedar,Willow" \
  "chat:I need a full clause review of a contract:Cedar,Willow" \
  "chat:Veggies and fruit for the week, under \$60:Corner"
```

`bootstrap-run` works from the release already deployed (no redeploy). With the app left running instead of
stopped, the downtime is only the `switch-run` restart (a few seconds), because runs have separate stores.

## Demo procedure (fresh uncorrected run; replaces the P8 switch procedure)

```bash
DEPLOY_REF=<main sha> NO_START=1 START_CMD='exec python -m market serve' EXPECT_APP=caption-market \
  deploy/luxor_deploy.sh                  # release + deps + .env/.env.luxor + MiniLM warm; app left stopped
deploy/luxor_deploy.sh bootstrap-run demo # check-config, init, load (ONCE, live Anthropic), load-build. No feedback.
deploy/luxor_deploy.sh switch-run demo    # serve demo; public /health must say app=caption-market run=demo
python3 -I deploy/luxor_verify_app.py --expect-run=demo "$(deploy/luxor_deploy.sh url)" anon page \
  "search:captions:Mint,Pine,Oak" "search:contract review:Cedar,Willow" "search:boba tea nearby:none" \
  purchase:captions:Mint build:<checkpoint from data/build_decision.txt>
```

(From another checkout, add `--env-file=<path to deploy/.env.luxor>`; the verifier reads the demo login there.)

Since `2d6a80b` the verifier also has `state[:PARSER]` (prints and checks the chat's intent parser, e.g.
`state:gemini`), `page-has:TEXT`, `page-lacks:TEXT` and `chat:MESSAGE[:EXPECT]` (a new conversation through
`/api/chat`, as the chat box sends it; EXPECT as for `search`). A chat message may keep that conversation's
filters in Cognee session memory; it never buys and never saves a rule, so it is safe on a protected run.

Read-only verification only: `buy:Mint` asserts the pre-correction winner. The demo itself performs the
correction, the restart and the cut in front of the audience. Never run `feedback`, `cut` or `restore`
against `demo` before the demo; the tooling refuses all three.

## Recovery: a load or feedback failed on a run

The app never reloads a dirty run (a failed load leaves `store_not_clean`, a failed feedback leaves the run
refusing reads until rebuilt), by design. Recover by moving to a fresh run name; never edit the store.

```bash
deploy/luxor_deploy.sh status                       # which run is served, is the app up
deploy/luxor_deploy.sh logs                         # the failure (no secrets are logged)
deploy/luxor_deploy.sh bootstrap-run demo2          # fresh name: init, load, load-build (about 1 min)
deploy/luxor_deploy.sh switch-run demo2             # serve it; /health must say run=demo2
python3 -I deploy/luxor_verify_app.py --expect-run=demo2 --protected-runs=demo,demo2 "$(deploy/luxor_deploy.sh url)" \
  anon page buy:Mint build:<checkpoint>
deploy/luxor_deploy.sh reset-run demo               # optional: move the broken run aside (nothing deleted)
```

Add the new name to the protected list before verifying (`PROTECTED_RUNS='demo demo2' deploy/luxor_deploy.sh
config`). If the failure is the release, not the run: `deploy/luxor_deploy.sh rollback` (same app.conf,
same run), or `DEPLOY_REF=<last green sha> NO_START=1 deploy/luxor_deploy.sh` then `restart`. A load costs
one round of live Anthropic calls; stay within the coordinator's go.

## Demo run log

The coordinator's GO came at 15:34 PST for main `6b2a29e` (UIX, CRX and FIXF merged). The script ran the
runbook's demo procedure; the release is `6b2a29e`, while the tooling came from the same main.

| PST | Step | Result |
|---|---|---|
| 15:34:55 | Gate: offline suite on `6b2a29e` | Passed in 16 s. Decision checkpoint `01M9XVCCJDESHFF8V6NTQWWMRK`; F1 rule-count semantics unchanged. |
| 15:35:11 | `NO_START` deploy | 47 files, deps unchanged, MiniLM warm. `stage` stopped. |
| 15:35:24 | `bootstrap-run demo` | Before: `demo` absent. `check-config` OK, `init` (broker plus all seller peers), live `load` 15 s (`status loaded`, verified evidence edges, load-time decision **Mint M1**, with Pine P1 eligible), `load-build` 15 s with checkpoint `01M9XVCCJDESHFF8V6NTQWWMRK`. After: `loaded=1 built=1 rules=1 corrected=0`. |
| 15:36:26 | `switch-run demo` | Guards passed (loaded, built, not corrected). Public `/health`: `app=caption-market`, `run=demo`, `memory_connected true`. |
| 15:37:05 | Read-only verifier on the public URL | Every step passed (table below). |
| 15:37:20 | `run-state demo` | Still `rules=1 corrected=0`: verification wrote nothing. |

| Check | Result |
|---|---|
| `anon` | `/health` 200; anonymous `GET /` 401 with a Basic challenge; anonymous `POST /api/buy` 401 |
| `page` | Authenticated `GET /` 200 in 180 ms, title "Caption Desk · Workshop caption marketplace", CSP, assets 200 |
| Search "captions" | Scored and ranked: Mint M1 basic 2 cr (100, selected), Pine P2 basic 3 cr (98), Pine P1 speakers 4 cr (96), Oak O1 speakers 5 cr (94) |
| Search "contract review" | `product=contract_review`: Cedar C1 scan 3 cr (100, selected), Willow W1 full 5 cr (96), Cedar C2 full 6 cr (94) |
| Search "boba tea nearby" | `status=empty`, no offers |
| Buy the pre-correction best match | Search "captions", then `POST /api/buy` for M1: hired **Mint**, 200 in 0.5 s, `hop1_group` and `hop2_group` X25519MLKEM768 (`handshake_probe`) |
| Ask about our build | `POST /api/build-answer` 200 in 1.1 s, `checkpoint_id=01M9XVCCJDESHFF8V6NTQWWMRK` |

**15:48 code-only redeploy of `07907ad`** (UIX: caption style choice before the one-time correction;
`market/static/{app.js,index.html,style.css}` only). Before touching the sandbox, the script confirmed that
data, `memory.py`, dependencies, the seller registry and the checkpoint were unchanged since `6b2a29e`, and the
offline suite passed (295). A normal `deploy` kept the saved config (`run=demo`): no init, load, load-build or
feedback; the app restarted once (about 6 s). Recheck on the public URL: `anon`, `page`, and the three
searches passed with the same scores as above. `run-state demo` was identical before and after
(`rules=1 corrected=0`). The served `index.html`, `app.js` and `style.css` match `07907ad` byte for byte.

**16:05 code-only redeploy of `d10aa3f`** (UIX: visible brand renamed to "A2A SS Marketplace";
`market/static/index.html` only; `/health` app id still `caption-market`). Same gate and procedure. The
recheck passed with `--expect-title="A2A SS Marketplace"` (served title `A2A SS Marketplace*`), the three
searches gave the same scores, `run-state demo` was identical before and after, and the served
`index.html` matches `d10aa3f` byte for byte. The verifier's page title and app id are parameters since
Trail #32, so a rename no longer fails the page check.

**16:29:45 code-only redeploy of `cab8100`** (UIX `c5a2d4e` neutral search with product-specific offers and
rules, `cab8100` progress and elapsed time on save and restart; `market/static/{app.js,index.html,style.css}`
only; `/health` app id still `caption-market`). The coordinator asked for it NOW at 16:29, a minute before the
demo, so the offline gate was skipped before deploying after a manual check that only static files changed;
it ran right after (296 passed). Same saved config (`run=demo`), no init, load, load-build or feedback; live
at 16:30:04. Recheck on the public URL passed: `anon`, `page` (title `A2A SS Marketplace*`), `health`
(`run=demo`, `memory_connected true`), and search "contract review" (Cedar C1 100 selected, Willow W1 96,
Cedar C2 94). `run-state demo` afterwards: `rules=1 corrected=0`.

**16:50 reset to `demo2`**. The user wanted a fresh start for 💡House. The coordinator started a new run
and kept `demo` with the correction made during the demo.

| PST | Step | Result |
|---|---|---|
| 16:50:49 | `stop` | App down (public URL unavailable from here) |
| 16:50:51 | `bootstrap-run demo2` on release `cab8100` | Before: `demo2` absent. `check-config` OK; `init` gave roles broker, mint, pine, oak, cedar, willow; live `load` and `load-build` (checkpoint `01M9XVCCJDESHFF8V6NTQWWMRK`). After: `loaded=1 built=1 rules=1 corrected=0`. |
| 16:51:55 | `PROTECTED_RUNS='demo demo2' switch-run demo2` | Guards passed. Public `/health`: `run=demo2`, `memory_connected true` at 16:52:01. |
| 16:52:10 | Read-only check | `health` PASS; search "captions" selected **Mint M1** (100), then Pine P2 98, Pine P1 96, Oak O1 94 |

Downtime: 16:50:49 to 16:52:01, about 72 s. Protected runs since then: `demo demo2`. At 21:35 the sandbox
still serves `cab8100` on `demo2` (`rules=1 corrected=0`), as the coordinator asked.

**22:04 contract memory on a fresh run `demo3`** (approved by the user: "go for 2."; the coordinator
approved the few cents of paid Cognee calls). CRX merged `cd/contract-memory` through a Trail; the deploy waited
until `3e5e4ec` was an ancestor of main, which is `dc0d464` (merge with UIX's UI). This release changes
`market/memory.py`, the buyer and `data/contracts.txt`, so it is not code-only: a new run was required. The
deploy tooling learned `load-contracts` first (Trail with this record): `bootstrap-run` runs it between `load`
and `load-build` when the release ships `data/contracts.txt`, and `run-state` counts the contract correction
F2 as corrected. Gate: offline suite on `dc0d464` plus that tooling, 315 passed.

| PST | Step | Result |
|---|---|---|
| 22:04:00 | `NO_START` deploy of `dc0d464` | 49 files, deps unchanged, MiniLM warm; app stopped at 22:04:09 (downtime starts) |
| 22:04:09 | `bootstrap-run demo3` | Before: `demo3` absent, `contracts_available=1`. `check-config` OK; `init` roles broker, mint, pine, oak, cedar, willow; `load` 16 s; `load-contracts` (offers C1, C2, W1 and brief B2); `load-build` 15 s, checkpoint `01M9XVCCJDESHFF8V6NTQWWMRK`. After: `loaded=1 built=1 rules=1 contracts=1 contract_rules=1 corrected=0`. Never feedback. |
| 22:05:43 | `PROTECTED_RUNS='demo demo2 demo3' switch-run demo3` | Guards passed. Public `/health` `run=demo3`, `memory_connected true` at 22:05:50 (downtime ends) |
| 22:06 | Read-only verifier on the public URL | Every step passed (below) |

Downtime: 22:04:09 to 22:05:50, about 1 min 41 s.

| Check | Result |
|---|---|
| `health` | `run=demo3`, `memory_connected true` |
| `state` (`GET /api/state`, authenticated) | `status ok`, `run=demo3`, `cutoff false`, `memory_connected true`. It has no contract field in this release; the contract memory is shown by the next two rows. |
| `page` | 200, title `A2A SS Marketplace*`, CSP, assets 200 |
| Search "captions" | Mint M1 100 (selected), Pine P2 98, Pine P1 96, Oak O1 94; recalled from Cognee `caption_offers_v1`, `harbor_rules_v1` |
| Search "contract review" | Cedar C1 scan 3 cr 100 (selected), Willow W1 full 5 cr 96, Cedar C2 full 6 cr 94; recalled from Cognee `contract_offers_v1`, `contract_rules_v1`, `contract_expected_rule_count 1` |
| `run-state demo3` | `contracts=1 contract_rules=1 corrected=0` |
| Other runs | `demo` (`rules=2 corrected=1`) and `demo2` (`rules=1 corrected=0`) unchanged since 21:35 |

A code-only redeploy onto a loaded run: `DEPLOY_REF=<sha> deploy/luxor_deploy.sh` (no `START_CMD` or
`APP_EXTRA_ENV` needed; the saved config keeps the run), then the read-only recheck and `run-state`. If the
change touches `data/`, `market/memory.py`, the seller registry or dependencies, a fresh run is needed instead.

The first scripted verification attempt (15:36:32) did not start: the verifier ran from the tooling
checkout without `--env-file` and stopped before sending a request. It was rerun at 15:37 with the flag.

**00:59 (2026-12-16) final main on a fresh run `demo4`** (the coordinator's GO, approved by the user: "I need
everything finished by the time I wake up."; the coordinator approved the few cents of paid Cognee calls). Main
`2d6a80b` (Trail #44) adds chat, voice, Cognee session memory, pinned notes, rule history and the lighthouse
avatar to contract memory, and `google-genai==3.10.0`. Checked before deploying: the app id is still
`caption-market`; the title is `A2A SS Marketplace* · LightHouse`; setup is still `init`, `load`,
`load-contracts`, `load-build`; each saved rule version adds one to `expected_rule_count`, so `run-state` still
reports corrected runs. Gate: offline suite on `2d6a80b`, 653 passed, 1 skipped; with this Trail's tooling, 656
passed, 1 skipped.

**The Gemini key.** The chat's intent reader reads `GEMINI_API_KEY` only from the release's `.env`
(`market/intent.py`), never from the process env, and a release never ships a `.env`. Without a change, every
Luxor release would have read chat messages with keyword rules even with the key in `app.env`. Now
`luxor_deploy.sh` sends only the `GEMINI_API_KEY` line to `~/.deploy/intent.env` (600, value never printed)
and drops it from `app.env`; `unpack` links `~/app/.env` to that file. Cognee reads only `COGNEE_ENV_FILE`, and
the buyer worker's env never carries the key. `generativelanguage.googleapis.com` resolves from the sandbox
(HTTP 404 to a bare GET), so it is on the allowlist. Checked in the sandbox, booleans only: `~/app/.env ->
~/.deploy/intent.env`, mode 600, one key name; no Gemini line in `app.env`; `google-genai 3.10.0` installed.

| PST | Step | Result |
|---|---|---|
| 00:59:27 | `NO_START` deploy of `2d6a80b` with this Trail's tooling, `PROTECTED_RUNS='demo demo2 demo3 demo4'` | 74 files; Gemini key to `intent.env`; deps installed; MiniLM warm; app stopped at 00:59:37 (downtime starts) |
| 00:59:40 | `bootstrap-run demo4` | Before: `demo4` absent. `check-config` OK; `init` roles broker, mint, pine, oak, cedar, willow; `load` 15 s; `load-contracts`; `load-build` 15 s, checkpoint `01M9XVCCJDESHFF8V6NTQWWMRK`. After: `loaded=1 built=1 rules=1 contracts=1 contract_rules=1 corrected=0`. Never feedback. Done at 01:01:09. |
| 01:01:12 | `switch-run demo4` | Guards passed. Public `/health` `run=demo4`, `memory_connected true` at 01:01:22 (downtime ends) |
| 01:01:46 | Read-only verifier on the public URL | Every step passed (below) |

Downtime: 00:59:37 to 01:01:22, about 1 min 45 s.

| Check | Result |
|---|---|
| `anon` | `/health` open, `app=caption-market`; anonymous `GET /` and `POST /api/buy` 401 |
| `health` | `run=demo4`, `memory_connected true` |
| `state:gemini` | `status ok`, `run=demo4`, `cutoff false`, `memory_connected true`, intent parser `gemini-decision-2` ("Gemini Decision 2"), no fallback reason |
| `page` | 200, title `A2A SS Marketplace* · LightHouse`, CSP, assets 200 (`style.css`, `voice.js`, `app.js`, `lighthouse.js`) |
| `page-has:💡House`, `page-lacks:feedback-form`, `page-lacks:Change my preferences` | 💡House is shown; the old preferences form is gone |
| Chat "I need basic captions for my workshop" | Read by Gemini Decision 2 (704 ms); captions: Mint M1 basic 2 cr 100 (selected), Pine P2 basic 3 cr 98 |
| Chat "I need a full clause review of a contract" | Read by Gemini Decision 2 (137 ms); contract review: Willow W1 full 5 cr 100 (selected), Cedar C2 full 6 cr 98 |
| Search "captions" | Mint M1 100 (selected), Pine P2 98, Pine P1 96, Oak O1 94; recalled from `caption_offers_v1`, `harbor_rules_v1` |
| Search "contract review" | Cedar C1 100 (selected), Willow W1 96, Cedar C2 94; recalled from `contract_offers_v1`, `contract_rules_v1` |
| `build` | checkpoint `01M9XVCCJDESHFF8V6NTQWWMRK` |
| `run-state demo4` after the checks | `rules=1 contracts=1 contract_rules=1 corrected=0`: no rule and no purchase on `demo4` |
| Other runs | Unchanged from before the deploy and kept on disk: `demo` `rules=2 corrected=1`, `demo2` `rules=1 corrected=0`, `stage` corrected, `demo3` `rules=2 corrected=1` (a caption rule saved through the app after 22:06; no tooling wrote it) |

The two chat messages kept their conversations' filters in Cognee session memory; that is not a rule.

Deadlines at 01:02 (both reached or replaced by 18:28, see the next entry): `init` issued `demo4`'s TLS leaves
at 00:59:41 PST, expiring about 00:59 PST on 2026-12-18; the sandbox `timeout_at` came first, 2026-12-16
20:30 UTC (12:30 PST, not sticky).

**18:24 (2026-12-16) pause, resume, restart and TLS rotation on `demo4`** (the user's GOs through the
coordinator; no deploy, no Cognee write, no paid call).

| PST | Step | Result |
|---|---|---|
| 12:31:05 | The sandbox passed `timeout_at` (20:30:31 UTC) and paused at 20:31:05 UTC | The public URL was down from then on |
| 18:22 | Read-only check | `state PAUSED`. No request was sent to the preview URL, so as not to wake it. |
| 18:24:58 | `luxor sandbox resume --wait a2a-pqc` | `RUNNING` at 18:25:32; no extend needed. New `timeout_at` 2026-12-18 02:24:58 UTC, `sticky` still false, preview URL unchanged. |
| 18:25 | `deploy/luxor_deploy.sh status` | **App down.** The resume was a cold boot (the VM booted at 02:25:30 UTC), so no process survived: the supervisor was not running (stale pid file), local health failed and public `/health` returned 502. Disk was intact: release `2d6a80b`, `MARKET_RUN=demo4`, the protected runs, the Gemini key link, and `run-state demo4` unchanged. Stopped and reported. |
| 18:26:42 | `deploy/luxor_deploy.sh restart` (the coordinator's go) | Public `/health` `run=demo4`, `memory_connected true` at 18:27:02 |
| 18:27:07 | Read-only verifier, the 12 checks of 01:01 | 12/12 PASS; the chat is read by Gemini Decision 2 |
| 18:27:41 | `stop`, then `run python -m market --run demo4 init --rotate-tls`, then `restart` | `status rotated` for broker, mint, pine, oak, cedar and willow. `not_valid_after` is 2026-12-19 02:27:43 UTC (was 2026-12-18 08:59:41 UTC). All six certificate fingerprints changed. No key material was read or printed. Public `/health` `run=demo4` at 18:27:59. |
| 18:28:09 | Read-only verifier again | 12/12 PASS, with the same results as at 01:01: chat Mint M1 100 and Willow W1 100 / Cedar C2 98, both searches, build checkpoint `01M9XVCCJDESHFF8V6NTQWWMRK` |

Downtime: from the pause at 12:31 PST to 18:27:02, because a pause stops every process; the rotation added
18:27:42 to 18:27:59, about 17 s. `run-state demo4` afterwards: `rules=1 contracts=1 contract_rules=1
corrected=0`.

**A pause keeps disk only.** After any resume, run `deploy/luxor_deploy.sh restart`, then the read-only
verifier. Next deadlines: the sandbox pauses at 2026-12-18 02:24:58 UTC (18:24 PST Dec 17). The new leaves expire
later, at 2026-12-19 02:27:43 UTC, and `serve` refuses to start once less than 1 h is left. So after a resume
on Dec 18, restart before 01:27 UTC, or rotate first.

### P8 procedure as run at 14:29 (historical; it caused trail_13 B1)

The P8 verifier ran `anon page buy feedback buy:Pine restart-buyer buy:Pine cut restore buy:Pine build:...`
against the run that was also meant for the demo, so the F1 correction landed in `stage`. The verifier and
`run` now refuse that sequence on protected runs, and the demo uses its own run.

`deploy/luxor_verify_app.py` reads the Basic Auth credentials from `deploy/.env.luxor`, never prints them,
and sends `Origin: <public URL>` and `X-Caption-Desk: 1` on API writes, as the browser does. If anything
breaks, `deploy/luxor_deploy.sh rollback` returns to the previous release, and
`DEPLOY_REF=<last green sha> deploy/luxor_deploy.sh` redeploys a known-good commit.

### P8 log

| PST | Event |
|---|---|
| 14:14 | AGYBLD named `fa6f4c8` (Trail #13) as the frozen green SHA. `NO_START=1` deploy of `fa6f4c8`: 33 files, MiniLM warm from cache in 0.3 s. `check-config` OK; `init` gave `stage` initialized. |
| 14:15:05 | `market load` started on `stage`. |
| 14:15:32 | HOLD from AGYBLD, relaying the coordinator: FIX5/6/7/11/12 merge around 14:50 and the final SHA must wait for them. |
| ~14:16 | Load killed before it finished; `load-build` never ran. The partial `stage` state was moved aside, not deleted, as `~/state/stage.aborted-fa6f4c8-221612` and `~/state/cognee/{system,data,cache,logs}/stage.aborted-fa6f4c8-221612`. The URL serves `fa6f4c8` on `MARKET_RUN=rehearsal` (never loaded) until the final SHA. |
| 14:28 | AGYBLD named the final frozen green SHA `4fb0139` (Trail #19). `NO_START=1` deploy: 39 files, deps unchanged, MiniLM warm in 0.3 s. `stage` was confirmed empty before `init`. |
| 14:29 | `check-config` OK, with all booleans true and no values printed. `init` gave `stage` initialized (broker/mint/pine). |
| 14:29-14:30 | The single live `load` took 38 s, exit 0 (`status loaded`, offers `c1ce90bf…`, rules `9714f544…`, verified evidence edges). `load-build` took 21 s: `caption_build_v1` `53a6a2e7…`, checkpoint `01M9XPYBVCY5ZFYDPGT8AR18EP`. |
| 14:30:35 | `restart`: public `/health` returned `app=caption-market`, `run=stage`, `buyer_pid 5502`. |
| 14:30-14:32 | Public-URL verifier: every step PASS (table below). |

### P8 final results (public URL, release `4fb0139`, `MARKET_RUN=stage`, now the corrected rehearsal store)

Verifier: `python3 -I deploy/luxor_verify_app.py <url> ...`, run locally against the public preview URL;
every step passed.

| Check | Result |
|---|---|
| Anonymous access | `/health` 200 `app=caption-market`; `GET /` 401 with a Basic challenge; `POST /api/buy` 401 |
| HTTPS page | Authenticated `GET /` 200 in 104-139 ms, title "Caption Desk", CSP present, `style.css` and `app.js` 200 |
| Purchase before the correction | `POST /api/buy` hired **Mint**, 200 in 14.4 s (first, cold recall). Badges `hop1_group=X25519MLKEM768`, `hop2_group=X25519MLKEM768`, `group_source=handshake_probe`. |
| Producer correction | `POST /api/feedback {"mode":"speakers","cap":5}` returned 200 in 8.5 s (live F1 write) |
| Purchase after the correction | Hired **Pine**, 200 in 0.9 s, both hops X25519MLKEM768 |
| Restart buyer (button API) | Buyer PID **5502 -> 5834**; the fresh recall picks Pine; the next purchase hired **Pine** in 1.0 s |
| Real full-server restart | The supervisor process group was killed and respawned: server PID **5495 -> 6052**, buyer 6059. No `load` was run. `/health` was OK within seconds and the page loads. The purchase hired **Pine** (14.6 s, cold), so memory survived. |
| Cut Cognee | `cognee-access {connected:false}` returned 200, then the purchase returned **HTTP 503 `memory_disconnected`** in 111 ms (fails closed, no order) |
| Restore Cognee | `cognee-access {connected:true}` returned 200; the purchase hired **Pine** in 1.0 s |
| Ask about our build | `POST /api/build-answer` returned 200 in 2.9 s with `checkpoint_id=01M9XPYBVCY5ZFYDPGT8AR18EP` |
| No orphaned processes (FIX7) | After the restart, every app process is in the supervisor's single process group 6042: serve, three peers, buyer-worker and multiprocessing helpers |
| SCA gate (Python 3.13, sandbox) | `uv pip freeze` of the app venv gave 170 packages. `pip-audit 2.10.1 -r frozen --no-deps --disable-pip` with the documented 4 `--ignore-vuln` returned "No known vulnerabilities found, 4 ignored", exit 0. The control run without the flags finds only `orjson 3.13.0` PYSEC-2026-4403/4404/4405/4406. `uv pip check`: all compatible. |
| dlt JSON backend (Linux) | The app memory path imports `dlt.common.json._orjson` 0 times and `_simplejson` once |
| Footprint | Disk 4.4 of 9.8 GB used; Cognee `stage` 9.7 MB; models 88 MB. Credits $99.66 left, $0 paid, $0.33 spent. |

**TLS leaf rotation (FIX5).** TLS leaves live 48 h. `serve` refuses to start, with `tls_leaf_expired`, once
any leaf has less than 1 h left. The `stage` leaves were issued at 14:29 PST and expire around 14:29 PST on
Dec 17, after the sandbox's 24 h timeout. If they ever need rotating:
`deploy/luxor_deploy.sh stop && deploy/luxor_deploy.sh run python -m market init --rotate-tls && deploy/luxor_deploy.sh restart`.

**Leftovers, kept on purpose and safe to delete after the demo:**
- `~/state/*/stage.aborted-fa6f4c8-221612`, the load aborted on hold
- the `stage` run (corrected at P8), the `demo` run (corrected in the live demo), the `demo2` run (no contract
  memory) and the `rehearsal` run (never loaded)
- `~/.deploy/auditvenv`, the SCA tooling, kept out of the app venv

### App compatibility with the supervisor env (checked against `market/memory.py` and `market/web.py`)

- `resolve_run_paths` appends `MARKET_RUN` once to our roots. With `MARKET_RUN=stage`, Cognee lands in
  `~/state/cognee/{system,data,cache,logs}/stage` and the run dir is `~/state/stage`. All of it is persistent.
- `configure_cognee_env` replaces our `COGNEE_ENV_FILE` with its own empty 0600 per-run file. It sets
  `DLT_USE_JSON=simplejson` itself (Trail #12).
- The env guard rejects `DB_*`, `VECTOR_DB_*`, `GRAPH_DATABASE_*`, `LLM_ENDPOINT`, `SSLKEYLOGFILE` and
  similar keys. The supervisor exports none of them.
- The POST origin check accepts `MARKET_ORIGIN`/`PUBLIC_ORIGIN`. The supervisor sets both to the preview URL.

### Rehearsal on `cc12135` (14:07-14:12 PST, `MARKET_RUN=rehearsal`, no `load`, so no Anthropic calls)

| Check | Result |
|---|---|
| First `deploy` with `START_CMD` | The supervisor restart-looped with `not_initialized`, so `NO_START` was added |
| `check-config` | `status ok`, `llm_provider anthropic`, `llm_model anthropic/claude-opus-5-5`, `has_llm_api_key true` |
| `init` | `{"roles": ["broker","mint","pine"], "status": "initialized"}` |
| `restart` | Public `/health` returned `app=caption-market`, `run=rehearsal`, `buyer_pid 4011`, `memory_connected true` within 4 s |
| `anon` | `/health` 200, anonymous `GET /` 401 with a Basic challenge, anonymous `POST /api/buy` 401 |
| `page` | Authenticated `GET /` 200 in 130 ms with title and CSP; `/static/style.css` and `/static/app.js` 200 |
| TLS stack | uv Python 3.13.14 links OpenSSL 3.5.7. Its default TLS 1.3 groups include X25519MLKEM768, but Python 3.13 cannot set groups explicitly. The negotiated group shows on the order badge. |

## Persistence of Cognee data and the model cache (memory demo)

All runtime data lives in one folder, `/home/tenki/state`, which is outside the release directories:

```
~/state/cognee/system     SYSTEM_ROOT_DIRECTORY (relational DB, graph, vectors)
~/state/cognee/data       DATA_ROOT_DIRECTORY (ingested raw data)
~/state/cognee/logs       COGNEE_LOGS_DIR
~/state/models/fastembed  FASTEMBED_CACHE_PATH (Cognee's FastembedEmbeddingEngine uses it first)
~/state/models/huggingface HF_HOME
~/state/<app files>       APP_STATE_DIR for the app (e.g. per-MARKET_RUN roots)
```

`~/.deploy` is mode 700, `app.env` 600, and everything the helper creates is owner-only (umask 077).

The probe `deploy/cognee_persistence_check.py write|read` uses `cognee.add` and `list_datasets` and needs
no LLM key. Results:

| Event | Cognee data | Model cache | Evidence |
|---|---|---|---|
| New process (CLI then server, or a server restart) | kept | kept | probe wrote with pid 2440, then read with pids 2530, 2880 and 3031 |
| App restart (`restart`, supervisor respawn) | kept | kept | probe read after restart; rewarm took 0.1 s with no download |
| Redeploy (new release swapped in, deps reinstalled) | kept | kept | probe read with pid 2683 after a redeploy |
| `rollback` | kept | kept | probe read with pid 3031 after a rollback |
| Sandbox pause/resume, or the 24h timeout (which pauses) | kept (disk) | kept (disk) | Tested live at the 2026-12-16 timeout: the resume at 18:25 PST was a cold boot. Every run's Cognee store and the model cache were intact (`run-state demo4` unchanged; 12/12 checks after `restart`), but **no process survived**, so the app needs `restart`. The docs' "memory" claim did not hold. |
| `luxor sandbox snapshot create` then restore | disk kept; `/tmp` cleared | kept, because it is not in `/tmp` | per docs, not tested |
| `down --yes` (terminate) | **lost** | lost | unless `VOLUME_ID` was mounted at `~/state` at create time |

Optional hardening against termination costs storage credits ($0.20/GiB/month), so it has not been done.
To set it up:

1. Run `luxor sandbox volume create --name a2a-pqc-state --size 2GiB`.
2. Recreate the sandbox with `VOLUME_ID=<id> deploy/luxor_deploy.sh`, so the volume is mounted at
   `~/state`.

A volume cannot be added to `~/state` of the running sandbox without hiding the current data.

## Limits

- Billing rule: free or event credits only. Never top up, upgrade, buy, or add a payment method; adding
  one turns on a $20 auto-reload. If `billing balance` drops near $5, or any command asks to purchase,
  stop and tell the coordinator.
- The sandbox costs about $0.17/hour at list price, so roughly $1.50 through the demo. Disk above 5 GiB
  costs a negligible amount.
- Lifetime: 24h from 12:30 PST. Commands do not extend it. The CLI has no `extend` command; it would
  need the API.
- A new sandbox gets a new preview URL. Terminating a sandbox deletes its preview URLs. Reserved slugs
  are only on Growth or higher plans.
- `luxor sandbox exec` holds the call open until both streams close. The scripts detach the supervisor
  with `setsid` and redirect all of its I/O.
- `luxor sandbox write` paths are rooted at `/home/tenki`. The release goes up as base64; the 12-file
  release is a few hundred KB.

## Teardown (after the demo, coordinator's call)

```bash
deploy/luxor_deploy.sh status                       # record the final release SHA first
luxor sandbox cost a2a-pqc                          # spend so far (list price before credits)
deploy/luxor_deploy.sh down --yes                   # terminate: deletes disk, ~/state and preview URL
luxor sandbox list; luxor sandbox volume list; luxor sandbox preview-url list   # confirm nothing remains
```

Nothing else bills. No volumes, snapshots or extra preview URLs were created.
