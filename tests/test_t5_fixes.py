"""Trail #5 review fixes: TLS leaf rotation (I1), TLS negatives (I2), stronger properties (I3)."""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import socket
import ssl
import stat
import threading
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from market.memory import MemoryAdapter, RunPaths, resolve_run_paths
from market.wire import (
    EXTENSION_URI,
    MAX_WIRE_BYTES,
    SUITE_ID,
    WireError,
    _generate_self_signed_leaf,
    build_client_ssl_context,
    build_server_ssl_context,
    check_tls_leaves,
    crypto_dir,
    init_run_crypto,
    make_epoch,
    make_order_body,
    make_receipt_body,
    open_envelope,
    rotate_run_tls,
    seal_envelope,
    strict_loads_json,
    tls_leaf_not_valid_after,
    unwrap_a2a_request,
    unwrap_a2a_response,
    wrap_a2a_request,
    wrap_a2a_response,
)

ROLES = ("broker", "mint", "pine", "oak", "cedar", "willow")


def _paths(tmp_path: Path, run: str = "t5fix") -> RunPaths:
    return resolve_run_paths(run=run, env={"APP_STATE_DIR": str(tmp_path / "st")})


def _replace_with_expired_leaf(paths: RunPaths, role: str) -> None:
    past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=10)
    key_pem, cert_pem = _generate_self_signed_leaf(role, now=past)
    cdir = crypto_dir(paths)
    for name, data in ((f"{role}.key.pem", key_pem), (f"{role}.cert.pem", cert_pem)):
        (cdir / name).unlink()
        fd = os.open(cdir / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)


def _raw_server_ctx(paths: RunPaths, role: str, *, max_version: ssl.TLSVersion) -> ssl.SSLContext:
    """A server context that bypasses our guards, to impersonate a misconfigured peer."""
    cdir = crypto_dir(paths)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.maximum_version = max_version
    ctx.load_cert_chain(certfile=str(cdir / f"{role}.cert.pem"), keyfile=str(cdir / f"{role}.key.pem"))
    return ctx


class _LoopbackServer:
    def __init__(self, ctx: ssl.SSLContext, count: int) -> None:
        self._ctx = ctx
        self._count = count
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(count)
        self.port = self._sock.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def _serve(self) -> None:
        for _ in range(self._count):
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            try:
                with self._ctx.wrap_socket(conn, server_side=True) as tls_conn:
                    tls_conn.settimeout(2.0)
                    if tls_conn.recv(16):
                        tls_conn.sendall(b"ok")
            except (ssl.SSLError, TimeoutError, OSError):
                pass
            finally:
                conn.close()

    def __enter__(self) -> "_LoopbackServer":
        self._thread.start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self._thread.join(timeout=3)
        self._sock.close()


def _client_roundtrip(ctx: ssl.SSLContext, port: int, *, hostname: str = "127.0.0.1") -> str:
    with socket.create_connection(("127.0.0.1", port), timeout=3) as raw:
        with ctx.wrap_socket(raw, server_hostname=hostname) as tls_cli:
            tls_cli.sendall(b"hi")
            assert tls_cli.recv(16) == b"ok"
            return str(tls_cli.version())


# ---------------------------------------------------------------- I1: rotation


