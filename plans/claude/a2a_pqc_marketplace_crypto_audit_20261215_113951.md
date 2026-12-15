# Audit pass 2: the two encryption layers (claude)

- Scope: what "double layer of encryption" means concretely, whether PQC is in scope, which libraries, measured costs,
  crypto invariants. A2A message shapes are summarised here because the envelope rides inside them.
- Repo/worktree: `/Users/pmendez_hrmxgo/orca/workspaces/A2A_PQC/A2A_PQC`, branch `A2A_PQC`, base `7fb75b8`.
- Timestamp: 2026-12-15 11:39 PST. All measurements on this machine (macOS arm64).
- Not verified: Python 3.12/3.13 OpenSSL builds (only needed if Cognee forces an older Python, see pass 3);
  third-party A2A SDK behaviour (not proposed for use).

## 1. Observed facts (measured, with commands)

### F1. Layer 1 TLS already negotiates hybrid post-quantum key exchange by default
Probe (scratchpad, self-signed P-256 cert, `openssl s_server` 4.1.0 on 127.0.0.1:18443):
- `openssl s_client -connect 127.0.0.1:18443 -CAfile cert.pem` printed `Negotiated TLS1.3 group: X25519MLKEM768`,
  `Protocol: TLSv1.3`, `Verify return code: 0 (ok)`.
- Python 3.15.2 (`ssl.OPENSSL_VERSION` = OpenSSL 4.1.0): `ssl.create_default_context(cafile=...)` client got
  `TLSv1.3` and `SSLSocket.group()` = `X25519MLKEM768`; `SSLContext.set_groups` exists.
- Python 3.14.3 (OpenSSL 3.6.2): handshake `TLSv1.3`; no `group()` / `set_groups` API (cannot report or force the
  group from Python; OpenSSL ≥ 3.5 defaults still offer X25519MLKEM768 first).
Consequence: hybrid PQ transport needs **no custom code**; it needs OpenSSL ≥ 3.5 on both ends and a probe that
proves the group.

### F2. pyca `cryptography` 51.0.1 ships ML-KEM and ML-DSA in its wheel
`pip install cryptography` into a Python 3.14 venv (scratchpad) installed 51.0.1, backend `OpenSSL 4.1.1 1 Dec 2026`.
`cryptography.hazmat.primitives.asymmetric` modules: `mlkem` (`MLKEM768PrivateKey`, `MLKEM1024PrivateKey`;
public key `encapsulate()` -> `(shared_secret, ciphertext)`, private key `decapsulate(ct)`), `mldsa`
(`MLDSA44/65/87PrivateKey`), plus `x25519`, `ed25519`; `AESGCM`; `HKDF`.
**Version pin:** `cognee` 1.6.13 requires `cryptography<51,>=43.0.0` (its METADATA line 26); installing cognee
downgraded the venv to 50.0.2, on which ML-KEM-768 and ML-DSA-65 round-trips were re-verified OK. The research
report cites the changelog: ML-KEM/ML-DSA in standard OpenSSL wheels since 48.0. Pin `cryptography>=48,<51`.
Sizes: ML-KEM-768 pk 1184 B, ct 1088 B, ss 32 B. ML-DSA-65 pk 1952 B, signature 3309 B.

### F3. Per-operation cost (cryptography 51.0.1, Python 3.14, mean of 500–2000 runs)
| Operation | µs |
|---|---|
| ML-KEM-768 keygen | 38.4 |
| ML-KEM-768 encapsulate | 9.0 |
| ML-KEM-768 decapsulate | 13.1 |
| X25519 ephemeral keygen + DH | 26.8 |
| HKDF-SHA256 (64 B ikm) | 1.4 |
| AES-256-GCM encrypt / decrypt 4 KB | 0.6 / 0.7 |
| ML-DSA-65 sign 4 KB / verify | 206.0 / 47.7 |
| Ed25519 sign 4 KB | 17.6 |
Estimated layer-2 seal ≈ 0.26 ms (dominated by ML-DSA sign), open ≈ 0.12 ms. Both are noise next to one HTTP
round trip or one Cognee recall (pass 3).

## 2. Definition of the two layers (proposal)

