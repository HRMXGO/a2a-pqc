# Consolidated second audit · caption marketplace v1

**2026-12-15 11:44:24 PST -0800 · A2A_PQC · Codex · planning only**

Lane `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC` on `A2A_PQC`

Lane base `0831f3287e403e3a15baa3a5ea87c6789cbbf375` (main) · audit baseline `7fb75b8a694c4dee3a28c30ca0e7e845308e7805` · HEAD at writing `7ab34c44f079ec099425b7f2267d9090f02c918c`.

**One review of [v1](a2a_market_20261215_114241_v1.md)**, commit `c910fa9`. No other review cycle. Compared [intake](a2a_market_handoff_20261215_114122.md), [qualification](a2a_market_qualification_audit_20261215_113734.md), [product](a2a_market_product_audit_20261215_113912.md), [memory](a2a_market_memory_audit_20261215_114016.md) and [security](a2a_market_security_audit_20261215_114107.md) with the source and the original statement. Scope spans ingestion through the delivered file and the handoff to judges. All corrections are planning proposals.

## Source reconciliation

`git worktree list`, `git remote`, `git ls-files -- . ':!plans'`, scoped status and `git diff --exit-code <ref> -- . ':!plans'` plus separate brief diffs passed for `7fb75b8`, `859c8d9`, `eaefebc`, `921a3e5`, `9ed4f3e`, `754ae1c`, `3810b93` and `c910fa9`. HEAD advanced in the shared lane. No application, build, migration, test, CLI, manifest, deployment or brief changes since the passes. No new callers. Reread `plans/BRIEF.md:3–37`, `.gitignore:1–4`, `.entire/.gitignore:1–5`, `.entire/settings.json:1–8` and hook invocations in `.agents/hooks.json:6–29`, `.codex/hooks.json:9–81` and `.claude/settings.json:9–125`. Numbered lines below refer to v1 or explicitly named sources.

`orca agent read 83007767-1314-496d-a182-1dc8a8c2b117 --limit 100 --json` reconfirmed first-user lines 28–44, 168–189 and 280–292. `entire status --json` confirms three configured agents, git-refs and automatic push. Executable Git hooks include post-commit and pre-push. `entire checkpoint explain --commit c910fa9 --json` ties `01M9XKN0ZFXV2CD0DVXG47X0ZH` to this Codex session and v1. No remote. Neither this nor the listed hooks establish history-wide recording or a public read. Git whitespace checks passed on current Codex artifacts.

## F1 · Publication and chronology

**Evidence.** V1 lines 24–27, 79, 84 and 97, Statement 33, 171–189, 285–291, `plans/BRIEF.md:22`. V1 leaves review largely to the last 15 minutes. Entire 0.14.1 local help for `repo create` specifies authenticated public reads, `repo remote add` identifies `et/<project>/<repo>`, and `checkpoint list --outgoing` is queue-wide. A shared stage already caused cross-attribution ([security audit](a2a_market_security_audit_20261215_114107.md), line 27). A public GitHub mirror remains explicitly required by the event.

**Impact and disposition.** Publication may accidentally expose earlier sessions or fail eligibility. Start waiver, kickoff, remote and judge-read checks immediately, track separately from demo readiness and repeat per commit. Require explicit upload authorization, review outside captured prompts of the entire outgoing set, and independent verification of both SHA and checkpoint. Keep no-GitHub and the open external dependency. No local fix can prove a missing historical prerequisite.

## F2 · Evidence shape and readiness

