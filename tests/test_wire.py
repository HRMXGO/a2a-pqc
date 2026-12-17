from __future__ import annotations

import base64
import json
import os
import socket
import ssl
import stat
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from market.buyer import SAMPLE_CUES, render_webvtt
from market.memory import resolve_run_paths
from market.wire import (
    EXTENSION_URI,
    MAX_WIRE_BYTES,
    SUITE_ID,
    WireError,
    build_client_ssl_context,
    build_server_ssl_context,
    ciphertext_preview,
    init_run_crypto,
    load_role_keys,
    make_epoch,
    make_order_body,
    make_receipt_body,
    open_envelope,
    parse_tls13_server_hello_group,
    seal_envelope,
    strict_loads_json,
    unwrap_a2a_request,
    unwrap_a2a_response,
    wrap_a2a_request,
    wrap_a2a_response,
)


def _make_header(
    *,
    seller: str = "pine",
    direction: str = "order",
    epoch: str | None = None,
    order_id: str | None = None,
) -> dict[str, Any]:
    return {
        "v": 1,
        "buyer": "harbor",
        "seller": seller,
        "epoch": epoch or make_epoch(),
        "order_id": order_id or str(uuid4()),
        "direction": direction,
        "suite": SUITE_ID,
        "extension": EXTENSION_URI,
    }


def test_init_run_crypto_role_separation_and_no_overwrite(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="cryptotest", env={"APP_STATE_DIR": str(tmp_path / "st")})
    res = init_run_crypto(paths)
    assert res["status"] == "initialized"
    assert res["run"] == "cryptotest"

    crypto_dir = paths.run_dir / "crypto"
    assert stat.S_IMODE(crypto_dir.stat().st_mode) == 0o700
    for name in (
        "buyer_keys.json",
        "mint_keys.json",
        "pine_keys.json",
        "oak_keys.json",
        "broker.key.pem",
        "broker.cert.pem",
        "mint.key.pem",
        "mint.cert.pem",
        "pine.key.pem",
        "pine.cert.pem",
        "oak.key.pem",
        "oak.cert.pem",
    ):
        p = crypto_dir / name
        assert p.is_file()
        assert stat.S_IMODE(p.stat().st_mode) == 0o600

    # Broker has NO application key file at all
    assert not (crypto_dir / "broker_keys.json").exists()

    buyer_keys = load_role_keys(paths, "buyer")
    mint_keys = load_role_keys(paths, "mint")
    pine_keys = load_role_keys(paths, "pine")
    oak_keys = load_role_keys(paths, "oak")

    assert buyer_keys["mint"]["order"] == mint_keys["mint"]["order"]
    assert buyer_keys["mint"]["receipt"] == mint_keys["mint"]["receipt"]
    assert buyer_keys["pine"]["order"] == pine_keys["pine"]["order"]
    assert buyer_keys["pine"]["receipt"] == pine_keys["pine"]["receipt"]
    assert oak_keys == {"oak": buyer_keys["oak"]}
    assert set(mint_keys) == {"mint"} and set(pine_keys) == {"pine"}
    all_keys = {
        buyer_keys["mint"]["order"],
        buyer_keys["mint"]["receipt"],
        buyer_keys["pine"]["order"],
        buyer_keys["pine"]["receipt"],
        buyer_keys["oak"]["order"],
        buyer_keys["oak"]["receipt"],
    }
    assert len(all_keys) == 6
    assert all(len(k) == 32 for k in all_keys)

    # Second init refuses to overwrite
    with pytest.raises(WireError) as exc:
        init_run_crypto(paths)
    assert exc.value.code == "already_initialized"


