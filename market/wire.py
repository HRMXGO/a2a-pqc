from __future__ import annotations

import base64
import binascii
import datetime as dt
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
from pathlib import Path
from typing import Any, Mapping, Sequence
from uuid import UUID, uuid4

from cryptography import x509
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from market.buyer import BUYER_ID, OFFER_KINDS, VALID_OFFER_IDS, VALID_SELLERS
from market.contract_review import MAX_CONTRACT_CHARS, ReviewError, validate_review
from market.contract_review import TIERS as REVIEW_TIERS
from market.groceries import ITEMS as GROCERY_ITEMS
from market.groceries import MAX_ITEM_PRICE, MIN_ITEM_PRICE, SEED_RE as GROCERY_SEED_RE, WEEKS as GROCERY_WEEKS
from market.memory import RunPaths

WIRE_VERSION = 1
EXTENSION_URI = "urn:harbor:caption-box:v1"
A2A_VERSION = "1.0"
SUITE_ID = "A256GCM"
MAX_WIRE_BYTES = 16 * 1024
MAX_EPOCH_ORDERS = 10_000
TLS_LEAF_ROLES = ("broker", *VALID_SELLERS)
TLS_LEAF_LIFETIME = dt.timedelta(hours=48)
# `serve` refuses to start when any leaf has less than this left (rotate with `init --rotate-tls`).
TLS_SERVE_MIN_REMAINING = dt.timedelta(hours=1)
_ROTATE_HINT = "Stop serve, run 'python -m market init --rotate-tls', then start serve again."

_EPOCH_RE = re.compile(r"^[0-9a-f]{32}$")
_DECLINE_CODES = frozenset(
    {
        "price_mismatch",
        "capability_unsupported",
        "invalid_terms",
        "duplicate_order",
        "epoch_capacity",
    }
)
_IANA_GROUPS: dict[int, str] = {
    0x0017: "secp256r1",
    0x0018: "secp384r1",
    0x0019: "secp521r1",
    0x001D: "X25519",
    0x001E: "X448",
    0x11EC: "X25519MLKEM768",
    0x11EB: "SecP256r1MLKEM768",
    0x11ED: "SecP384r1MLKEM1024",
}


