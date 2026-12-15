# Second audit of v1 (claude)

- Plan audited: `plans/claude/a2a_pqc_marketplace_20261215_114359_v1.md`.
- Repo/worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC`, branch `A2A_PQC` (HEAD `c774b8c` + other planners'
  commits in their own folders), base `7fb75b8`. Timestamp 2026-12-15 11:47 PST.
- Method: re-ran the riskiest v1 claims on the real runtime (Homebrew Python 3.14.3, scratch venv with cognee 1.6.13,
  cryptography 50.0.2, trustme, uvicorn 0.57.0, httpx 0.29.0), re-checked the problem statement and Entire state, and
  challenged boundaries between passes (memory ↔ buyer ↔ broker; Entire ↔ submission). Greenfield: "source" means
  the installed libraries and this machine.
- Source changes since the passes: none in this repo outside `plans/` (other planners only add files in their folders).

## Findings
| # | Finding | Evidence | Impact | Disposition |
|---|---|---|---|---|
| SA1 | **Port 8443 is already taken** on this machine by an unrelated long-running process (Python 3.15 `-m remotetv`, up 9 days). v1 hard-codes 8443–8446. | `lsof -iTCP:8443-8446 -sTCP:LISTEN` → PID 82274 on `*:8443`; `ps -p 82274` | `serve` fails at demo time | **Corrected in v2**: base port from `A2APQC_PORT_BASE` (default **9443**; 9443–9446 verified free); `serve` fails fast naming the busy port; tests use ephemeral ports |
| SA2 | Cognee storage roots: setting env **before import** is proven; v1's post-import `cognee.config.*` call is unverified (the storage path is resolved and logged at import time) | `SYSTEM_ROOT_DIRECTORY=… DATA_ROOT_DIRECTORY=… python -c "import cognee"` → log "Database storage: …/sa/state/cognee/system/databases"; `get_base_config()` returns both overrides | MI1 could silently fail | **Corrected**: `memory.py` sets both env vars (absolute, `state/cognee/{system,data}`) and loads `ROOT/.env` with `python-dotenv` **before** `import cognee` |
| SA3 | Recall before any `load` raises `CogneeValidationError` (`RecallPreconditionError`, 422: "no database/default user found") | scratch run on an empty root | `ask`/`buy` crash on a fresh clone | **Corrected**: catch it in `memory.ask/choose_seller`, print "memory is empty: run `python -m a2apqc load`", exit 2; unit test with a fake raising it. Behaviour of an unknown dataset name on a non-empty store is **unverified** (needs a key): keep seeding `deals_<tenant>` at `load`, and P0 checks it live |
| SA4 | Multi-server TLS in one process works, and the **uvicorn server on 3.14 negotiates X25519MLKEM768**. Keep-alive request 0.52 ms vs new connection 1.36 ms on localhost | scratch `sa/multi_tls.py`: two `uvicorn.Server`s via `asyncio.create_task`, `httpx.AsyncClient(verify=ctx)`, `openssl s_client` → `Negotiated TLS1.3 group: X25519MLKEM768`, `Verify return code: 0 (ok)` | confirms AC4 design; corrects v1 §12 relay factor | **Corrected** §12: relay factor measured 2.6× per hop (not "large"); keep-alive kept |
| SA5 | `trustme` API verified: `CA().issue_cert("localhost","127.0.0.1")`, `private_key_and_cert_chain_pem.write_to_path`, `ca.cert_pem.write_to_path`; uvicorn accepts the combined PEM via `ssl_certfile` alone | same scratch run | v1 had separate cert/key files (more code) | **Corrected**: one `state/tls/server.pem` + `ca.pem`. Kept `trustme` despite being a testing library (pure Python, ~0 code); README says "demo CA" |
| SA6 | **Demo determinism gap**: v1 refuses and stops if recall names `cheapbot` (no E2E) or an unknown id; a live LLM can do that, breaking AC7 on stage | v1 §7 buyer steps 2–3 | demo risk (25% technical execution, 10% demo) | **Corrected**: at most 2 recalls; on refusal, record the refusal as an outcome in `deals_<tenant>` ("refused cheapbot: card lacks urn:a2apqc:e2e:v1") and re-ask with "exclude <id>: <reason>". The guard stays deterministic; memory learns from it |
| SA7 | Track 3 claim is thin in v1's core: only the registrar writes and one buyer reads/writes; the second tenant was stretch. Track 3 asks for "One Cognee graph several agents read and write, with isolation per user or tenant" | problem statement, Track 3 row; v1 §18 S2 | weaker judging on Cognee depth (25%) | **Corrected**: two buyer tenants (`acme`, `globex`) in core (≈ 0 extra code: the tenant parameter exists; `load` seeds both ledgers); demo shows `globex` does **not** see `acme`'s private rating while both see shared listings and incidents. Per-user Cognee ACLs stay stretch |
| SA8 | `memory.py` was excluded from the 85% gate as "indirect"; it is the load-bearing module and the MI2 call site | v1 §16 | the most important invariant tested only through a fake | **Corrected**: unit tests monkeypatch `cognee.remember/recall/improve` and assert arguments (dataset lists per tenant, `self_improvement=False` at load, timeout wrapper, outcome text has no key material); `memory.py` joins the gate. `cli.py` stays indirect (demo + live test) |
| SA9 | Broker and sellers must never import Cognee (8.5 s import, M-F1; and memory must stay buyer-side) — v1 states it but nothing keeps it | v1 §4 | slow `serve`, accidental coupling | **Corrected**: test `import a2apqc.broker, a2apqc.seller` then `assert "cognee" not in sys.modules` (subprocess) |
| SA10 | **S1 downgraded**: Entire redacts transcripts automatically. `entire checkpoint explain 01M9XKH5H5YY585Y41Q11Z83ZR` header: "redacted 41 replacements in this session so far · matches: entropy 41, betterleaks 6, credential_value 4"; `--full` on `01M9XKAG1DSC53KBH84QDD05P7` and `01M9XKH5H5YY585Y41Q11Z83ZR` contains 0 occurrences of the Orca token variable names | commands in §Commands | pre-push risk smaller | **Kept as a user step**: review `--full` of outgoing checkpoints before the push (U2); note that checkpoints also show the git author name and email |
| SA11 | The decision checkpoint can be named now: `01M9XKH5H5YY585Y41Q11Z83ZR` (commit `9ed4f3e`, "audit pass 2: two encryption layers, measured"). Its explain view shows the files and the transcript; its Intent line is a background-task notice and the AI summary is "Not generated yet" (`--generate` would create one) | `entire checkpoint explain` output | demo story (Entire 15%) | **Corrected**: v2 names it as the primary candidate with the tried / learned / changed text; the implementer may add a build-time decision checkpoint; `--generate` is the user's choice (it runs Entire's summariser) |
| SA12 | `supportedInterfaces[]` item field names (`url`, `protocolBinding`, `protocolVersion`) were not verified by the research | research report §1 lists only the card's required top-level fields | wire-compatibility claim could be wrong | **Corrected**: P2 checks the AgentInterface definition on the spec page and records it in the phase report; README claims compatibility only for verified fields |
| SA13 | Phase ordering vs the key (U1): v1 lists U1 as P0's prerequisite, which would idle the implementer if the key is late | v1 §18 | lost minutes | **Corrected**: P1 and P2 need no key; if `.env` is missing at P0, do P0's offline part (venv, data, CLI), then P1, P2, and run the live P0 check as soon as the key lands |
| SA14 | `improve` latency is unknown; `run_in_background=True` would be lost when the CLI process exits | `improve` signature (pass 3 M-F6); process model | slow rating step or silent loss | **Corrected**: call `improve` blocking, after the result is printed, with a timer and a 60 s `wait_for`; on timeout print a warning (the outcome is already remembered) |
| SA15 | Submission checklist must include "Checkpoint highlight: the ID" and every project-summary field (problem, track, data sources and Cognee datasets, runtime memory use, Entire use, bonus criteria) | problem statement "What to submit" | missing field at 16:30 | **Corrected**: v2 P4 README section mirrors those fields one-to-one |
| SA16 | Close-out on an Entire-only repo: merging into `main` means a fast-forward in the main checkout; pushing is a public action | `git worktree list`; skill close-out | ambiguity at the end | **Corrected**: on greens, `git -C /Users/pmendez_hrmxgo/orca/projects/A2A_PQC merge --ff-only A2A_PQC`; push to the Entire remote only on the user's go after SA10 review |

## Areas examined with no findings
- Envelope construction and invariants C1–C3, C7 (pass 2): no change; ML-KEM/ML-DSA re-verified on cryptography 50.0.2.
- Dependency set and Python 3.14 choice (cognee `<3.15`; cryptography `<51` pin compatible).
- The five Mandatory Requirements mapping (pass 1 §2) and the load-bearing design (no list endpoint; MI3).
- Rejected designs (a2a-sdk, MLS, JWE/HPKE, liboqs/pqcrypto/kyber-py, Docker MCP, web UI): still rejected.
- Mixed-version behaviour: single version; the envelope `v` constant refuses anything else.

## Decision questions for the user (unchanged from v1, none blocks writing v2)
U1 provider key · U2 Entire repo/remote/push · U3 Track 3 · U4 stretch order/Snyk · U5 decision checkpoint (now with a
named candidate).

## Commands run (all OK unless noted)
- `pip install trustme` into scratch `venv314`; `python -I sa/multi_tls.py` (two TLS uvicorn servers, httpx timings,
  `openssl s_client` group probe).
- `lsof -nP -iTCP:8443-8446 -sTCP:LISTEN` (8443 busy), `ps -p 82274 -o etime=,command=`,
  `lsof -nP -iTCP:9443-9446 -sTCP:LISTEN` (free).
- `SYSTEM_ROOT_DIRECTORY=… DATA_ROOT_DIRECTORY=… python -I -` import + `get_base_config()` + `recall` on an empty
  store (raised `CogneeValidationError`, expected).
- `entire checkpoint list`; `entire checkpoint explain <id>` and `--full | grep -c` for the two checkpoints above
  (counts only, no values printed).