def test_envelope_roundtrip_preview_and_negatives(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="envtest", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths)
    buyer_keys = load_role_keys(paths, "buyer")
    pine_keys = load_role_keys(paths, "pine")
    mint_keys = load_role_keys(paths, "mint")

    epoch = make_epoch()
    order_id = str(uuid4())
    hdr = _make_header(seller="pine", direction="order", epoch=epoch, order_id=order_id)
    body = make_order_body(offer_id="P1", credits=4, mode="speakers", cues=SAMPLE_CUES)

    env = seal_envelope(hdr, body, buyer_keys["pine"]["order"])

    # Safe ciphertext preview exposes NO plaintext or complete frame
    preview = ciphertext_preview(env)
    assert preview["suite"] == "A256GCM"
    assert preview["nonce_bytes"] == 12
    assert preview["ciphertext_bytes"] >= 16
    assert preview["prefix_b64"].endswith("...")
    assert "Doors open" not in json.dumps(preview)
    assert "Doors open" not in json.dumps(env)

    # Pine opens it cleanly
    seen_nonces: set[bytes] = set()
    out_hdr, out_body = open_envelope(
        env,
        pine_keys["pine"]["order"],
        expected_seller="pine",
        expected_direction="order",
        expected_epoch=epoch,
        seen_nonces=seen_nonces,
    )
    assert out_hdr == hdr
    assert out_body == body

    # Nonce reuse in same epoch rejected
    with pytest.raises(WireError) as exc_nonce:
        open_envelope(
            env,
            pine_keys["pine"]["order"],
            expected_seller="pine",
            expected_direction="order",
            expected_epoch=epoch,
            seen_nonces=seen_nonces,
        )
    assert exc_nonce.value.code == "replayed_nonce"

    # Wrong key (Mint key or receipt key) fails authentication
    with pytest.raises(WireError) as exc_key:
        open_envelope(
            env,
            mint_keys["mint"]["order"],
            expected_seller="pine",
            expected_direction="order",
            expected_epoch=epoch,
        )
    assert exc_key.value.code == "auth_failed"

    with pytest.raises(WireError) as exc_dir_key:
        open_envelope(
            env,
            pine_keys["pine"]["receipt"],
            expected_seller="pine",
            expected_direction="order",
            expected_epoch=epoch,
        )
    assert exc_dir_key.value.code == "auth_failed"

    # Stale epoch / wrong seller / wrong direction rejected before work
    with pytest.raises(WireError) as exc_epoch:
        open_envelope(
            env,
            pine_keys["pine"]["order"],
            expected_seller="pine",
            expected_direction="order",
            expected_epoch=make_epoch(),
        )
    assert exc_epoch.value.code == "epoch_mismatch"

    # Tampering AAD field (order_id) breaks auth tag
    tampered_aad = json.loads(json.dumps(env))
    tampered_aad["header"]["order_id"] = str(uuid4())
    with pytest.raises(WireError) as exc_aad:
        open_envelope(
            tampered_aad,
            pine_keys["pine"]["order"],
            expected_seller="pine",
            expected_direction="order",
            expected_epoch=epoch,
        )
    assert exc_aad.value.code == "auth_failed"

    # Receipt round trip (ok and declined)
    rec_hdr = _make_header(seller="pine", direction="receipt", epoch=epoch, order_id=order_id)
    rec_body = make_receipt_body(
        status="ok",
        order_id=order_id,
        offer_id="P1",
        credits=4,
        mode="speakers",
        vtt=render_webvtt("speakers"),
    )
    rec_env = seal_envelope(rec_hdr, rec_body, pine_keys["pine"]["receipt"])
    r_hdr, r_body = open_envelope(
        rec_env,
        buyer_keys["pine"]["receipt"],
        expected_seller="pine",
        expected_direction="receipt",
        expected_epoch=epoch,
        expected_order_id=order_id,
    )
    assert r_hdr["order_id"] == order_id
    assert r_body["status"] == "ok"
    assert "Ana: Doors open." in r_body["vtt"]

    # Cross-order receipt rejected
    with pytest.raises(WireError) as exc_xord:
        open_envelope(
            rec_env,
            buyer_keys["pine"]["receipt"],
            expected_seller="pine",
            expected_direction="receipt",
            expected_epoch=epoch,
            expected_order_id=str(uuid4()),
        )
    assert exc_xord.value.code == "order_mismatch"