class WireError(ValueError):
    """Fail-closed wire, cryptographic, or framing validation error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _is_strict_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def make_epoch() -> str:
    return os.urandom(16).hex()


def crypto_dir(paths: RunPaths) -> Path:
    return paths.run_dir / "crypto"


def _write_private_bytes(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    os.chmod(path, 0o600)


def _generate_self_signed_leaf(role: str, *, now: dt.datetime | None = None) -> tuple[bytes, bytes]:
    key = ec.generate_private_key(ec.SECP256R1())
    now = now or dt.datetime.now(dt.timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"caption-market-{role}")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + TLS_LEAF_LIFETIME)
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    return key_pem, cert_pem


def init_run_crypto(paths: RunPaths, *, grocery_seed: str | None = None) -> dict[str, Any]:
    seed = secrets.token_hex(8) if grocery_seed is None else grocery_seed
    if not isinstance(seed, str) or not GROCERY_SEED_RE.fullmatch(seed):
        raise WireError(
            "bad_request",
            "Grocery seed must be 'demo' or 16 lowercase hexadecimal characters.",
        )
    cdir = crypto_dir(paths)
    if cdir.exists():
        raise WireError(
            "already_initialized",
            f"Run '{paths.run}' already has provisioned crypto material.",
        )
    cdir.mkdir(mode=0o700, parents=True, exist_ok=False)
    os.chmod(cdir, 0o700)

    # Independent random 256-bit keys per seller and direction (broker receives none).
    raw_keys: dict[str, dict[str, str]] = {}
    for seller in VALID_SELLERS:
        raw_keys[seller] = {
            "order": base64.b64encode(os.urandom(32)).decode("ascii"),
            "receipt": base64.b64encode(os.urandom(32)).decode("ascii"),
        }

    _write_private_bytes(
        cdir / "buyer_keys.json",
        json.dumps({"v": WIRE_VERSION, "keys": raw_keys}, sort_keys=True).encode("utf-8"),
    )
    for seller in VALID_SELLERS:
        _write_private_bytes(
            cdir / f"{seller}_keys.json",
            json.dumps(
                {"v": WIRE_VERSION, "keys": {seller: raw_keys[seller]}},
                sort_keys=True,
            ).encode("utf-8"),
        )

    for role in TLS_LEAF_ROLES:
        key_pem, cert_pem = _generate_self_signed_leaf(role)
        _write_private_bytes(cdir / f"{role}.key.pem", key_pem)
        _write_private_bytes(cdir / f"{role}.cert.pem", cert_pem)

    manifest = {
        "v": WIRE_VERSION,
        "run": paths.run,
        "roles": list(TLS_LEAF_ROLES),
        "suite": SUITE_ID,
        "grocery_seed": seed,
    }
    _write_private_bytes(
        cdir / "crypto_manifest.json",
        (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    return {
        "status": "initialized",
        "run": paths.run,
        "roles": manifest["roles"],
        "grocery_seed": seed,
    }


def rotate_run_tls(paths: RunPaths) -> dict[str, Any]:
    """Replace only the TLS leaves (fresh key pair each); AEAD key bundles stay untouched.

    Every new key and certificate is staged with O_EXCL and mode 0600 before any live file
    changes; a failure while staging removes the staged files and leaves the old leaves in place.
    Each role keeps its own key: no CA, no shared signing key. Restart serve afterwards, because
    running peers hold the old pinned leaves in memory.
    """
    cdir = crypto_dir(paths)
    if not (cdir / "crypto_manifest.json").is_file():
        raise WireError(
            "not_initialized",
            f"Run '{paths.run}' has no completed crypto provisioning. Run 'python -m market init' first.",
        )
    staged: list[tuple[Path, Path]] = []
    try:
        for role in TLS_LEAF_ROLES:
            key_pem, cert_pem = _generate_self_signed_leaf(role)
            for suffix, data in ((".key.pem", key_pem), (".cert.pem", cert_pem)):
                tmp = cdir / f"{role}{suffix}.rotate"
                tmp.unlink(missing_ok=True)  # leftover from an interrupted rotation
                _write_private_bytes(tmp, data)
                staged.append((tmp, cdir / f"{role}{suffix}"))
    except BaseException:
        for tmp, _ in staged:
            tmp.unlink(missing_ok=True)
        raise
    for tmp, final in staged:
        os.replace(tmp, final)
    return {
        "status": "rotated",
        "run": paths.run,
        "roles": list(TLS_LEAF_ROLES),
        "not_valid_after": tls_leaf_not_valid_after(paths, "broker").isoformat(),
    }


def tls_leaf_not_valid_after(paths: RunPaths, role: str) -> dt.datetime:
    if role not in TLS_LEAF_ROLES:
        raise WireError("invalid_role", f"Unknown TLS role '{role}'.")
    cert_path = crypto_dir(paths) / f"{role}.cert.pem"
    if not cert_path.is_file():
        raise WireError("not_initialized", f"Missing TLS certificate for role '{role}'.")
    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    except ValueError as exc:
        raise WireError("invalid_certificate", f"TLS certificate for role '{role}' is unreadable.") from exc
    return cert.not_valid_after_utc


def _check_tls_leaf(paths: RunPaths, role: str, min_remaining: dt.timedelta) -> None:
    not_after = tls_leaf_not_valid_after(paths, role)
    now = dt.datetime.now(dt.timezone.utc)
    if not_after <= now:
        raise WireError(
            "tls_leaf_expired",
            f"TLS leaf for '{role}' expired at {not_after.isoformat()}. {_ROTATE_HINT}",
        )
    if not_after - now < min_remaining:
        raise WireError(
            "tls_leaf_expiring",
            f"TLS leaf for '{role}' expires at {not_after.isoformat()}. {_ROTATE_HINT}",
        )


def check_tls_leaves(paths: RunPaths, *, min_remaining: dt.timedelta = dt.timedelta(0)) -> None:
    for role in TLS_LEAF_ROLES:
        _check_tls_leaf(paths, role, min_remaining)


def load_role_keys(paths: RunPaths, role: str) -> dict[str, dict[str, bytes]]:
    if role != "buyer" and role not in VALID_SELLERS:
        raise WireError("invalid_role", f"Role '{role}' has no application keys.")
    key_file = crypto_dir(paths) / f"{role}_keys.json"
    if not key_file.is_file():
        raise WireError(
            "not_initialized",
            f"Run '{paths.run}' crypto keys are missing. Run 'python -m market init' first.",
        )
    data = strict_loads_json(key_file.read_bytes())
    if data.get("v") != WIRE_VERSION or not isinstance(data.get("keys"), dict):
        raise WireError("invalid_keys", "Provisioned key bundle has invalid format.")
    decoded: dict[str, dict[str, bytes]] = {}
    for seller, pair in data["keys"].items():
        if seller not in VALID_SELLERS or not isinstance(pair, dict):
            raise WireError("invalid_keys", "Unexpected seller entry in key bundle.")
        order_k = base64.b64decode(pair["order"], validate=True)
        receipt_k = base64.b64decode(pair["receipt"], validate=True)
        if len(order_k) != 32 or len(receipt_k) != 32:
            raise WireError("invalid_keys", "Application keys must be 256 bits.")
        decoded[seller] = {"order": order_k, "receipt": receipt_k}
    return decoded


def build_server_ssl_context(paths: RunPaths, role: str) -> ssl.SSLContext:
    if role not in TLS_LEAF_ROLES:
        raise WireError("invalid_role", f"Unknown TLS server role '{role}'.")
    cdir = crypto_dir(paths)
    cert_path = cdir / f"{role}.cert.pem"
    key_path = cdir / f"{role}.key.pem"
    if not cert_path.is_file() or not key_path.is_file():
        raise WireError("not_initialized", f"Missing TLS certificate for role '{role}'.")
    _check_tls_leaf(paths, role, dt.timedelta(0))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.maximum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    return ctx


def build_client_ssl_context(paths: RunPaths, peer_role: str) -> ssl.SSLContext:
    if peer_role not in TLS_LEAF_ROLES:
        raise WireError("invalid_role", f"Unknown TLS peer role '{peer_role}'.")
    cert_path = crypto_dir(paths) / f"{peer_role}.cert.pem"
    if not cert_path.is_file():
        raise WireError("not_initialized", f"Missing trust leaf for peer '{peer_role}'.")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.maximum_version = ssl.TLSVersion.TLSv1_3
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.check_hostname = True
    ctx.load_verify_locations(cafile=str(cert_path))
    return ctx


def parse_tls13_server_hello_group(data: bytes) -> str | None:
    """Parse RFC 8446 Section 4.2.8 ServerHello key_share named group ID."""
    pos = 0
    while pos + 5 <= len(data):
        rec_type = data[pos]
        rec_len = int.from_bytes(data[pos + 3 : pos + 5], "big")
        rec_end = pos + 5 + rec_len
        if rec_end > len(data):
            break
        if rec_type == 0x16 and rec_len >= 42:
            hs = data[pos + 5 : rec_end]
            if hs[0] == 0x02:  # ServerHello
                hs_len = int.from_bytes(hs[1:4], "big")
                body = hs[4 : 4 + hs_len]
                idx = 2 + 32  # legacy_version + random
                if idx < len(body):
                    sid_len = body[idx]
                    idx += 1 + sid_len + 2 + 1  # session_id + cipher_suite + compression
                    if idx + 2 <= len(body):
                        ext_total = int.from_bytes(body[idx : idx + 2], "big")
                        idx += 2
                        ext_end = min(len(body), idx + ext_total)
                        while idx + 4 <= ext_end:
                            ext_type = int.from_bytes(body[idx : idx + 2], "big")
                            ext_len = int.from_bytes(body[idx + 2 : idx + 4], "big")
                            idx += 4
                            if ext_type == 0x0033 and ext_len >= 2 and idx + 2 <= ext_end:
                                group_id = int.from_bytes(body[idx : idx + 2], "big")
                                return _IANA_GROUPS.get(group_id, f"0x{group_id:04x}")
                            idx += ext_len
        pos = rec_end
    return None


def probe_tls13_group_bio(
    host: str,
    port: int,
    ssl_ctx: ssl.SSLContext,
    *,
    timeout_s: float = 2.0,
) -> dict[str, Any]:
    """Perform a verified TLS 1.3 handshake via MemoryBIO to observe the ServerHello group."""
    in_bio = ssl.MemoryBIO()
    out_bio = ssl.MemoryBIO()
    ssl_obj = ssl_ctx.wrap_bio(in_bio, out_bio, server_hostname=host)
    observed_group: str | None = None
    with socket.create_connection((host, port), timeout=timeout_s) as sock:
        sock.settimeout(timeout_s)
        while True:
            try:
                ssl_obj.do_handshake()
                break
            except ssl.SSLWantReadError:
                pending = out_bio.read()
                if pending:
                    sock.sendall(pending)
                chunk = sock.recv(8192)
                if not chunk:
                    raise WireError("tls_probe_failed", "Peer closed during TLS handshake.")
                if observed_group is None:
                    observed_group = parse_tls13_server_hello_group(chunk)
                in_bio.write(chunk)
            except ssl.SSLWantWriteError:
                pending = out_bio.read()
                if pending:
                    sock.sendall(pending)
        pending = out_bio.read()
        if pending:
            sock.sendall(pending)
        version = ssl_obj.version() or "unknown"
        cipher = ssl_obj.cipher()
        cipher_name = cipher[0] if cipher else "unknown"
    return {
        "tls_version": version,
        "cipher": cipher_name,
        "group": observed_group or "Group unavailable",
        "group_available": observed_group is not None,
    }


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise WireError("duplicate_json_key", f"Duplicate JSON key '{k}' rejected.")
        out[k] = v
    return out


def strict_loads_json(raw: bytes | str, *, max_bytes: int = MAX_WIRE_BYTES) -> dict[str, Any]:
    if isinstance(raw, bytes):
        if len(raw) > max_bytes:
            raise WireError("payload_too_large", "Message exceeds maximum allowed byte length.")
        try:
            text = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise WireError("invalid_utf8", "Message is not valid UTF-8.") from exc
    elif isinstance(raw, str):
        if len(raw.encode("utf-8")) > max_bytes:
            raise WireError("payload_too_large", "Message exceeds maximum allowed byte length.")
        text = raw
    else:
        raise WireError("invalid_json", "Payload must be bytes or text.")
    try:
        parsed = json.loads(text, object_pairs_hook=_reject_duplicate_keys)
    except WireError:
        raise
    except json.JSONDecodeError as exc:
        raise WireError("invalid_json", "Payload is not valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise WireError("invalid_json", "Top-level JSON payload must be an object.")
    return parsed


def validate_envelope_header(header: Any) -> dict[str, Any]:
    expected_keys = {
        "v",
        "buyer",
        "seller",
        "epoch",
        "order_id",
        "direction",
        "suite",
        "extension",
    }
    if not isinstance(header, dict) or set(header.keys()) != expected_keys:
        raise WireError("invalid_header", "Envelope header has missing or unknown fields.")
    if not _is_strict_int(header["v"]) or header["v"] != WIRE_VERSION:
        raise WireError("invalid_header", "Unsupported wire version.")
    if header["buyer"] != BUYER_ID:
        raise WireError("invalid_header", "Unexpected buyer identity.")
    if header["seller"] not in VALID_SELLERS:
        raise WireError("invalid_header", "Unknown seller identity.")
    if not isinstance(header["epoch"], str) or not _EPOCH_RE.fullmatch(header["epoch"]):
        raise WireError("invalid_header", "Invalid peer epoch format.")
    try:
        parsed_uuid = UUID(str(header["order_id"]))
    except ValueError as exc:
        raise WireError("invalid_header", "Invalid order UUID.") from exc
    if parsed_uuid.version != 4 or str(parsed_uuid) != header["order_id"]:
        raise WireError("invalid_header", "Order ID must be a canonical lowercase UUIDv4.")
    if header["direction"] not in ("order", "receipt"):
        raise WireError("invalid_header", "Invalid envelope direction.")
    if header["suite"] != SUITE_ID:
        raise WireError("invalid_header", "Unsupported AEAD suite.")
    if header["extension"] != EXTENSION_URI:
        raise WireError("invalid_header", "Unsupported A2A extension URI.")
    return dict(header)


def canonical_aad(header: Mapping[str, Any]) -> bytes:
    validated = validate_envelope_header(dict(header))
    return json.dumps(
        validated,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("ascii")


# Each product has its own exact order and receipt shape; the offer ID fixes which one applies.
_KIND_MODES = {
    "webvtt": ("basic", "speakers"),
    "contract_review": tuple(REVIEW_TIERS),
    "grocery_basket": ("conventional", "organic"),
}
_ORDER_PAYLOAD = {
    "webvtt": "cues",
    "contract_review": "contract",
    "grocery_basket": "basket",
}
_RECEIPT_PAYLOAD = {
    "webvtt": "vtt",
    "contract_review": "review",
    "grocery_basket": "basket",
}
_PRICED_KINDS = ("webvtt", "contract_review")
_GROCERY_ITEM_INDEX = {name: idx for idx, name in enumerate(GROCERY_ITEMS)}


def _offer_kind(body: Any, code: str) -> str:
    offer_id = body.get("offer_id") if isinstance(body, dict) else None
    if not isinstance(offer_id, str) or offer_id not in VALID_OFFER_IDS:
        raise WireError(code, "Unknown offer_id.")
    return OFFER_KINDS[offer_id]


def make_order_body(
    *,
    offer_id: str,
    mode: str,
    credits: int | None = None,
    cues: Sequence[Mapping[str, Any]] | None = None,
    contract: str | None = None,
    basket: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "offer_id": offer_id,
        "revision": 1,
        "mode": mode,
    }
    kind = _offer_kind(body, "invalid_order_body")
    if kind in _PRICED_KINDS or credits is not None:
        body["credits"] = credits
    if kind == "contract_review":
        body.update(format="contract_review", contract=contract)
    elif kind == "grocery_basket":
        body.update(format="grocery_basket", basket=dict(basket) if isinstance(basket, Mapping) else basket)
    else:
        body.update(format="webvtt", cues=[dict(c) for c in cues or ()])
    return validate_order_body(body)


def _validate_grocery_order_basket(basket: Any) -> None:
    if not isinstance(basket, dict) or set(basket.keys()) != {"week", "items", "total"}:
        raise WireError("invalid_order_body", "Grocery basket has missing or unknown fields.")
    if not _is_strict_int(basket["week"]) or not (1 <= basket["week"] <= GROCERY_WEEKS):
        raise WireError("invalid_order_body", "Grocery basket week must be an integer 1..4.")
    if not _is_strict_int(basket["total"]) or not (1 <= basket["total"] <= 99):
        raise WireError("invalid_order_body", "Grocery basket total must be an integer 1..99.")
    items = basket["items"]
    if not isinstance(items, list) or not (1 <= len(items) <= len(GROCERY_ITEMS)):
        raise WireError("invalid_order_body", "Grocery basket must list 1 to 12 items.")
    prev = -1
    for item in items:
        if not isinstance(item, str) or item not in _GROCERY_ITEM_INDEX:
            raise WireError("invalid_order_body", "Unknown grocery item in basket.")
        idx = _GROCERY_ITEM_INDEX[item]
        if idx <= prev:
            raise WireError("invalid_order_body", "Grocery basket items must be unique and in canonical order.")
        prev = idx


def _validate_grocery_receipt_basket(basket: Any) -> None:
    if not isinstance(basket, dict) or set(basket.keys()) != {"week", "lines", "delivery", "total"}:
        raise WireError("invalid_receipt", "Grocery receipt basket has missing or unknown fields.")
    if not _is_strict_int(basket["week"]) or not (1 <= basket["week"] <= GROCERY_WEEKS):
        raise WireError("invalid_receipt", "Grocery receipt week must be an integer 1..4.")
    if not _is_strict_int(basket["delivery"]) or not (1 <= basket["delivery"] <= 99):
        raise WireError("invalid_receipt", "Grocery receipt delivery fee must be an integer 1..99.")
    if not _is_strict_int(basket["total"]) or not (1 <= basket["total"] <= 99):
        raise WireError("invalid_receipt", "Grocery receipt total must be an integer 1..99.")
    lines = basket["lines"]
    if not isinstance(lines, list) or not (1 <= len(lines) <= len(GROCERY_ITEMS)):
        raise WireError("invalid_receipt", "Grocery receipt must list 1 to 12 item lines.")
    prev = -1
    subtotal = 0
    for entry in lines:
        if not isinstance(entry, list) or len(entry) != 2:
            raise WireError("invalid_receipt", "Grocery receipt line must be [item, price].")
        item, price = entry
        if not isinstance(item, str) or item not in _GROCERY_ITEM_INDEX:
            raise WireError("invalid_receipt", "Unknown grocery item in receipt.")
        idx = _GROCERY_ITEM_INDEX[item]
        if idx <= prev:
            raise WireError("invalid_receipt", "Grocery receipt items must be unique and in canonical order.")
        if not _is_strict_int(price) or not (MIN_ITEM_PRICE <= price <= MAX_ITEM_PRICE):
            raise WireError("invalid_receipt", "Grocery receipt line price must be an integer 1..20.")
        prev = idx
        subtotal += price
    if subtotal + basket["delivery"] != basket["total"]:
        raise WireError("invalid_receipt", "Grocery receipt total does not equal lines plus delivery.")


def validate_order_body(body: Any) -> dict[str, Any]:
    kind = _offer_kind(body, "invalid_order_body")
    expected = {"offer_id", "revision", "mode", "format", _ORDER_PAYLOAD[kind]}
    if kind in _PRICED_KINDS:
        expected.add("credits")
    if set(body.keys()) != expected:
        raise WireError("invalid_order_body", "Order body has missing or unknown fields.")
    if not _is_strict_int(body["revision"]) or body["revision"] != 1:
        raise WireError("invalid_order_body", "Unsupported offer revision.")
    if kind in _PRICED_KINDS:
        if not _is_strict_int(body["credits"]) or not (1 <= body["credits"] <= 99):
            raise WireError("invalid_order_body", "Order credits must be an integer 1..99.")
    if body["mode"] not in _KIND_MODES[kind]:
        raise WireError("invalid_order_body", "Order mode is not offered for this product.")
    if body["format"] != kind:
        raise WireError("invalid_order_body", "Order format does not match the offer.")
    if kind == "grocery_basket":
        _validate_grocery_order_basket(body["basket"])
        return body
    if kind == "contract_review":
        contract = body["contract"]
        if not isinstance(contract, str) or not contract.strip() or len(contract) > MAX_CONTRACT_CHARS:
            raise WireError("invalid_order_body", "Contract text is empty or too long.")
        return body
    cues = body["cues"]
    if not isinstance(cues, list) or len(cues) != 2:
        raise WireError("invalid_order_body", "Order must contain exactly two sample cues.")
    prev_end = -1
    for cue in cues:
        if not isinstance(cue, dict) or set(cue.keys()) != {"start_ms", "end_ms", "speaker", "text"}:
            raise WireError("invalid_order_body", "Cue entry has invalid fields.")
        if not _is_strict_int(cue["start_ms"]) or not _is_strict_int(cue["end_ms"]):
            raise WireError("invalid_order_body", "Cue timestamps must be integers.")
        if cue["start_ms"] < 0 or cue["start_ms"] >= cue["end_ms"] or cue["start_ms"] < prev_end:
            raise WireError("invalid_order_body", "Cue timestamps are invalid or out of order.")
        if not isinstance(cue["speaker"], str) or not cue["speaker"].strip():
            raise WireError("invalid_order_body", "Cue speaker must be non-empty text.")
        if not isinstance(cue["text"], str) or not cue["text"].strip():
            raise WireError("invalid_order_body", "Cue text must be non-empty text.")
        prev_end = cue["end_ms"]
    return body


def make_receipt_body(
    *,
    status: str,
    order_id: str,
    offer_id: str,
    mode: str,
    credits: int | None = None,
    vtt: str | None = None,
    review: dict[str, Any] | None = None,
    basket: Mapping[str, Any] | None = None,
    decline_code: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "status": status,
        "order_id": order_id,
        "offer_id": offer_id,
        "revision": 1,
        "mode": mode,
        "decline_code": decline_code,
    }
    kind = _offer_kind(body, "invalid_receipt")
    if kind in _PRICED_KINDS or credits is not None:
        body["credits"] = credits
    if kind == "contract_review":
        payload_val: Any = review
    elif kind == "grocery_basket":
        payload_val = dict(basket) if isinstance(basket, Mapping) else basket
    else:
        payload_val = vtt
    body.update({"format": kind, _RECEIPT_PAYLOAD[kind]: payload_val})
    return validate_receipt_body(body)


def validate_receipt_body(body: Any) -> dict[str, Any]:
    kind = _offer_kind(body, "invalid_receipt")
    payload = _RECEIPT_PAYLOAD[kind]
    expected = {
        "status",
        "order_id",
        "offer_id",
        "revision",
        "mode",
        "format",
        payload,
        "decline_code",
    }
    if kind in _PRICED_KINDS:
        expected.add("credits")
    if set(body.keys()) != expected:
        raise WireError("invalid_receipt", "Receipt body has missing or unknown fields.")
    if body["status"] not in ("ok", "declined"):
        raise WireError("invalid_receipt", "Receipt status must be 'ok' or 'declined'.")
    try:
        UUID(str(body["order_id"]))
    except ValueError as exc:
        raise WireError("invalid_receipt", "Invalid order_id in receipt.") from exc
    if body["offer_id"] not in VALID_OFFER_IDS:
        raise WireError("invalid_receipt", "Invalid offer_id in receipt.")
    if not _is_strict_int(body["revision"]) or body["revision"] != 1:
        raise WireError("invalid_receipt", "Invalid revision in receipt.")
    if kind in _PRICED_KINDS:
        if not _is_strict_int(body["credits"]) or not (1 <= body["credits"] <= 99):
            raise WireError("invalid_receipt", "Invalid credits in receipt.")
    if body["mode"] not in _KIND_MODES[kind]:
        raise WireError("invalid_receipt", "Invalid mode in receipt.")
    if body["format"] != kind:
        raise WireError("invalid_receipt", "Invalid format in receipt.")
    if kind == "grocery_basket":
        if body["status"] == "declined":
            if body["basket"] is not None or body["decline_code"] not in _DECLINE_CODES:
                raise WireError(
                    "invalid_receipt",
                    "Declined grocery receipt must include a valid decline_code and no basket.",
                )
            return body
        if body["decline_code"] is not None:
            raise WireError("invalid_receipt", "Approved receipt must have no decline_code.")
        _validate_grocery_receipt_basket(body["basket"])
        return body
    if kind == "contract_review":
        if body["status"] == "declined":
            if body["review"] is not None or body["decline_code"] not in _DECLINE_CODES:
                raise WireError("invalid_receipt", "Declined receipt must include a valid decline_code and no review.")
            return body
        if body["decline_code"] is not None:
            raise WireError("invalid_receipt", "Approved receipt must have no decline_code.")
        try:
            validate_review(body["review"])
        except ReviewError as exc:
            raise WireError("invalid_receipt", f"Delivered review is invalid: {exc}") from exc
        if body["review"]["tier"] != body["mode"]:
            raise WireError("invalid_receipt", "Delivered review tier does not match the order.")
        return body
    if body["status"] == "ok":
        if not isinstance(body["vtt"], str) or not body["vtt"].strip() or body["decline_code"] is not None:
            raise WireError("invalid_receipt", "Approved receipt must include VTT and no decline_code.")
    else:
        if body["vtt"] is not None or body["decline_code"] not in _DECLINE_CODES:
            raise WireError("invalid_receipt", "Declined receipt must include a valid decline_code and no VTT.")
    return body


def _strict_b64decode(raw: Any) -> bytes:
    if not isinstance(raw, str) or not raw:
        raise WireError("invalid_base64", "Expected non-empty base64 string.")
    try:
        return base64.b64decode(raw.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError) as exc:
        raise WireError("invalid_base64", "Invalid base64 encoding.") from exc


def seal_envelope(
    header: Mapping[str, Any],
    body: Mapping[str, Any],
    key: bytes,
    *,
    nonce: bytes | None = None,
) -> dict[str, Any]:
    if not isinstance(key, bytes) or len(key) != 32:
        raise WireError("invalid_key", "AES-256-GCM requires a 32-byte key.")
    validated_header = validate_envelope_header(dict(header))
    if validated_header["direction"] == "order":
        validated_body = validate_order_body(dict(body))
    else:
        validated_body = validate_receipt_body(dict(body))
    nonce_bytes = os.urandom(12) if nonce is None else nonce
    if not isinstance(nonce_bytes, bytes) or len(nonce_bytes) != 12:
        raise WireError("invalid_nonce", "AES-GCM nonce must be 12 bytes.")
    aad = canonical_aad(validated_header)
    plaintext = json.dumps(validated_body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce_bytes, plaintext, aad)
    return {
        "header": validated_header,
        "nonce": base64.b64encode(nonce_bytes).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }


def validate_sealed_envelope_shape(envelope: Any) -> tuple[dict[str, Any], bytes, bytes]:
    if not isinstance(envelope, dict) or set(envelope.keys()) != {"header", "nonce", "ciphertext"}:
        raise WireError("invalid_envelope", "Sealed envelope has missing or extra keys.")
    header = validate_envelope_header(envelope["header"])
    nonce_bytes = _strict_b64decode(envelope["nonce"])
    if len(nonce_bytes) != 12:
        raise WireError("invalid_nonce", "Nonce must decode to 12 bytes.")
    ct_bytes = _strict_b64decode(envelope["ciphertext"])
    if len(ct_bytes) < 16 or len(ct_bytes) > MAX_WIRE_BYTES:
        raise WireError("invalid_ciphertext", "Ciphertext length is out of bounds.")
    return header, nonce_bytes, ct_bytes


def open_envelope(
    envelope: Any,
    key: bytes,
    *,
    expected_seller: str,
    expected_direction: str,
    expected_epoch: str,
    expected_order_id: str | None = None,
    seen_nonces: set[bytes] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(key, bytes) or len(key) != 32:
        raise WireError("invalid_key", "AES-256-GCM requires a 32-byte key.")
    header, nonce_bytes, ct_bytes = validate_sealed_envelope_shape(envelope)
    if header["seller"] != expected_seller:
        raise WireError("seller_mismatch", "Envelope seller does not match expected peer.")
    if header["direction"] != expected_direction:
        raise WireError("direction_mismatch", "Envelope direction does not match expected flow.")
    if header["epoch"] != expected_epoch:
        raise WireError("epoch_mismatch", "Envelope epoch does not match active peer epoch.")
    if expected_order_id is not None and header["order_id"] != expected_order_id:
        raise WireError("order_mismatch", "Envelope order_id does not match outstanding order.")
    if seen_nonces is not None and nonce_bytes in seen_nonces:
        raise WireError("replayed_nonce", "Duplicate nonce detected within active epoch.")

    aad = canonical_aad(header)
    try:
        plaintext = AESGCM(key).decrypt(nonce_bytes, ct_bytes, aad)
    except InvalidTag as exc:
        raise WireError("auth_failed", "Authenticated decryption failed.") from exc

    if seen_nonces is not None:
        seen_nonces.add(nonce_bytes)

    body = strict_loads_json(plaintext)
    if expected_direction == "order":
        validated_body = validate_order_body(body)
    else:
        validated_body = validate_receipt_body(body)
        if validated_body["order_id"] != header["order_id"]:
            raise WireError("order_mismatch", "Receipt body order_id disagrees with header.")
    return header, validated_body


def ciphertext_preview(envelope: Mapping[str, Any]) -> dict[str, Any]:
    header, nonce_bytes, ct_bytes = validate_sealed_envelope_shape(dict(envelope))
    ct_b64 = str(envelope["ciphertext"])
    prefix = ct_b64[:24] + ("..." if len(ct_b64) > 24 else "")
    return {
        "suite": header["suite"],
        "prefix_b64": prefix,
        "ciphertext_bytes": len(ct_bytes),
        "nonce_bytes": len(nonce_bytes),
        "order_id": header["order_id"],
    }


def wrap_a2a_request(envelope: Mapping[str, Any]) -> dict[str, Any]:
    header, _, _ = validate_sealed_envelope_shape(dict(envelope))
    return {
        "jsonrpc": "2.0",
        "id": header["order_id"],
        "method": "SendMessage",
        "params": {
            "message": {
                "messageId": str(uuid4()),
                "role": "ROLE_USER",
                "extensions": [EXTENSION_URI],
                "parts": [{"data": dict(envelope)}],
            }
        },
    }


def unwrap_a2a_request(payload: Any, *, expected_seller: str) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(payload, dict) or set(payload.keys()) != {"jsonrpc", "id", "method", "params"}:
        raise WireError("invalid_rpc", "A2A JSON-RPC request has invalid top-level fields.")
    if payload["jsonrpc"] != "2.0" or payload["method"] != "SendMessage":
        raise WireError("invalid_rpc", "Unsupported JSON-RPC version or method.")
    params = payload["params"]
    if not isinstance(params, dict) or set(params.keys()) != {"message"}:
        raise WireError("invalid_rpc", "A2A params must contain only 'message'.")
    msg = params["message"]
    if not isinstance(msg, dict) or set(msg.keys()) != {"messageId", "role", "extensions", "parts"}:
        raise WireError("invalid_rpc", "A2A message has invalid fields.")
    if msg["role"] != "ROLE_USER" or msg["extensions"] != [EXTENSION_URI]:
        raise WireError("invalid_rpc", "A2A request message role or extensions mismatch.")
    try:
        UUID(str(msg["messageId"]))
    except ValueError as exc:
        raise WireError("invalid_rpc", "Invalid A2A messageId.") from exc
    parts = msg["parts"]
    if not isinstance(parts, list) or len(parts) != 1:
        raise WireError("invalid_rpc", "A2A message must carry exactly one part.")
    part = parts[0]
    if not isinstance(part, dict) or set(part.keys()) != {"data"}:
        raise WireError("invalid_rpc", "A2A part must contain only 'data'.")
    envelope = part["data"]
    header, _, _ = validate_sealed_envelope_shape(envelope)
    if header["direction"] != "order" or header["seller"] != expected_seller:
        raise WireError("invalid_rpc", "A2A request envelope direction or seller mismatch.")
    if payload["id"] != header["order_id"]:
        raise WireError("invalid_rpc", "JSON-RPC id must equal envelope order_id.")
    return envelope, {"rpc_id": payload["id"], "message_id": msg["messageId"], "header": header}


def wrap_a2a_response(envelope: Mapping[str, Any]) -> dict[str, Any]:
    header, _, _ = validate_sealed_envelope_shape(dict(envelope))
    return {
        "jsonrpc": "2.0",
        "id": header["order_id"],
        "result": {
            "message": {
                "messageId": str(uuid4()),
                "role": "ROLE_AGENT",
                "extensions": [EXTENSION_URI],
                "parts": [{"data": dict(envelope)}],
            }
        },
    }


def unwrap_a2a_response(
    payload: Any,
    *,
    expected_seller: str,
    expected_order_id: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if not isinstance(payload, dict) or set(payload.keys()) != {"jsonrpc", "id", "result"}:
        raise WireError("invalid_rpc", "A2A JSON-RPC response has invalid top-level fields.")
    if payload["jsonrpc"] != "2.0" or payload["id"] != expected_order_id:
        raise WireError("invalid_rpc", "A2A response JSON-RPC id mismatch.")
    result = payload["result"]
    if not isinstance(result, dict) or set(result.keys()) != {"message"}:
        raise WireError("invalid_rpc", "A2A result must contain only 'message'.")
    msg = result["message"]
    if not isinstance(msg, dict) or set(msg.keys()) != {"messageId", "role", "extensions", "parts"}:
        raise WireError("invalid_rpc", "A2A response message has invalid fields.")
    if msg["role"] != "ROLE_AGENT" or msg["extensions"] != [EXTENSION_URI]:
        raise WireError("invalid_rpc", "A2A response role or extensions mismatch.")
    try:
        UUID(str(msg["messageId"]))
    except ValueError as exc:
        raise WireError("invalid_rpc", "Invalid A2A response messageId.") from exc
    parts = msg["parts"]
    if not isinstance(parts, list) or len(parts) != 1:
        raise WireError("invalid_rpc", "A2A response must carry exactly one part.")
    part = parts[0]
    if not isinstance(part, dict) or set(part.keys()) != {"data"}:
        raise WireError("invalid_rpc", "A2A response part must contain only 'data'.")
    envelope = part["data"]
    header, _, _ = validate_sealed_envelope_shape(envelope)
    if header["direction"] != "receipt" or header["seller"] != expected_seller:
        raise WireError("invalid_rpc", "A2A response envelope direction or seller mismatch.")
    if header["order_id"] != expected_order_id:
        raise WireError("invalid_rpc", "A2A response order_id mismatch.")
    return envelope, {"rpc_id": payload["id"], "message_id": msg["messageId"], "header": header}