| | Layer 1: transport | Layer 2: end-to-end message envelope |
|---|---|---|
| Protects | each hop: buyer -> broker, broker -> seller | the A2A message payload from sender agent to recipient agent |
| Against | network observers, harvest-now-decrypt-later on the wire | the marketplace broker/operator, its logs and storage, a compromised relay; also gives sender authenticity |
| Mechanism | TLS 1.3, key exchange `X25519MLKEM768` (OpenSSL ≥ 3.5 default), server cert from a local demo CA | hybrid KEM: ephemeral X25519 DH + ML-KEM-768 encapsulation -> HKDF-SHA256 -> AES-256-GCM; hybrid signature Ed25519 + ML-DSA-65 over header+ciphertext |
| Terminated by | every hop (the broker sees layer 2 ciphertext only) | only the recipient agent |
| Code | config only (uvicorn `--ssl-*`, httpx `verify=` CA context) + a probe script | one module, ~120 lines |

Why both are needed (the demo sentence): TLS alone lets the marketplace read every task; E2E alone leaves metadata
and routing exposed on the wire and has no hop authentication. Hybrid on both: confidentiality holds if either
X25519 or ML-KEM holds.

### PQC in scope? Proposal: yes, justified by evidence
- No new dependency: `cryptography` is needed anyway (TLS certs, X25519, AES-GCM) and already exposes ML-KEM/ML-DSA (F2).
- Measured cost < 0.3 ms per message (F3).
- Layer 1 hybrid PQ is free (F1).
- The repo is named A2A_PQC; "harvest now, decrypt later" applies to agent traffic carrying business data.
Cut line: ML-KEM hybrid in layer 2 is core. ML-DSA-65 (hybrid signature) is core but droppable to Ed25519-only if
it costs time; the demo still states "PQ confidentiality, classical authenticity" honestly.

## 3. Envelope format (proposal, `a2apqc/v1`)

Carried in an A2A 1.0 `Message` as one data part (`{"data": {"a2apqc": <envelope>}}`), with the extension URI
`urn:a2apqc:e2e:v1` declared in the Agent Card `capabilities.extensions` (required: true) and listed in
`Message.extensions` (see §5).

```text
header = {v:"a2apqc/v1", kem:"X25519+MLKEM768", aead:"A256GCM", sig:"Ed25519+MLDSA65",
          from:<agent_id>, to:<agent_id>, msg_id:<uuid4>, ts:<unix seconds>,
          epk:<b64 X25519 eph pk>, kem_ct:<b64 ML-KEM ct>, nonce:<b64 12 B>}
aad    = canonical JSON(header) (sorted keys, no spaces)
ikm    = X25519(eph_sk, R.x25519_pk) || MLKEM768.decaps/encaps shared secret
key    = HKDF-SHA256(ikm, salt=None, info = "a2apqc/v1" || epk || kem_ct || R.x25519_pk, length 32)
ct     = AES-256-GCM(key, nonce, plaintext = canonical JSON of the inner A2A message parts, aad)
sigs   = {ed25519: Sign(aad || ct), mldsa65: Sign(aad || ct)}
wire   = {header, ct:<b64>, sigs}
```
Open: check `v`/alg ids equal the constants (no negotiation), `to == self`, `|now - ts| <= 300 s`, `msg_id` unseen,
both signatures verify with the **pinned** sender keys, then derive and decrypt.

Rejected designs (minimal code):
- HPKE library / JOSE-JWE: extra dependency, no ML-KEM hybrid suite in common Python packages; the 20-line
  combiner above is the X-Wing shape (KDF over both secrets plus the ciphertext and recipient key).
- `liboqs-python`, `pqcrypto`, `kyber-py`: extra C build or pure-Python slowness; unnecessary given F2.
- Custom PQ TLS: unnecessary given F1.
- Separate per-session ratchet: out of scope for 2.5 h; one KEM per message is cheap (F3).

## 4. Key distribution and trust (proposal)
- Each agent generates long-term keys on first run into `state/keys/<agent_id>.json` (gitignored; never in Cognee).
- The Agent Card carries public keys in the extension `params`, and a self-signature (Ed25519 + ML-DSA-65) over the
  canonical card.
- The buyer pins `(agent_id -> SHA-256 of the public-key bundle)` in `state/pins.json` on first verified contact
  (TOFU), and refuses a changed key afterwards. Demo moment: a tampered card from the broker is refused.
- **Security decisions never depend on LLM/recall output.** Recall may propose a seller *id*; keys and endpoints come
  only from the broker registry entry for that exact id, checked against the pin.

## 5. A2A protocol surface (needed subset), from the research report (scratchpad `a2a_pqc_facts.md`)
Spec: https://a2a-protocol.org/latest/specification/ — current version **1.0.0**.
- Agent Card at `/.well-known/agent-card.json`; required fields `name`, `description`, `supportedInterfaces`,
  `version`, `capabilities`, `defaultInputModes`, `defaultOutputModes`, `skills`.