def test_rotate_tls_replaces_only_leaves_and_keeps_aead_keys(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    init_run_crypto(paths)
    cdir = crypto_dir(paths)
    key_files = sorted(p.name for p in cdir.glob("*_keys.json"))
    before_keys = {name: (cdir / name).read_bytes() for name in key_files}
    manifest_before = (cdir / "crypto_manifest.json").read_bytes()
    before_leaves = {role: (cdir / f"{role}.cert.pem").read_bytes() for role in ROLES}
    before_privs = {role: (cdir / f"{role}.key.pem").read_bytes() for role in ROLES}

    res = rotate_run_tls(paths)

    assert res["status"] == "rotated"
    assert res["roles"] == list(ROLES)
    # AEAD key bundles and manifest are byte-identical: rotation never touches them.
    assert key_files == sorted(f"{role}_keys.json" for role in ("buyer", *ROLES[1:]))
    assert {name: (cdir / name).read_bytes() for name in key_files} == before_keys
    assert (cdir / "crypto_manifest.json").read_bytes() == manifest_before
    for role in ROLES:
        # Each role gets a fresh, independent key pair and leaf.
        assert (cdir / f"{role}.cert.pem").read_bytes() != before_leaves[role]
        assert (cdir / f"{role}.key.pem").read_bytes() != before_privs[role]
        for suffix in (".cert.pem", ".key.pem"):
            assert stat.S_IMODE((cdir / f"{role}{suffix}").stat().st_mode) == 0o600
    privs = [(cdir / f"{role}.key.pem").read_bytes() for role in ROLES]
    assert len(set(privs)) == len(ROLES)
    assert stat.S_IMODE(cdir.stat().st_mode) == 0o700
    # No staged leftovers.
    assert not list(cdir.glob("*.rotate"))
    # Fresh leaves stay short-lived (well under a CA lifetime).
    remaining = tls_leaf_not_valid_after(paths, "mint") - dt.datetime.now(dt.timezone.utc)
    assert dt.timedelta(hours=47) < remaining <= dt.timedelta(hours=48)


def test_rotate_tls_requires_completed_init(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    with pytest.raises(WireError) as exc:
        rotate_run_tls(paths)
    assert exc.value.code == "not_initialized"
    assert not crypto_dir(paths).exists()

    # A partial init (no manifest) is not silently "repaired" by rotation.
    init_run_crypto(paths)
    (crypto_dir(paths) / "crypto_manifest.json").unlink()
    with pytest.raises(WireError) as exc:
        rotate_run_tls(paths)
    assert exc.value.code == "not_initialized"


def test_rotate_tls_failure_leaves_existing_leaves_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import market.wire as wire

    paths = _paths(tmp_path)
    init_run_crypto(paths)
    cdir = crypto_dir(paths)
    before = {p.name: p.read_bytes() for p in cdir.iterdir()}
    real = wire._generate_self_signed_leaf
    calls = {"n": 0}

    def _flaky(role: str, **kw: Any) -> tuple[bytes, bytes]:
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("simulated failure mid-rotation")
        return real(role, **kw)

    monkeypatch.setattr(wire, "_generate_self_signed_leaf", _flaky)
    with pytest.raises(RuntimeError):
        rotate_run_tls(paths)
    assert {p.name: p.read_bytes() for p in cdir.iterdir()} == before


def test_expired_leaf_fails_closed_and_rotation_recovers(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    init_run_crypto(paths)
    _replace_with_expired_leaf(paths, "mint")

    # Our server refuses to start on an expired leaf, with an actionable code.
    with pytest.raises(WireError) as exc:
        build_server_ssl_context(paths, "mint")
    assert exc.value.code == "tls_leaf_expired"
    assert "--rotate-tls" in exc.value.message
    with pytest.raises(WireError) as exc:
        check_tls_leaves(paths)
    assert exc.value.code == "tls_leaf_expired"

    # I2: a peer that still serves the expired leaf is rejected by our verified client.
    with _LoopbackServer(_raw_server_ctx(paths, "mint", max_version=ssl.TLSVersion.TLSv1_3), 1) as srv:
        with pytest.raises(ssl.SSLCertVerificationError) as tls_exc:
            _client_roundtrip(build_client_ssl_context(paths, "mint"), srv.port)
        assert "expired" in str(tls_exc.value).lower()

    rotate_run_tls(paths)
    check_tls_leaves(paths)
    with _LoopbackServer(build_server_ssl_context(paths, "mint"), 1) as srv:
        assert _client_roundtrip(build_client_ssl_context(paths, "mint"), srv.port) == "TLSv1.3"


def test_check_tls_leaves_flags_leaves_expiring_soon(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    init_run_crypto(paths)
    check_tls_leaves(paths, min_remaining=dt.timedelta(hours=1))
    with pytest.raises(WireError) as exc:
        check_tls_leaves(paths, min_remaining=dt.timedelta(hours=49))
    assert exc.value.code == "tls_leaf_expiring"
    assert "--rotate-tls" in exc.value.message


def test_cli_init_rotate_tls_and_serve_refuses_expired_leaf(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import market.__main__ as cli

    paths = _paths(tmp_path)
    adapter = MemoryAdapter(paths)
    factory: Callable[[str | None], MemoryAdapter] = lambda _r: adapter

    # Rotation before init is refused.
    assert cli.run_cli(["--json", "init", "--rotate-tls"], adapter_factory=factory) == 1
    assert json.loads(capsys.readouterr().out)["reason_code"] == "not_initialized"

    assert cli.run_cli(["--json", "init"], adapter_factory=factory) == 0
    capsys.readouterr()
    keys_before = (crypto_dir(paths) / "buyer_keys.json").read_bytes()
    _replace_with_expired_leaf(paths, "broker")

    served: list[bool] = []

    async def _fake_serve_app(*_a: Any, **_kw: Any) -> None:
        served.append(True)

    monkeypatch.setattr(cli, "serve_app", _fake_serve_app)
    assert cli.run_cli(["--json", "serve"], adapter_factory=factory) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["reason_code"] == "tls_leaf_expired"
    assert served == []

    assert cli.run_cli(["--json", "init", "--rotate-tls"], adapter_factory=factory) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "rotated"
    assert (crypto_dir(paths) / "buyer_keys.json").read_bytes() == keys_before

    assert cli.run_cli(["--json", "serve"], adapter_factory=factory) == 0
    assert served == [True]


# ---------------------------------------------------------------- I2: TLS negatives


def test_client_refuses_tls12_only_server(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    init_run_crypto(paths)
    with _LoopbackServer(_raw_server_ctx(paths, "mint", max_version=ssl.TLSVersion.TLSv1_2), 1) as srv:
        with pytest.raises(ssl.SSLError):
            _client_roundtrip(build_client_ssl_context(paths, "mint"), srv.port)


@pytest.mark.parametrize("hostname", ["localhost", "127.0.0.2", "mint"])
def test_client_rejects_wrong_hostname(tmp_path: Path, hostname: str) -> None:
    paths = _paths(tmp_path)
    init_run_crypto(paths)
    with _LoopbackServer(build_server_ssl_context(paths, "mint"), 1) as srv:
        with pytest.raises(ssl.SSLCertVerificationError):
            _client_roundtrip(build_client_ssl_context(paths, "mint"), srv.port, hostname=hostname)


# ---------------------------------------------------------------- I3: properties

_SEEN_NONCES: set[bytes] = set()
_FIXED_ORDER_ID = "5f0c2d8e-8a3b-4c1d-9e2f-1a2b3c4d5e6f"

_cue_text = st.text(min_size=1, max_size=60).filter(lambda s: s.strip() != "")


@st.composite
def _cues(draw: st.DrawFn) -> list[dict[str, Any]]:
    a = draw(st.integers(min_value=0, max_value=10_000))
    b = draw(st.integers(min_value=a + 1, max_value=a + 10_000))
    c = draw(st.integers(min_value=b, max_value=b + 10_000))
    d = draw(st.integers(min_value=c + 1, max_value=c + 10_000))
    return [
        {"start_ms": a, "end_ms": b, "speaker": draw(_cue_text), "text": draw(_cue_text)},
        {"start_ms": c, "end_ms": d, "speaker": draw(_cue_text), "text": draw(_cue_text)},
    ]


def _hdr(seller: str, direction: str, epoch: str, order_id: str) -> dict[str, Any]:
    return {
        "v": 1,
        "buyer": "harbor",
        "seller": seller,
        "epoch": epoch,
        "order_id": order_id,
        "direction": direction,
        "suite": SUITE_ID,
        "extension": EXTENSION_URI,
    }


def _open_expect(env: dict[str, Any], key: bytes, hdr: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    return open_envelope(
        env,
        key,
        expected_seller=hdr["seller"],
        expected_direction=hdr["direction"],
        expected_epoch=hdr["epoch"],
    )


@settings(max_examples=150, deadline=None)
@given(
    seller=st.sampled_from(["mint", "pine"]),
    credits=st.integers(min_value=1, max_value=99),
    mode=st.sampled_from(["basic", "speakers"]),
    cues=_cues(),
    nonce_index=st.integers(min_value=0, max_value=11),
    nonce_mask=st.integers(min_value=1, max_value=255),
)
@example(
    seller="mint",
    credits=1,
    mode="basic",
    cues=[
        {"start_ms": 0, "end_ms": 1, "speaker": "A", "text": "x"},
        {"start_ms": 1, "end_ms": 2, "speaker": "B", "text": "é\U0001f600"},
    ],
    nonce_index=0,
    nonce_mask=1,
)
@example(
    seller="pine",
    credits=99,
    mode="speakers",
    cues=[
        {"start_ms": 10_000, "end_ms": 20_000, "speaker": " s ", "text": "\"quoted\" <b>"},
        {"start_ms": 20_000, "end_ms": 30_000, "speaker": "S2", "text": "line\nbreak"},
    ],
    nonce_index=11,
    nonce_mask=255,
)
def test_property_bounded_orders_roundtrip_and_nonce_tamper(
    seller: str, credits: int, mode: str, cues: list[dict[str, Any]], nonce_index: int, nonce_mask: int
) -> None:
    key = os.urandom(32)
    hdr = _hdr(seller, "order", make_epoch(), str(uuid4()))
    body = make_order_body(offer_id="M1" if seller == "mint" else "P1", credits=credits, mode=mode, cues=cues)
    env = seal_envelope(hdr, body, key)

    nonce = base64.b64decode(env["nonce"])
    # Nonces are unique across every sample in the run, not just within one example.
    assert nonce not in _SEEN_NONCES
    _SEEN_NONCES.add(nonce)

    assert _open_expect(env, key, hdr) == (hdr, body)

    tampered_nonce = bytearray(nonce)
    tampered_nonce[nonce_index] ^= nonce_mask
    tampered = dict(env, nonce=base64.b64encode(bytes(tampered_nonce)).decode("ascii"))
    with pytest.raises(WireError) as exc:
        _open_expect(tampered, key, hdr)
    assert exc.value.code == "auth_failed"


_AAD_SUBSTITUTES: dict[str, Callable[[dict[str, Any]], Any]] = {
    "seller": lambda h: "pine" if h["seller"] == "mint" else "mint",
    "direction": lambda h: "receipt",
    "epoch": lambda h: make_epoch(),
    "order_id": lambda h: str(uuid4()),
}
_FIXED_SUBSTITUTES: dict[str, Any] = {
    "v": 2,
    "buyer": "mallory",
    "suite": "A128GCM",
    "extension": "urn:other:v1",
}


@settings(max_examples=150, deadline=None)
@given(
    field=st.sampled_from(sorted(_AAD_SUBSTITUTES) + sorted(_FIXED_SUBSTITUTES)),
    seller=st.sampled_from(["mint", "pine"]),
    direction=st.sampled_from(["order", "receipt"]),
)
@example(field="order_id", seller="mint", direction="order")
@example(field="direction", seller="pine", direction="order")
@example(field="extension", seller="mint", direction="receipt")
def test_property_any_header_field_tamper_fails_closed(field: str, seller: str, direction: str) -> None:
    key = os.urandom(32)
    order_id = str(uuid4())
    offer_id = "M1" if seller == "mint" else "P1"
    hdr = _hdr(seller, direction, make_epoch(), order_id)
    if direction == "order":
        body = make_order_body(
            offer_id=offer_id,
            credits=3,
            mode="basic",
            cues=[
                {"start_ms": 0, "end_ms": 1, "speaker": "A", "text": "x"},
                {"start_ms": 1, "end_ms": 2, "speaker": "B", "text": "y"},
            ],
        )
    else:
        body = make_receipt_body(
            status="ok", order_id=order_id, offer_id=offer_id, credits=3, mode="basic", vtt="WEBVTT\n"
        )
    env = seal_envelope(hdr, body, key)

    mutated = dict(hdr)
    if field in _AAD_SUBSTITUTES:
        mutated[field] = _AAD_SUBSTITUTES[field](hdr)
        if field == "direction":
            mutated[field] = "receipt" if direction == "order" else "order"
        expected_code = "auth_failed"
    else:
        mutated[field] = _FIXED_SUBSTITUTES[field]
        expected_code = "invalid_header"
    tampered = dict(env, header=mutated)
    # Open with expectations that match the tampered header, so only the AEAD tag can catch it.
    with pytest.raises(WireError) as exc:
        open_envelope(
            tampered,
            key,
            expected_seller=mutated["seller"],
            expected_direction=mutated["direction"],
            expected_epoch=mutated["epoch"],
        )
    assert exc.value.code == expected_code


def _valid_rpc(kind: str) -> tuple[dict[str, Any], str]:
    key = os.urandom(32)
    order_id = str(uuid4())
    if kind == "request":
        hdr = _hdr("mint", "order", make_epoch(), order_id)
        body = make_order_body(
            offer_id="M1",
            credits=3,
            mode="basic",
            cues=[
                {"start_ms": 0, "end_ms": 1, "speaker": "A", "text": "x"},
                {"start_ms": 1, "end_ms": 2, "speaker": "B", "text": "y"},
            ],
        )
        return wrap_a2a_request(seal_envelope(hdr, body, key)), order_id
    hdr = _hdr("mint", "receipt", make_epoch(), order_id)
    body = make_receipt_body(status="ok", order_id=order_id, offer_id="M1", credits=3, mode="basic", vtt="WEBVTT\n")
    return wrap_a2a_response(seal_envelope(hdr, body, key)), order_id


def _message(payload: dict[str, Any]) -> dict[str, Any]:
    return payload["params"]["message"] if "params" in payload else payload["result"]["message"]


def _mutate_rpc(payload: dict[str, Any], mutation: str, pad: int) -> tuple[bytes, str]:
    msg = _message(payload)
    if mutation == "missing_parts":
        msg["parts"] = []
        code = "invalid_rpc"
    elif mutation == "extra_part":
        msg["parts"].append({"data": msg["parts"][0]["data"]})
        code = "invalid_rpc"
    elif mutation == "extra_part_key":
        msg["parts"][0]["text"] = "x" * (pad % 50)
        code = "invalid_rpc"
    elif mutation == "missing_part_key":
        msg["parts"][0] = {}
        code = "invalid_rpc"
    elif mutation == "extra_message_key":
        msg["contextId"] = "c"
        code = "invalid_rpc"
    elif mutation == "missing_message_id":
        del msg["messageId"]
        code = "invalid_rpc"
    else:
        code = ""
    raw = json.dumps(payload).encode("utf-8")
    if mutation == "duplicate_top_key":
        raw = b'{"jsonrpc":"2.0",' + raw[1:]
        code = "duplicate_json_key"
    elif mutation == "duplicate_nested_key":
        raw = raw.replace(b'"role": ', b'"role": "X", "role": ', 1)
        code = "duplicate_json_key"
    elif mutation == "invalid_utf8":
        # An otherwise-valid JSON document whose string value carries invalid UTF-8.
        raw = raw.replace(b'"messageId": "', b'"messageId": "\xff\xfe', 1)
        code = "invalid_utf8"
    elif mutation == "oversized":
        msg_raw = raw[:-1] + b',"pad":"' + b"a" * (MAX_WIRE_BYTES + pad) + b'"}'
        raw = msg_raw
        code = "payload_too_large"
    return raw, code


_RPC_MUTATIONS = [
    "missing_parts",
    "extra_part",
    "extra_part_key",
    "missing_part_key",
    "extra_message_key",
    "missing_message_id",
    "duplicate_top_key",
    "duplicate_nested_key",
    "invalid_utf8",
    "oversized",
]


@settings(max_examples=150, deadline=None)
@given(
    kind=st.sampled_from(["request", "response"]),
    mutation=st.sampled_from(_RPC_MUTATIONS),
    pad=st.integers(min_value=1, max_value=4096),
)
@example(kind="request", mutation="duplicate_nested_key", pad=1)
@example(kind="response", mutation="invalid_utf8", pad=1)
@example(kind="request", mutation="extra_part", pad=1)
@example(kind="response", mutation="oversized", pad=1)
def test_property_jsonrpc_mutations_fail_with_specific_code(kind: str, mutation: str, pad: int) -> None:
    payload, order_id = _valid_rpc(kind)

    # The unmutated payload parses and unwraps.
    parsed_ok = strict_loads_json(json.dumps(payload).encode("utf-8"))
    if kind == "request":
        unwrap_a2a_request(parsed_ok, expected_seller="mint")
    else:
        unwrap_a2a_response(parsed_ok, expected_seller="mint", expected_order_id=order_id)

    raw, code = _mutate_rpc(payload, mutation, pad)
    with pytest.raises(WireError) as exc:
        parsed = strict_loads_json(raw)
        if kind == "request":
            unwrap_a2a_request(parsed, expected_seller="mint")
        else:
            unwrap_a2a_response(parsed, expected_seller="mint", expected_order_id=order_id)
    assert exc.value.code == code


@settings(max_examples=100, deadline=None)
@given(prefix=st.binary(max_size=32), bad=st.sampled_from([b"\xff", b"\xc0\x80", b"\xed\xa0\x80", b"\xf8\x88"]))
@example(prefix=b"", bad=b"\xff")
def test_property_invalid_utf8_inside_valid_json_is_rejected(prefix: bytes, bad: bytes) -> None:
    safe = prefix.decode("latin-1").encode("ascii", errors="ignore").replace(b"\\", b"").replace(b'"', b"")
    safe = bytes(ch for ch in safe if ch >= 0x20)
    raw = b'{"a":"' + safe + bad + b'"}'
    with pytest.raises(WireError) as exc:
        strict_loads_json(raw)
    assert exc.value.code == "invalid_utf8"