def test_a2a_jsonrpc_wrapping_and_strict_json_negatives() -> None:
    key = os.urandom(32)
    epoch = make_epoch()
    order_id = str(uuid4())
    hdr = _make_header(seller="mint", direction="order", epoch=epoch, order_id=order_id)
    body = make_order_body(offer_id="M1", credits=2, mode="basic", cues=SAMPLE_CUES)
    env = seal_envelope(hdr, body, key)

    req = wrap_a2a_request(env)
    unwrapped, req_meta = unwrap_a2a_request(req, expected_seller="mint")
    assert unwrapped == env
    assert req_meta["rpc_id"] == order_id

    rec_hdr = _make_header(seller="mint", direction="receipt", epoch=epoch, order_id=order_id)
    rec_body = make_receipt_body(
        status="declined",
        order_id=order_id,
        offer_id="M1",
        credits=2,
        mode="basic",
        decline_code="price_mismatch",
    )
    rec_env = seal_envelope(rec_hdr, rec_body, key)
    resp = wrap_a2a_response(rec_env)
    u_resp, resp_meta = unwrap_a2a_response(resp, expected_seller="mint", expected_order_id=order_id)
    assert u_resp == rec_env
    assert resp_meta["rpc_id"] == order_id

    # Strict JSON rejects duplicate keys, bad UTF-8, oversized payload, non-object
    with pytest.raises(WireError):
        strict_loads_json(b'{"a":1,"a":2}')
    with pytest.raises(WireError):
        strict_loads_json(b"\xff\xfe")
    with pytest.raises(WireError):
        strict_loads_json(b" " * (MAX_WIRE_BYTES + 1))
    with pytest.raises(WireError):
        strict_loads_json(b"[1, 2, 3]")

    # Extra part or mismatched RPC ID rejected
    bad_req = json.loads(json.dumps(req))
    bad_req["params"]["message"]["parts"].append({"data": env})
    with pytest.raises(WireError):
        unwrap_a2a_request(bad_req, expected_seller="mint")

    bad_rpc = json.loads(json.dumps(req))
    bad_rpc["id"] = str(uuid4())
    with pytest.raises(WireError):
        unwrap_a2a_request(bad_rpc, expected_seller="mint")

    # Wrong direction on request (receipt stuffed into request) rejected
    with pytest.raises(WireError):
        unwrap_a2a_request(wrap_a2a_request(rec_env), expected_seller="mint")


def test_tls13_enforcement_rejects_tls12_and_wrong_trust_cert(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="tlstest", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths)
    srv_ctx = build_server_ssl_context(paths, "mint")
    cli_ok = build_client_ssl_context(paths, "mint")
    cli_wrong_cert = build_client_ssl_context(paths, "pine")

    server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_sock.bind(("127.0.0.1", 0))
    port = server_sock.getsockname()[1]
    server_sock.listen(5)

    def _serve_n(count: int) -> None:
        for _ in range(count):
            conn, _ = server_sock.accept()
            try:
                with srv_ctx.wrap_socket(conn, server_side=True) as tls_conn:
                    tls_conn.settimeout(2.0)
                    data = tls_conn.recv(16)
                    if data:
                        tls_conn.sendall(b"ok")
            except (ssl.SSLError, TimeoutError, OSError):
                pass
            finally:
                conn.close()

    t = threading.Thread(target=_serve_n, args=(4,), daemon=True)
    t.start()

    try:
        # 1. Verified TLS 1.3 succeeds
        with socket.create_connection(("127.0.0.1", port), timeout=3) as raw:
            with cli_ok.wrap_socket(raw, server_hostname="127.0.0.1") as tls_cli:
                assert tls_cli.version() == "TLSv1.3"
                tls_cli.sendall(b"hi")
                assert tls_cli.recv(16) == b"ok"

        # 2. Pure-Python MemoryBIO probe observes the real negotiated TLS 1.3 group
        from market.wire import probe_tls13_group_bio

        probe = probe_tls13_group_bio("127.0.0.1", port, cli_ok)
        assert probe["tls_version"] == "TLSv1.3"
        assert probe["group_available"] is True
        assert probe["group"] != "Group unavailable"

        # 3. Wrong trust leaf (Pine cert against Mint server) fails verification
        with pytest.raises(ssl.SSLCertVerificationError):
            with socket.create_connection(("127.0.0.1", port), timeout=3) as raw:
                with cli_wrong_cert.wrap_socket(raw, server_hostname="127.0.0.1"):
                    pass

        # 4. TLS 1.2 client rejected by TLS 1.3-only server
        cli_12 = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        cli_12.load_verify_locations(cafile=str(paths.run_dir / "crypto" / "mint.cert.pem"))
        cli_12.minimum_version = ssl.TLSVersion.TLSv1_2
        cli_12.maximum_version = ssl.TLSVersion.TLSv1_2
        with pytest.raises(ssl.SSLError):
            with socket.create_connection(("127.0.0.1", port), timeout=3) as raw:
                with cli_12.wrap_socket(raw, server_hostname="127.0.0.1"):
                    pass
    finally:
        t.join(timeout=3)
        server_sock.close()