- `capabilities.extensions[]` = `{uri, description, required, params}`; client activates with header
  `A2A-Extensions: <uri>`; each `Message.extensions[]` lists it. Clients send `A2A-Version: 1.0`.
- JSON-RPC 2.0 method names in 1.0: `SendMessage`, `GetTask`, ... (`message/send` is the 0.3 name).
- `Message {messageId, role: ROLE_USER|ROLE_AGENT, parts[], contextId?, taskId?, metadata?, extensions[]}`;
  a `Part` holds exactly one of `text` / `raw` / `url` / `data` (+ optional `metadata`); **no `kind` field in 1.0**.
- Signed cards exist in the spec (`AgentCardSignature`, JWS over the RFC 8785 canonical card); message
  encryption does not (only HTTPS). Unofficial: IETF draft-chapman-a2a-mls-03 (MLS E2E as an A2A 1.0 extension).
- `a2a-sdk` 1.4.1 (requires Python ≥ 3.10): 1.x removed `A2AStarletteApplication`/`A2AFastAPIApplication`;
  the official hello-world is ~360 lines over 3 files; types are protobuf objects.
Decision input for v1: a hand-rolled `SendMessage` + Agent Card subset on FastAPI/httpx is ~100 lines and stays
wire-compatible with A2A 1.0. The envelope rides as `{"data": {"a2apqc": <wire>}}` in `parts`, and
`Message.extensions = ["urn:a2apqc:e2e:v1"]`.

## 6. Implicit invariants (crypto)
| Id | Invariant | Status and proof | Kept by |
|---|---|---|---|
| C1 | (key, nonce) pair never repeats | Proven by construction: a fresh ephemeral X25519 key and fresh ML-KEM encapsulation per message give a fresh key; the key is used for exactly one `encrypt`. | unit test: two seals of the same plaintext differ in `epk`, `kem_ct`, `ct` |
| C2 | every header field is bound | Proven by construction (aad = whole header, signatures over aad‖ct) | parametrised test: mutate each header field -> open fails |
| C3 | hybrid: key depends on both secrets | Proven by construction (ikm concatenation) | test: swap the ML-KEM ct for another valid ct -> decrypt fails; same for `epk` |
| C4 | sender authenticity | Holds only if keys are pinned; **refuted without pinning**: counterexample = broker serves its own card with its own keys for seller id S; buyer would encrypt to the broker. Hence §4 pinning. | test: substituted card -> refused |
| C5 | no replay | **Refuted if the seen-set is in memory only**: restart, then replay inside the 300 s window succeeds. Persist seen `msg_id`s (JSONL in `state/`). | test: replay after "restart" (new opener instance on the same file) -> refused |
| C6 | broker never holds plaintext | Proven by construction if the broker only stores `wire` | integration test: canary string in a task is absent from broker memory, logs and state files |
| C7 | no downgrade | Layer 2: constants, no negotiation (finite domain). Layer 1: client sets `minimum_version = TLSv1_3`; on Python 3.15 `set_groups("X25519MLKEM768")` forbids classical fallback; on 3.14 the group can only be proven by the `openssl s_client` probe | probe script output in the demo |
| C8 | key material never committed or sent to Cognee | `.gitignore` gains `state/`; keys never pass through memory APIs | test: `git check-ignore state/keys/x.json`; grep test that memory writer never receives key fields |

## 7. Performance (this pass)
- Baseline (naive design this pass rejects): a new TLS connection per message (~1–3 ms handshake on localhost,
  not yet measured here) plus a pure-Python PQ KEM (milliseconds per op, not measured).
- Chosen: keep-alive `httpx.Client` per peer (one handshake per peer per run) + native ML-KEM (F3 ≈ 0.26 ms seal).
- 100x target on the per-message encryption path is plausible against that naive baseline; the end-to-end path is
  bounded by Cognee/LLM network calls (pass 3), not crypto. Measure with a `bench` command (`time.perf_counter`
  over 1000 seal/open) and an HTTP round-trip timer.

## 8. First/second-degree consequences
- First: new `crypto` module, keys/pins state files, TLS cert generation, Agent Card extension params.
- Second: the broker must treat payloads as opaque (no server-side search of task content); the Cognee memory can
  store outcomes only after the recipient decrypts (memory sits on the agent side, never the broker); Cognee's LLM
  provider receives whatever the agent remembers in plaintext, so only sample data and outcome summaries go to
  memory; certs/keys must be regenerated on a fresh clone (bootstrap command).

## 9. Commands run
`openssl req ... s_server ... s_client` probe; Python 3.14/3.15 `ssl` probes; scratch venv `pip install cryptography`
(51.0.1); API listing; micro-benchmark. All OK.