**Evidence.** V1 lines 51–52, [memory audit](a2a_market_memory_audit_20261215_114016.md) lines 17–31. Rechecked the SHA-verified [Cognee wheel](https://pypi.org/project/cognee/1.6.13/#files) under `cognee/`. `api/v1/recall/recall.py:1032–1049` bypasses the warm-up guard for context-only requests. `modules/graph/utils/resolve_edges_to_text.py:38–61,87–91` renders entity descriptions as well as original text. `modules/search/methods/get_retriever_output.py:71–76,120–158` returns dataset identity and optionally refs, `modules/recall/methods/normalize_search_payload.py:129–158` renders an entire prompt. `modules/retrieval/utils/evidence.py:110–182` identifies retrieved edges, not a guarantee that each proves an assertion.

**Counterexamples.** Rejecting every unexpected node rejects normal entity descriptions. Checking just a graph tag and any edge admits a top-k result with the correction missing. Converting omitted metadata into a guessed source misattributes evidence.

**Disposition.** Commit to one strict graph rendering contract after a minute-45 probe. Gate by type, UUID, fresh typed graph edge, exact normalized source bodies and full expected digest set. Ignore ordinary non-record nodes, block ambiguous record candidates, and display edge and validated source facts separately. Verify shape, missing markers, duplicate and warm-up cases, plus fresh store removal. No adaptive downgrade. Require readback of the third record before enabling feedback.

## F3 · State, changed action and retries

**Evidence.** V1 lines 47–52, 80–82 and 93. Feedback in minute 75 changes the same active graph needed later for the before-case. A reused corrected graph cannot demonstrate a first cheap purchase. The sole correction also lets a broken selector infer the answer from journal length. A crash after a write can leave the store ahead of metadata. V1 lacks a lock scope and repeatable multi-run recipe precise enough for this exercise.

**Disposition.** Use isolated named run roots, a single stable nonblocking lock per root and atomic pending → verified ready transitions. Use UUID-directed appends after the first write. Allow a tighter cap on the correction for a same-count counterexample that must refuse. Only the recalled record supplies the effective budget. Preserve prior approvals and files on failure, quarantine pending writes and reapply confirmed feedback explicitly. Separate rehearsal, stage and destructive test inputs. Give exact commands, results and failure codes. No mutation of the operator's live graph for negative tests.

## F4 · Provider and host preparation

**Evidence.** V1 lines 73–75, Python and SSL probes pass as in the memory audit. `shared/env_file.py:76–84,99–123` requires an explicit file to exist and loads it with overwrite. `.gitignore:1–4` does not protect new state, and also ignores `.env.example`. A local branch without an env file can fail at import, while a stray key can turn local into hosted processing.

**Disposition.** Pick exactly one mode before setup, isolate SDK env, require an empty explicit file for local, restrict hosted keys, decline unapproved inherited credentials, prevent root/telemetry overrides, exclude all state first and verify. Name the venv entry point, dependency pins, warmup deadline, test provider and recovery. Do not assume a successful install or a paid account. Separate SDK network activity from the no-seller-on-refusal guarantee.

## F5 · Wire and output boundaries

**Evidence.** V1 lines 48–49 and 56–69 do not specify a bootstrap framing, sample cues, price-authority split or publication race. Two simultaneous connections can enter an async accept callback before it closes. Truncated length reads can pass incomplete data. A receipt with the right ID but substituted cue text is still wrong. A voice annotation can be invisible to viewers. [WebVTT cue text](https://www.w3.org/TR/webvtt1/#webvtt-cue-text) permits visible text. [Python SSL](https://docs.python.org/3.14/library/ssl.html) requires proper SAN and chain validation. [Box](https://pynacl.readthedocs.io/en/latest/public/) authenticates messages but will decrypt a valid repeat.

**Disposition.** Specify a single blocking accept, one ordered public bootstrap with deadlines, owned certificate cleanup, 4-byte exact reads with lower/upper bounds, distinct directions, strict order echoes, a seller rate card independent of the buyer and visible text labels. Publish by unique no-clobber commit point. One purchase attempt has at most one effect. Timeouts stop and reap the child. Keep TLS and Box without a PQC claim.

## F6 · Verification, time and scope

**Evidence.** V1 lines 77–93. [pytest-cov 7](https://pytest-cov.readthedocs.io/en/latest/subprocess-support.html) no longer automatically measures child interpreters. An [aggregate coverage threshold](https://coverage.readthedocs.io/en/latest/config.html#report-fail-under) can mask a poor module. V1's unqualified full suite can accidentally include a hosted restart twice. A fixed two-minute demo and 20 timed exchanges lack a cold-start fallback. The roadmap budgets no explicit slip allowance.

**Disposition.** Keep direct in-process tests of economic, SDK, wire and entry-point code. Separate opt-in real subprocess proof from default offline runs. Measure per-file statement coverage with raw counts, report omissions and timings, set phase prerequisites and a protected reserve. Repeatable local-only timing and a capped live benchmark preserve the 100× objective without fabricated gains. Start delivery checks earlier. Define the last safe scope cut and which bonus is expendable.

## Areas retained

The track rationale, weights, one-owner boundary, two distinct synthetic sources, absence of customers or legacy migrations, fresh-process test, fail-closed seller selection, isolation from GitHub, two real encryption layers, and no deployment remain appropriate. Finite offer-set proof (v1 line 66) still holds under the lower cap. No measured baseline or live approval. Read-only wheel and metadata checks passed, including a repeated targeted inspection after a Python regex escape warning. No application tests, keys, installs, provider requests, uploads or implementation performed. There is no unresolved product question preventing the independent v2 proposal. External gates remain outstanding.