def test_parse_tls13_server_hello_group_parser() -> None:
    # Build minimal synthetic RFC 8446 ServerHello record with key_share extension (0x0033)
    # carrying named group 0x11ec (X25519MLKEM768)
    group_id = 0x11EC
    key_share_body = group_id.to_bytes(2, "big") + (4).to_bytes(2, "big") + b"\x01\x02\x03\x04"
    ext = (0x0033).to_bytes(2, "big") + len(key_share_body).to_bytes(2, "big") + key_share_body
    sh_body = (
        b"\x03\x03"  # legacy_version
        + b"\x00" * 32  # random
        + b"\x00"  # session_id_len = 0
        + b"\x13\x01"  # cipher_suite TLS_AES_128_GCM_SHA256
        + b"\x00"  # compression
        + len(ext).to_bytes(2, "big")
        + ext
    )
    hs = b"\x02" + len(sh_body).to_bytes(3, "big") + sh_body
    record = b"\x16\x03\x03" + len(hs).to_bytes(2, "big") + hs
    assert parse_tls13_server_hello_group(record) == "X25519MLKEM768"
    assert parse_tls13_server_hello_group(b"not-a-tls-record") is None


@settings(max_examples=110)
@given(
    seller=st.sampled_from(["mint", "pine"]),
    credits=st.integers(min_value=1, max_value=99),
    mode=st.sampled_from(["basic", "speakers"]),
    flip_index=st.integers(min_value=0, max_value=1024),
    flip_mask=st.integers(min_value=1, max_value=255),
)
def test_property_aead_roundtrip_and_single_byte_tamper(
    seller: str,
    credits: int,
    mode: str,
    flip_index: int,
    flip_mask: int,
) -> None:
    key = os.urandom(32)
    epoch = make_epoch()
    order_id = str(uuid4())
    offer_id = "M1" if seller == "mint" else "P1"
    hdr = _make_header(seller=seller, direction="order", epoch=epoch, order_id=order_id)
    body = make_order_body(offer_id=offer_id, credits=credits, mode=mode, cues=SAMPLE_CUES)

    env1 = seal_envelope(hdr, body, key)
    env2 = seal_envelope(hdr, body, key)
    # Independent random nonces differ
    assert env1["nonce"] != env2["nonce"]

    out_hdr, out_body = open_envelope(
        env1,
        key,
        expected_seller=seller,
        expected_direction="order",
        expected_epoch=epoch,
        expected_order_id=order_id,
    )
    assert out_hdr == hdr
    assert out_body == body

    # Flip one byte in ciphertext -> MUST fail authentication
    ct_bytes = bytearray(base64.b64decode(env1["ciphertext"]))
    idx = flip_index % len(ct_bytes)
    ct_bytes[idx] ^= flip_mask
    tampered = dict(env1)
    tampered["ciphertext"] = base64.b64encode(bytes(ct_bytes)).decode("ascii")
    with pytest.raises(WireError) as exc:
        open_envelope(
            tampered,
            key,
            expected_seller=seller,
            expected_direction="order",
            expected_epoch=epoch,
            expected_order_id=order_id,
        )
    assert exc.value.code == "auth_failed"


@settings(max_examples=100)
@given(
    raw_bytes=st.binary(min_size=1, max_size=256),
)
def test_property_strict_json_rejects_malformed_or_non_object(raw_bytes: bytes) -> None:
    try:
        parsed = strict_loads_json(raw_bytes)
    except WireError:
        return
    assert isinstance(parsed, dict)


