# Audit pass 3: Cognee memory, runtime and the load-bearing test (claude)

- Scope: Cognee version and Python fit, API used at runtime, storage across restarts, isolation, MCP, ontology,
  latency/cost, and the memory design that makes Cognee load-bearing for the marketplace.
- Repo/worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC`, branch `A2A_PQC`, base `7fb75b8`.
- Timestamp: 2026-12-15 11:58 PST.
- Evidence: own installs in scratch venvs (commands in §9) + research report
  (scratchpad `cognee_facts.md`, citing PyPI JSON, `topoteretes/cognee` main @ `7b4d034`, docs.cognee.ai).
- Not verified: a live `remember`/`recall` (no provider key on this machine; paid call needs the user's go),
  `cognee-cli -ui` on 3.14, cognee-mcp on 3.13.

## 1. Observed facts
| Id | Fact | Evidence |
|---|---|---|
| M-F1 | `cognee` 1.6.13 installs on Homebrew Python 3.14.3 in ~65 s wall and imports in **8.46 s** | scratch `venv314`, `cognee_install_314.log` (`exit=0`), import timer |
| M-F2 | Python 3.15 is unsupported: `pip install cognee` -> "No matching distribution found"; `requires_python >=3.10,<3.15` | `cognee_install_315.log` (`exit=1`); PyPI JSON per report |
| M-F3 | API present: `remember, recall, improve, forget, add, cognify, search, config, prune, SearchType` | `hasattr` probe |
| M-F4 | `remember(data, dataset_name='main_dataset', *, session_id=None, self_improvement=True, run_in_background=False, dry_run=False, ...)` | `inspect.signature` |
| M-F5 | `recall(query_text, query_type=None, *, datasets=None, dataset_ids=None, top_k=15, only_context=False, session_id=None, include_references=False, response_model=None, user=None, feedback_influence=0.0, ...)` returns a list of entries tagged by `source` (graph entries carry `text`, `dataset_name`, `score`, ...) | `inspect.signature`; report §2 |
| M-F6 | `improve(dataset='main_dataset', *, session_ids=None, ...)`; `forget(*, dataset=None, everything=False, ...)` | `inspect.signature` |
| M-F7 | Default storage is **inside site-packages** (`.../site-packages/cognee/.cognee_system/databases`): deleting the venv deletes memory. Override with `SYSTEM_ROOT_DIRECTORY` / `DATA_ROOT_DIRECTORY` or `cognee.config.system_root_directory()` / `data_root_directory()` | import log line "Database storage: ..."; report §3 |
| M-F8 | All default stores are files (SQLite, LanceDB, Ladybug graph); no server | report §3 |
| M-F9 | Default auth posture: "authentication=required, multi_tenant=enabled"; access control on by default; users via `cognee.modules.users.methods.create_user`; `user=` on `remember`/`recall`; sharing via `authorized_give_permission_on_datasets` | import log line; report §5 |
| M-F10 | `cognee` pins `cryptography<51,>=43.0.0`; ML-KEM/ML-DSA verified on the resolved 50.0.2 | METADATA line 26; pass 2 |
| M-F11 | `cognee-mcp` 0.5.13 needs Python 3.10–3.13 (spacy has no cp314 wheel); Homebrew has `python@3.13`; runs via `uv`/source, transports stdio/sse/http | report §7 |
| M-F12 | Ontology: global env `ONTOLOGY_FILE_PATH` (+ `ONTOLOGY_RESOLVER=rdflib`); per-call only on `cognify`, not on `remember` | report §6 |
| M-F13 | LLM: one `LLM_API_KEY` (OpenAI) also serves embeddings; Anthropic needs separate embedding config (preflight refuses to reuse the key); local `fastembed` embeddings available | report §4 |
| M-F14 | Recall with `query_type=CHUNKS`/`only_context=True` makes no LLM call; default routing ends in HYBRID_COMPLETION (one LLM call, ~1.1–1.9K context tokens); `search()` has no timeout (issue #5778) | report §8–9 |

## 2. Consequences for the build
- **Runtime Python = 3.14** (proposal). 3.15 is out (M-F2). Layer 1 hybrid PQ TLS still holds on 3.14 (pass 2 F1),
  proven with the `openssl s_client` probe rather than `SSLSocket.group()`.
- **Persistence:** set both root directories to absolute paths under `<repo>/state/cognee/` before the first Cognee
  call; gitignore `state/`. Without this, M3 "memory across a fresh start" still works within one venv, but a fresh
  venv or clone silently loses memory (M-F7).
- **Cold start:** 8.5 s import per process. The buyer's fresh-start demo pays it once; a long-lived buyer REPL pays it
  once per session. Never import Cognee in the broker or sellers (they do not need memory).
- **Cognee MCP (bonus)** needs a second interpreter (3.13) and would share the same file stores from two processes
  (Ladybug/LanceDB file locking not verified). Stretch only.
- **Recall must be bounded:** wrap calls in `asyncio.wait_for` (M-F14: no timeout).

## 3. Memory design that makes Cognee load-bearing (proposal)
The marketplace's catalogue **is** the memory. The broker's registry answers only exact-id lookups (card +
endpoint for verification and routing); it has **no list or search endpoint**. Discovery, ranking and avoidance all
come from `recall`.

| Dataset | Source (sample data) | Writer | Reader |
|---|---|---|---|
| `market_listings` | `data/market_listings.md`: 3 seller agents (id, skills, price, SLA claim, supports `urn:a2apqc:e2e:v1` or not) | registrar (load command) | every buyer |
| `incident_log` | `data/incident_note.md`: past incident (e.g. a seller leaked a clause into plaintext logs / failed E2E) | registrar (load) | every buyer |
| `deals_<tenant>` | outcomes written at runtime: seller id, task kind, rating 1–5, the user's comment | buyer of that tenant | that tenant's buyer only |
| `build_decisions` (stretch bonus) | `data/checkpoint_<id>.md`: `entire checkpoint explain` excerpt, ID on line 1 | registrar (load) | buyer `why` command |

M1 (two sources) is met by `market_listings` + `incident_log`; runtime outcomes are a third, generated source.

Hiring decision (one recall per task):
`recall("Which seller agent should handle: <task>? Prefer agents supporting urn:a2apqc:e2e:v1; avoid agents with
incidents or poor ratings. Reply with the agent id and the reason.", datasets=[market_listings, incident_log,
deals_<tenant>], response_model=HireChoice, include_references=True)` -> `HireChoice{agent_id, reason}`. The chosen id
must exist in the broker registry (exact match), else the buyer refuses: recall proposes, cryptography and the
registry decide. If `response_model` misbehaves on the chosen model, fallback is `only_context=True` + a tiny parser
over the returned listing text (still recall-driven).

Learning loop: after the result, the user rates (`--rate 1..5 --comment`); the buyer `remember`s an outcome sentence
into `deals_<tenant>` and calls `improve(dataset=deals_<tenant>)` (bonus "memory that learns"). Fresh start: the same
request now recalls the bad rating and hires a different seller (M3).

## 4. Performance and latency (this pass)
| Path | Naive baseline | Chosen | Bound |
|---|---|---|---|
| hire decision | new process per request (8.5 s import) + one completion per candidate (3 × ~1–2 s) ≈ 12–15 s | one recall with structured output ≈ 1–2 s warm; `only_context` ≈ tens of ms (no LLM) | LLM/embedding provider round trips |
| load sources | `remember` per file with `self_improvement=True` | `remember` per file, `self_improvement=False` at load; `improve` only after ratings | provider tokens (~8–10× text tokens) |
| outcome write | `remember` blocking the reply | `remember` after the result is shown | provider |
Expected factor on the warm hire path ≈ 10× (bounded by one LLM call), up to ~100× with `only_context`; measured by a
`perf_counter` timer printed per hire. 100x end-to-end is not reachable while one LLM call is in the path; the plan
says so.

## 5. Implicit invariants (memory)
| Id | Invariant | Status | Kept by |
|---|---|---|---|
| MI1 | Memory survives restart and re-venv | **Refuted by default** (M-F7: site-packages store); proven once roots are set to `state/cognee/` | live test: load, new process, recall finds a sample-only token |
| MI2 | Tenant A's deals never reach tenant B's recall | Proven by argument only if every recall passes an explicit `datasets=[...]` built from the caller's tenant (single call site). Counterexample without it: `recall(q)` with no datasets searches every dataset the user owns — and with one default user, that is all tenants' datasets | unit test on the single `recall` call site (fake memory asserts the dataset list); P-stretch: per-tenant Cognee users (M-F9) for enforcement by the store |
| MI3 | Cognee is load-bearing (M5) | Proven by construction: no list/search endpoint on the broker, no vendor table in code; the only source of candidate ids is recall | test: with a memory fake returning nothing, `buy` refuses with "no candidate"; grep test: no seller ids hard-coded outside `data/` and tests |
| MI4 | No secrets or key material in memory | Proven by construction: only outcome sentences and sample files are remembered | test: memory fake records calls; assert no `-----BEGIN`, no base64 key fields |
| MI5 | Recall output never selects keys or endpoints | Proven by construction: ids only, looked up by exact match | test: recall returns an unknown id -> refused |
| MI6 | A recall cannot hang the buyer | Refuted upstream (#5778, no timeout) -> wrap in `asyncio.wait_for(…, 30)` | test with a fake that sleeps |

## 6. First/second-degree consequences
- First: `memory.py` adapter, sample data files, `.env` with the provider key (user), `state/` gitignore.
- Second: paid provider calls on load, hire and rating (each needs the user's key, cost is small but real);
  sample text leaves the machine to the provider (sample data only, per the problem statement); the 8.5 s import
  shapes the demo script (start the buyer before the judges watch, or accept the pause); Cognee's own SQLite/LanceDB
  files under `state/` must never be committed (they hold the graph).

## 7. Open decisions (user)
- U1 LLM provider/key: proposal OpenAI (`LLM_API_KEY`, `LLM_MODEL=openai/gpt-4o-mini`) for both LLM and embeddings.
  Alternative: Anthropic LLM + local fastembed embeddings (more config, first-run model download).
- U2 Bonus scope: MCP (needs python@3.13), ontology file, per-tenant Cognee users.

## 8. Recommended tests
Fake-memory unit tests for the buyer flow (MI2–MI6); one live test (`-m live`, skipped without `LLM_API_KEY`) that runs
load -> new process -> recall and asserts a sample-only token.

## 9. Commands run
`python3.14 -m venv venv314 && pip install cognee` (OK, 1.6.13, ~65 s); import + `inspect.signature` probes (OK);
`python3.15 -m venv venv315 && pip install cognee` (failed: no matching distribution, expected per requires_python);
cryptography 50.0.2 ML-KEM/ML-DSA round-trip (OK). All in the scratchpad, nothing installed in the repo.