def test_wire_schema_validation_negatives_and_cli_init(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from market.__main__ import run_cli
    from market.memory import MemoryAdapter
    from market.wire import (
        validate_envelope_header,
        validate_order_body,
        validate_receipt_body,
        validate_sealed_envelope_shape,
    )

    # CLI init succeeds once and fails closed on repeat
    paths = resolve_run_paths(run="cliinit", env={"APP_STATE_DIR": str(tmp_path / "st")})
    adapter = MemoryAdapter(paths)
    assert run_cli(["--json", "init"], adapter_factory=lambda _r: adapter) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "initialized"
    assert run_cli(["--json", "init"], adapter_factory=lambda _r: adapter) == 1
    assert json.loads(capsys.readouterr().out)["reason_code"] == "already_initialized"

    # Invalid role / missing crypto negatives
    with pytest.raises(WireError):
        load_role_keys(paths, "broker")
    with pytest.raises(WireError):
        build_server_ssl_context(paths, "buyer")
    with pytest.raises(WireError):
        build_client_ssl_context(paths, "buyer")
    empty_paths = resolve_run_paths(run="empty", env={"APP_STATE_DIR": str(tmp_path / "st2")})
    with pytest.raises(WireError):
        load_role_keys(empty_paths, "buyer")
    with pytest.raises(WireError):
        build_server_ssl_context(empty_paths, "mint")
    with pytest.raises(WireError):
        build_client_ssl_context(empty_paths, "mint")

    # Header negatives
    base_hdr = _make_header()
    for patch in (
        {"v": 2},
        {"v": True},
        {"buyer": "other"},
        {"seller": "unknown-seller"},
        {"epoch": "short"},
        {"order_id": "not-uuid"},
        {"order_id": "00000000-0000-1000-8000-000000000000"},
        {"direction": "sideways"},
        {"suite": "NONE"},
        {"extension": "urn:wrong"},
        {"extra": 1},
    ):
        cand = dict(base_hdr, **patch)
        with pytest.raises(WireError):
            validate_envelope_header(cand)

    # Order body negatives
    base_order = make_order_body(offer_id="P1", credits=4, mode="speakers", cues=SAMPLE_CUES)
    for patch in (
        {"offer_id": "X1"},
        {"revision": 2},
        {"credits": True},
        {"credits": 0},
        {"mode": "deluxe"},
        {"format": "srt"},
        {"cues": [SAMPLE_CUES[0]]},
        {"cues": [{"start_ms": 0, "end_ms": 1000, "speaker": "A"}, SAMPLE_CUES[1]]},
        {"cues": [{"start_ms": True, "end_ms": 1000, "speaker": "A", "text": "x"}, SAMPLE_CUES[1]]},
        {"cues": [{"start_ms": 2000, "end_ms": 1000, "speaker": "A", "text": "x"}, SAMPLE_CUES[1]]},
        {"cues": [{"start_ms": 0, "end_ms": 1000, "speaker": " ", "text": "x"}, SAMPLE_CUES[1]]},
        {"cues": [{"start_ms": 0, "end_ms": 1000, "speaker": "A", "text": ""}, SAMPLE_CUES[1]]},
        {"extra": 1},
    ):
        with pytest.raises(WireError):
            validate_order_body(dict(base_order, **patch))

    # Receipt body negatives
    oid = str(uuid4())
    base_rec = make_receipt_body(
        status="ok", order_id=oid, offer_id="P1", credits=4, mode="speakers", vtt=render_webvtt("speakers")
    )
    for patch in (
        {"status": "maybe"},
        {"order_id": "bad"},
        {"offer_id": "Z9"},
        {"revision": 9},
        {"credits": 100},
        {"mode": "bad"},
        {"format": "txt"},
        {"vtt": None},
        {"decline_code": "price_mismatch"},
        {"status": "declined", "vtt": None, "decline_code": "unknown_code"},
        {"extra": 1},
    ):
        with pytest.raises(WireError):
            validate_receipt_body(dict(base_rec, **patch))

    # Envelope shape, nonce, base64, key length, and RPC response negatives
    key = os.urandom(32)
    with pytest.raises(WireError):
        seal_envelope(base_hdr, base_order, b"short")
    with pytest.raises(WireError):
        seal_envelope(base_hdr, base_order, key, nonce=b"short")
    with pytest.raises(WireError):
        validate_sealed_envelope_shape({"header": base_hdr, "nonce": "!!!", "ciphertext": "AA=="})
    with pytest.raises(WireError):
        validate_sealed_envelope_shape(
            {"header": base_hdr, "nonce": base64.b64encode(b"1234").decode(), "ciphertext": base64.b64encode(b"0" * 20).decode()}
        )
    with pytest.raises(WireError):
        validate_sealed_envelope_shape(
            {"header": base_hdr, "nonce": base64.b64encode(b"0" * 12).decode(), "ciphertext": base64.b64encode(b"short").decode()}
        )

    rec_hdr = _make_header(seller="pine", direction="receipt", order_id=oid)
    rec_env = seal_envelope(rec_hdr, base_rec, key)
    resp = wrap_a2a_response(rec_env)
    for mut in (
        lambda d: d.pop("result"),
        lambda d: d.update({"jsonrpc": "1.0"}),
        lambda d: d["result"].update({"extra": 1}),
        lambda d: d["result"]["message"].update({"role": "ROLE_USER"}),
        lambda d: d["result"]["message"].update({"messageId": "bad"}),
        lambda d: d["result"]["message"].update({"parts": []}),
        lambda d: d["result"]["message"]["parts"][0].update({"extra": 1}),
    ):
        cand = json.loads(json.dumps(resp))
        mut(cand)
        with pytest.raises(WireError):
            unwrap_a2a_response(cand, expected_seller="pine", expected_order_id=oid)

    # Request structure negatives
    req = wrap_a2a_request(seal_envelope(base_hdr, base_order, key))
    for mut in (
        lambda d: d.pop("params"),
        lambda d: d.update({"method": "Other"}),
        lambda d: d["params"].update({"extra": 1}),
        lambda d: d["params"]["message"].update({"role": "ROLE_AGENT"}),
        lambda d: d["params"]["message"].update({"messageId": "bad"}),
        lambda d: d["params"]["message"]["parts"][0].update({"extra": 1}),
    ):
        cand = json.loads(json.dumps(req))
        mut(cand)
        with pytest.raises(WireError):
            unwrap_a2a_request(cand, expected_seller="pine")


def test_grocery_wire_bodies_strict_validation_and_raw_seller_rejection(tmp_path: Path) -> None:
    import asyncio
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    import aiohttp
    from market.peers import STATS_KEY, create_seller_app
    from market.wire import canonical_aad, validate_order_body, validate_receipt_body
    from tests.test_directory import _serve
    from tests.test_peers import _free_port_block

    oid = str(uuid4())
    valid_basket = {"week": 2, "items": ["spinach", "avocados"], "total": 16}
    order = make_order_body(offer_id="G3", mode="organic", basket=valid_basket)
    assert set(order) == {"offer_id", "revision", "mode", "format", "basket"}
    assert "credits" not in order

    # Week 5 and credits key raise in make_order_body (F5).
    with pytest.raises(WireError) as exc_w5:
        make_order_body(offer_id="G3", mode="organic", basket={"week": 5, "items": ["spinach"], "total": 10})
    assert exc_w5.value.code == "invalid_order_body"
    with pytest.raises(WireError) as exc_cr:
        make_order_body(offer_id="G3", mode="organic", credits=10, basket=valid_basket)
    assert exc_cr.value.code == "invalid_order_body"

    # Strict int, item ordering/uniqueness, bounds, and unknown-field checks (I11).
    for bad in (
        {**order, "credits": 10},
        {**order, "mode": "speakers"},
        {**order, "basket": {"week": 0, "items": ["spinach"], "total": 10}},
        {**order, "basket": {"week": 5, "items": ["spinach"], "total": 10}},
        {**order, "basket": {"week": True, "items": ["spinach"], "total": 10}},
        {**order, "basket": {"week": 2.0, "items": ["spinach"], "total": 10}},
        {**order, "basket": {"week": 2, "items": [], "total": 10}},
        {**order, "basket": {"week": 2, "items": ["avocados", "spinach"], "total": 16}},  # out of ITEMS order
        {**order, "basket": {"week": 2, "items": ["spinach", "spinach"], "total": 16}},  # duplicate
        {**order, "basket": {"week": 2, "items": ["mango"], "total": 10}},
        {**order, "basket": {"week": 2, "items": ["spinach"], "total": 55.0}},
        {**order, "basket": {"week": 2, "items": ["spinach"], "total": True}},
        {**order, "basket": {"week": 2, "items": ["spinach"], "total": "55"}},
        {**order, "basket": {"week": 2, "items": ["spinach"], "total": 0}},
        {**order, "basket": {"week": 2, "items": ["spinach"], "total": 100}},
        {**order, "basket": {"week": 2, "items": ["spinach"], "total": 10, "extra": 1}},
    ):
        with pytest.raises(WireError) as exc:
            validate_order_body(bad)
        assert exc.value.code == "invalid_order_body"

    # Valid ok and declined grocery receipts (no credits key).
    ok_basket = {"week": 2, "lines": [["spinach", 7], ["avocados", 6]], "delivery": 3, "total": 16}
    rec_ok = make_receipt_body(status="ok", order_id=oid, offer_id="G3", mode="organic", basket=ok_basket)
    assert set(rec_ok) == {"status", "order_id", "offer_id", "revision", "mode", "format", "basket", "decline_code"}
    assert "credits" not in rec_ok

    rec_dec = make_receipt_body(
        status="declined", order_id=oid, offer_id="G3", mode="organic", basket=None, decline_code="price_mismatch"
    )
    assert rec_dec["basket"] is None and "credits" not in rec_dec

    # Receipt negatives (I11, I14).
    for bad_rec in (
        {**rec_ok, "credits": 16},
        {**rec_ok, "decline_code": "price_mismatch"},
        {**rec_ok, "basket": None},
        {**rec_ok, "basket": {**ok_basket, "total": 15}},  # sum(lines)+delivery != total (I14)
        {**rec_ok, "basket": {**ok_basket, "lines": [["spinach", 21]], "delivery": 3, "total": 24}},  # price > 20
        {**rec_ok, "basket": {**ok_basket, "lines": [["spinach", 7.0]], "delivery": 3, "total": 10}},
        {**rec_ok, "basket": {**ok_basket, "lines": [["avocados", 6], ["spinach", 7]], "delivery": 3, "total": 16}},
        {**rec_ok, "basket": {**ok_basket, "lines": [["spinach", True]], "delivery": 3, "total": 4}},
        {**rec_ok, "basket": {**ok_basket, "lines": [], "delivery": 3, "total": 3}},
        {**rec_ok, "basket": {**ok_basket, "delivery": 0, "total": 13}},
        {**rec_dec, "basket": ok_basket},
        {**rec_dec, "decline_code": "unknown_code"},
    ):
        with pytest.raises(WireError) as exc:
            validate_receipt_body(bad_rec)
        assert exc.value.code == "invalid_receipt"

    # F5: raw sealed grocery body with week 5 or a credits key gets HTTP 400 invalid_order_body at seller,
    # counted in orders_rejected, never reaching seller pricing.
    paths = resolve_run_paths(run="grocwire", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths, grocery_seed="demo")
    port = _free_port_block(2)
    epoch = make_epoch()

    async def _raw_send() -> None:
        app = create_seller_app(paths, "greenleaf", broker_port=port, epoch=epoch)
        runner = await _serve(paths, app, "greenleaf", port + 1)
        keys = load_role_keys(paths, "buyer")["greenleaf"]
        ctx = build_client_ssl_context(paths, "greenleaf")
        try:
            async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ctx)) as session:
                for raw_body in (
                    {"offer_id": "G3", "revision": 1, "mode": "organic", "format": "grocery_basket",
                     "basket": {"week": 5, "items": ["spinach"], "total": 10}},
                    {"offer_id": "G3", "revision": 1, "mode": "organic", "format": "grocery_basket",
                     "credits": 10, "basket": {"week": 2, "items": ["spinach"], "total": 10}},
                ):
                    hdr = _make_header(seller="greenleaf", direction="order", epoch=epoch)
                    nonce = os.urandom(12)
                    pt = json.dumps(raw_body, sort_keys=True, separators=(",", ":")).encode("utf-8")
                    ct = AESGCM(keys["order"]).encrypt(nonce, pt, canonical_aad(hdr))
                    env = {
                        "header": hdr,
                        "nonce": base64.b64encode(nonce).decode("ascii"),
                        "ciphertext": base64.b64encode(ct).decode("ascii"),
                    }
                    async with session.post(
                        f"https://127.0.0.1:{port + 1}/a2a",
                        json=wrap_a2a_request(env),
                        headers={"A2A-Version": "1.0", "A2A-Extensions": EXTENSION_URI},
                    ) as resp:
                        assert resp.status == 400
                        data = await resp.json()
                        assert data["error"]["reason"] == "invalid_order_body"
            assert app[STATS_KEY]["orders_rejected"] == 2
            assert app[STATS_KEY]["orders_ok"] == 0
            assert app[STATS_KEY]["orders_declined"] == 0
        finally:
            await runner.cleanup()

    asyncio.run(_raw_send())
