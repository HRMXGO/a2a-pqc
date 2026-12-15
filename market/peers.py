from __future__ import annotations

import asyncio
import json
import os
import signal
import ssl
import subprocess  # nosec B404
import sys
import time
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

import aiohttp
from aiohttp import web

from market.buyer import SAMPLE_CUES, EvidenceError, render_webvtt, validate_webvtt
from market.memory import (
    READ_TIMEOUT_S,
    WRITE_TIMEOUT_S,
    RunPaths,
    read_cutoff_flag,
    write_cutoff_flag,
)
from market.wire import (
    A2A_VERSION,
    EXTENSION_URI,
    MAX_EPOCH_ORDERS,
    MAX_WIRE_BYTES,
    SUITE_ID,
    WIRE_VERSION,
    WireError,
    build_client_ssl_context,
    build_server_ssl_context,
    ciphertext_preview,
    load_role_keys,
    make_epoch,
    make_order_body,
    make_receipt_body,
    open_envelope,
    probe_tls13_group_bio,
    seal_envelope,
    strict_loads_json,
    unwrap_a2a_request,
    unwrap_a2a_response,
    wrap_a2a_request,
    wrap_a2a_response,
)

DEFAULT_BASE_PORT = 9443
SELLER_POLICIES: dict[str, dict[str, Any]] = {
    "mint": {
        "name": "Mint Captions",
        "offer_id": "M1",
        "credits": 2,
        "supported_modes": ("basic",),
        "description": "Fast basic WebVTT captions without speaker names.",
    },
    "pine": {
        "name": "Pine Captions",
        "offer_id": "P1",
        "credits": 4,
        "supported_modes": ("basic", "speakers"),
        "description": "Workshop WebVTT captions with speaker labels.",
    },
}


SELLER_ID_KEY: web.AppKey[str] = web.AppKey("seller_id", str)
EPOCH_KEY: web.AppKey[str] = web.AppKey("epoch", str)
STATS_KEY: web.AppKey[dict[str, int]] = web.AppKey("stats", dict)
TELEMETRY_KEY: web.AppKey[dict[str, Any]] = web.AppKey("telemetry", dict)


def _safe_error_json(code: str, message: str, status: int = 400) -> web.Response:
    return web.json_response(
        {"jsonrpc": "2.0", "error": {"code": status, "reason": code, "message": message}},
        status=status,
    )


def _check_a2a_headers(request: web.Request) -> None:
    if request.headers.get("A2A-Version") != A2A_VERSION:
        raise WireError("invalid_headers", "Missing or unsupported A2A-Version header.")
    ext_hdr = request.headers.get("A2A-Extensions", "")
    if EXTENSION_URI not in [item.strip() for item in ext_hdr.split(",")]:
        raise WireError("invalid_headers", "Missing required A2A-Extensions URI.")


async def _read_bounded_body(request: web.Request, max_bytes: int = MAX_WIRE_BYTES) -> bytes:
    if request.content_length is not None and request.content_length > max_bytes:
        raise WireError("payload_too_large", "Request body exceeds maximum size.")
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.content.iter_chunked(4096):
        total += len(chunk)
        if total > max_bytes:
            raise WireError("payload_too_large", "Request body exceeds maximum size.")
        chunks.append(chunk)
    return b"".join(chunks)


def _server_tls_version(request: web.Request) -> str:
    transport = request.transport
    if transport is not None:
        ssl_obj = transport.get_extra_info("ssl_object")
        if ssl_obj is not None:
            return str(ssl_obj.version() or "unknown")
    return "unknown"


def _extract_live_tls_version(
    resp: aiohttp.ClientResponse,
    ssl_ctx: ssl.SSLContext,
) -> str:
    conn = resp.connection
    if conn is not None and conn.transport is not None:
        ssl_obj = conn.transport.get_extra_info("ssl_object")
        if ssl_obj is not None:
            return str(ssl_obj.version() or "unknown")
    peer_hdr = resp.headers.get("X-Peer-TLS")
    if peer_hdr:
        return peer_hdr
    if (
        resp.url.scheme == "https"
        and ssl_ctx.minimum_version == ssl.TLSVersion.TLSv1_3
        and ssl_ctx.maximum_version == ssl.TLSVersion.TLSv1_3
    ):
        return "TLSv1.3"
    return "unknown"


def create_seller_app(
    paths: RunPaths,
    seller_id: str,
    *,
    broker_port: int,
    epoch: str | None = None,
) -> web.Application:
    if seller_id not in SELLER_POLICIES:
        raise WireError("invalid_role", f"Unknown seller role '{seller_id}'.")
    policy = SELLER_POLICIES[seller_id]
    role_keys = load_role_keys(paths, seller_id)[seller_id]
    active_epoch = epoch or make_epoch()
    seen_orders: set[str] = set()
    seen_nonces: set[bytes] = set()
    stats = {"orders_ok": 0, "orders_declined": 0, "orders_rejected": 0}

    app = web.Application(client_max_size=MAX_WIRE_BYTES + 1024)
    app[SELLER_ID_KEY] = seller_id
    app[EPOCH_KEY] = active_epoch
    app[STATS_KEY] = stats

    async def handle_health(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": "ok",
                "role": seller_id,
                "epoch": active_epoch,
                "pid": os.getpid(),
                "stats": dict(stats),
            }
        )

    async def handle_agent_card(request: web.Request) -> web.Response:
        card = {
            "name": policy["name"],
            "description": policy["description"],
            "version": "1.0.0",
            "supportedInterfaces": [
                {
                    "url": f"https://127.0.0.1:{broker_port}/agents/{seller_id}/a2a",
                    "protocolBinding": "JSONRPC",
                    "protocolVersion": A2A_VERSION,
                }
            ],
            "defaultInputModes": ["application/json"],
            "defaultOutputModes": ["application/json"],
            "skills": [
                {
                    "id": f"captions-{seller_id}",
                    "name": policy["name"],
                    "description": policy["description"],
                    "tags": ["webvtt", *policy["supported_modes"]],
                }
            ],
            "capabilities": {
                "extensions": [
                    {
                        "uri": EXTENSION_URI,
                        "required": True,
                        "params": {"epoch": active_epoch, "seller": seller_id},
                    }
                ]
            },
        }
        return web.json_response(card, headers={"X-Peer-TLS": _server_tls_version(request)})

    async def handle_a2a(request: web.Request) -> web.Response:
        try:
            _check_a2a_headers(request)
            raw = await _read_bounded_body(request)
            payload = strict_loads_json(raw)
            envelope, _meta = unwrap_a2a_request(payload, expected_seller=seller_id)
            header, order = open_envelope(
                envelope,
                role_keys["order"],
                expected_seller=seller_id,
                expected_direction="order",
                expected_epoch=active_epoch,
                seen_nonces=seen_nonces,
            )
        except WireError as exc:
            stats["orders_rejected"] += 1
            return _safe_error_json(exc.code, exc.message, status=400)

        # Atomic replay & capacity check (no await between check and insert).
        order_id = header["order_id"]
        decline_code: str | None = None
        if order_id in seen_orders:
            decline_code = "duplicate_order"
        elif len(seen_orders) >= MAX_EPOCH_ORDERS:
            decline_code = "epoch_capacity"
        else:
            seen_orders.add(order_id)
            if order["offer_id"] != policy["offer_id"] or order["revision"] != 1:
                decline_code = "invalid_terms"
            elif order["credits"] != policy["credits"]:
                decline_code = "price_mismatch"
            elif order["mode"] not in policy["supported_modes"]:
                decline_code = "capability_unsupported"
            elif tuple(order["cues"]) != SAMPLE_CUES:
                decline_code = "invalid_terms"

        if decline_code is not None:
            stats["orders_declined"] += 1
            receipt_body = make_receipt_body(
                status="declined",
                order_id=order_id,
                offer_id=order["offer_id"],
                credits=order["credits"],
                mode=order["mode"],
                decline_code=decline_code,
            )
        else:
            stats["orders_ok"] += 1
            vtt = render_webvtt(order["mode"], order["cues"])
            receipt_body = make_receipt_body(
                status="ok",
                order_id=order_id,
                offer_id=order["offer_id"],
                credits=order["credits"],
                mode=order["mode"],
                vtt=vtt,
            )

        receipt_header = {
            "v": WIRE_VERSION,
            "buyer": header["buyer"],
            "seller": seller_id,
            "epoch": active_epoch,
            "order_id": order_id,
            "direction": "receipt",
            "suite": SUITE_ID,
            "extension": EXTENSION_URI,
        }
        sealed_receipt = seal_envelope(receipt_header, receipt_body, role_keys["receipt"])
        return web.json_response(
            wrap_a2a_response(sealed_receipt),
            headers={"X-Peer-TLS": _server_tls_version(request)},
        )

    app.router.add_get("/health", handle_health)
    app.router.add_get("/.well-known/agent-card.json", handle_agent_card)
    app.router.add_post("/a2a", handle_a2a)
    return app


def create_broker_app(
    paths: RunPaths,
    *,
    seller_ports: Mapping[str, int],
) -> web.Application:
    """Keyless TLS-terminating relay. Holds zero application keys."""
    app = web.Application(client_max_size=MAX_WIRE_BYTES + 1024)
    ports = {"mint": int(seller_ports["mint"]), "pine": int(seller_ports["pine"])}
    sessions: dict[str, aiohttp.ClientSession] = {}
    client_ctxs: dict[str, ssl.SSLContext] = {}
    hop2_groups: dict[str, str] = {"mint": "Group unavailable", "pine": "Group unavailable"}
    telemetry: dict[str, Any] = {
        "request_count": 0,
        "seller_hits": {"mint": 0, "pine": 0},
        "last_order_preview": None,
        "last_receipt_preview": None,
        "has_application_keys": False,
    }
    app[TELEMETRY_KEY] = telemetry

    async def on_startup(_app: web.Application) -> None:
        timeout = aiohttp.ClientTimeout(total=5.0)
        for sid in ("mint", "pine"):
            ctx = build_client_ssl_context(paths, sid)
            client_ctxs[sid] = ctx
            conn = aiohttp.TCPConnector(ssl=ctx, limit=8)
            sessions[sid] = aiohttp.ClientSession(connector=conn, timeout=timeout, trust_env=False)
            try:
                probe = await asyncio.to_thread(probe_tls13_group_bio, "127.0.0.1", ports[sid], ctx)
                hop2_groups[sid] = str(probe.get("group", "Group unavailable"))
            except Exception:
                hop2_groups[sid] = "Group unavailable"

    async def on_cleanup(_app: web.Application) -> None:
        for sess in sessions.values():
            await sess.close()
        sessions.clear()

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    async def handle_health(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": "ok",
                "role": "broker",
                "pid": os.getpid(),
                "telemetry": {
                    "request_count": telemetry["request_count"],
                    "seller_hits": dict(telemetry["seller_hits"]),
                    "has_application_keys": False,
                },
            }
        )

    async def handle_card(request: web.Request) -> web.Response:
        sid = request.match_info["seller_id"]
        if sid not in ports:
            return _safe_error_json("unknown_seller", "Unknown seller route.", status=404)
        telemetry["request_count"] += 1
        telemetry["seller_hits"][sid] += 1
        url = f"https://127.0.0.1:{ports[sid]}/.well-known/agent-card.json"
        try:
            async with sessions[sid].get(url, allow_redirects=False) as resp:
                tls_ver = _extract_live_tls_version(resp, client_ctxs[sid])
                raw = await resp.read()
                if resp.status != 200:
                    return _safe_error_json("peer_error", "Seller card unavailable.", status=502)
                card = strict_loads_json(raw)
                if tls_ver != "TLSv1.3":
                    return _safe_error_json("tls_error", "Seller did not negotiate TLS 1.3.", status=502)
                return web.json_response(card, headers={"X-Peer-TLS": _server_tls_version(request)})
        except (aiohttp.ClientError, TimeoutError, WireError):
            return _safe_error_json("peer_error", "Could not reach seller card endpoint.", status=502)

    async def handle_forward_a2a(request: web.Request) -> web.Response:
        sid = request.match_info["seller_id"]
        if sid not in ports:
            return _safe_error_json("unknown_seller", "Unknown seller route.", status=404)
        t0 = time.perf_counter()
        try:
            _check_a2a_headers(request)
            raw = await _read_bounded_body(request)
            payload = strict_loads_json(raw)
            req_env, req_meta = unwrap_a2a_request(payload, expected_seller=sid)
            req_preview = ciphertext_preview(req_env)
        except WireError as exc:
            return _safe_error_json(exc.code, exc.message, status=400)

        telemetry["request_count"] += 1
        telemetry["seller_hits"][sid] += 1
        telemetry["last_order_preview"] = req_preview

        url = f"https://127.0.0.1:{ports[sid]}/a2a"
        fwd_headers = {
            "Content-Type": "application/json",
            "A2A-Version": A2A_VERSION,
            "A2A-Extensions": EXTENSION_URI,
        }
        try:
            async with sessions[sid].post(
                url, data=raw, headers=fwd_headers, allow_redirects=False
            ) as resp:
                hop2_tls = _extract_live_tls_version(resp, client_ctxs[sid])
                resp_raw = await resp.read()
                if len(resp_raw) > MAX_WIRE_BYTES:
                    return _safe_error_json("payload_too_large", "Seller response oversized.", status=502)
                if hop2_tls != "TLSv1.3":
                    return _safe_error_json("tls_error", "Hop-2 TLS version check failed.", status=502)
                if resp.status != 200:
                    return _safe_error_json("peer_error", "Seller rejected the request.", status=502)
                resp_payload = strict_loads_json(resp_raw)
                resp_env, _ = unwrap_a2a_response(
                    resp_payload,
                    expected_seller=sid,
                    expected_order_id=req_meta["rpc_id"],
                )
                resp_preview = ciphertext_preview(resp_env)
        except (aiohttp.ClientError, TimeoutError, WireError):
            return _safe_error_json("peer_error", "Relay failed to obtain a valid seller receipt.", status=502)

        telemetry["last_receipt_preview"] = resp_preview
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        diag_headers = {
            "X-Peer-TLS": _server_tls_version(request),
            "X-Relay-Hop2-TLS": hop2_tls,
            "X-Relay-Hop2-Group": hop2_groups.get(sid, "Group unavailable"),
            "X-Relay-Order-Ciphertext-Prefix": req_preview["prefix_b64"],
            "X-Relay-Order-Ciphertext-Bytes": str(req_preview["ciphertext_bytes"]),
            "X-Relay-Receipt-Ciphertext-Prefix": resp_preview["prefix_b64"],
            "X-Relay-Receipt-Ciphertext-Bytes": str(resp_preview["ciphertext_bytes"]),
            "X-Relay-Elapsed-Ms": str(elapsed_ms),
        }
        return web.Response(
            body=resp_raw,
            status=200,
            content_type="application/json",
            headers=diag_headers,
        )

    app.router.add_get("/health", handle_health)
    app.router.add_get("/agents/{seller_id}/.well-known/agent-card.json", handle_card)
    app.router.add_post("/agents/{seller_id}/a2a", handle_forward_a2a)
    return app


GROUP_SOURCE = "handshake_probe"


def connection_badge(hop1_tls: str, hop1_group: str, hop2_tls: str, hop2_group: str) -> dict[str, str]:
    """Build the order's Connection badge.

    TLS versions come from the connections that carried this order. Each hop's key-exchange
    group comes from a separate verified handshake with the same SSLContext (hop 1 once per
    client, hop 2 once at broker startup), so the badge labels it as probe evidence rather
    than claiming it was observed on the order's own connection.
    """
    return {
        "hop1_tls": hop1_tls,
        "hop1_group": hop1_group,
        "hop2_tls": hop2_tls,
        "hop2_group": hop2_group,
        "group_source": GROUP_SOURCE,
        "label": f"{hop1_tls} -> {hop2_tls} (handshake probe groups: {hop1_group} / {hop2_group})",
    }


class MarketplaceClient:
    """Buyer-side verified TLS 1.3 + AES-256-GCM A2A client with connection reuse."""

    def __init__(self, paths: RunPaths, *, broker_port: int) -> None:
        self.paths = paths
        self.broker_port = int(broker_port)
        self._keys = load_role_keys(paths, "buyer")
        self._ssl_ctx = build_client_ssl_context(paths, "broker")
        self._session: aiohttp.ClientSession | None = None
        self._hop1_group: str | None = None
        self._seen_receipt_nonces: dict[str, set[bytes]] = {"mint": set(), "pine": set()}

    async def open(self) -> None:
        if self._session is not None and not self._session.closed:
            return
        conn = aiohttp.TCPConnector(ssl=self._ssl_ctx, limit=8)
        timeout = aiohttp.ClientTimeout(total=5.0)
        self._session = aiohttp.ClientSession(connector=conn, timeout=timeout, trust_env=False)
        if self._hop1_group is None:
            try:
                probe = await asyncio.to_thread(
                    probe_tls13_group_bio, "127.0.0.1", self.broker_port, self._ssl_ctx
                )
                self._hop1_group = str(probe.get("group", "Group unavailable"))
            except Exception:
                self._hop1_group = "Group unavailable"

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    def _validate_agent_card(self, card: Mapping[str, Any], seller_id: str) -> str:
        expected_url = f"https://127.0.0.1:{self.broker_port}/agents/{seller_id}/a2a"
        interfaces = card.get("supportedInterfaces")
        if not isinstance(interfaces, list) or not any(
            isinstance(i, dict)
            and i.get("url") == expected_url
            and i.get("protocolBinding") == "JSONRPC"
            and i.get("protocolVersion") == A2A_VERSION
            for i in interfaces
        ):
            raise WireError("invalid_card", "Agent Card missing expected HTTPS JSONRPC 1.0 interface.")
        caps = card.get("capabilities")
        exts = caps.get("extensions") if isinstance(caps, dict) else None
        if not isinstance(exts, list):
            raise WireError("invalid_card", "Agent Card missing capabilities.extensions.")
        for ext in exts:
            if (
                isinstance(ext, dict)
                and ext.get("uri") == EXTENSION_URI
                and ext.get("required") is True
                and isinstance(ext.get("params"), dict)
            ):
                params = ext["params"]
                if params.get("seller") == seller_id and isinstance(params.get("epoch"), str):
                    return params["epoch"]
        raise WireError("invalid_card", "Agent Card missing required caption-box extension or epoch.")

    async def execute_order(
        self,
        selected_offer: Mapping[str, Any],
        *,
        required_mode: str,
    ) -> dict[str, Any]:
        await self.open()
        if self._session is None:  # pragma: no cover
            raise WireError("peer_error", "Client session could not initialize.")
        seller_id = str(selected_offer["seller_id"])
        offer_id = str(selected_offer["record_id"])
        credits = int(selected_offer["credits"])
        t0 = time.perf_counter()

        # 1. Discover seller Agent Card through broker.
        card_url = f"https://127.0.0.1:{self.broker_port}/agents/{seller_id}/.well-known/agent-card.json"
        try:
            async with self._session.get(card_url, allow_redirects=False) as resp:
                if resp.status != 200:
                    raise WireError("peer_error", "Failed to fetch seller Agent Card.")
                hop1_card_tls = _extract_live_tls_version(resp, self._ssl_ctx)
                if hop1_card_tls != "TLSv1.3":
                    raise WireError("tls_error", "Broker hop did not negotiate TLS 1.3.")
                card = strict_loads_json(await resp.read())
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise WireError("peer_timeout", "Timed out contacting relay for Agent Card.") from exc

        epoch = self._validate_agent_card(card, seller_id)

        # 2. Seal order envelope and send A2A SendMessage through broker.
        order_id = str(uuid4())
        order_header = {
            "v": WIRE_VERSION,
            "buyer": "harbor",
            "seller": seller_id,
            "epoch": epoch,
            "order_id": order_id,
            "direction": "order",
            "suite": SUITE_ID,
            "extension": EXTENSION_URI,
        }
        order_body = make_order_body(
            offer_id=offer_id,
            credits=credits,
            mode=required_mode,
            cues=SAMPLE_CUES,
        )
        sealed_order = seal_envelope(order_header, order_body, self._keys[seller_id]["order"])
        local_preview = ciphertext_preview(sealed_order)
        rpc_req = wrap_a2a_request(sealed_order)
        req_bytes = json.dumps(rpc_req, separators=(",", ":")).encode("utf-8")

        a2a_url = f"https://127.0.0.1:{self.broker_port}/agents/{seller_id}/a2a"
        headers = {
            "Content-Type": "application/json",
            "A2A-Version": A2A_VERSION,
            "A2A-Extensions": EXTENSION_URI,
        }
        try:
            async with self._session.post(
                a2a_url, data=req_bytes, headers=headers, allow_redirects=False
            ) as resp:
                hop1_tls = _extract_live_tls_version(resp, self._ssl_ctx)
                resp_bytes = await resp.read()
                if hop1_tls != "TLSv1.3":
                    raise WireError("tls_error", "Hop-1 TLS 1.3 verification failed.")
                if resp.status != 200:
                    raise WireError("peer_error", f"Relay/seller rejected order (HTTP {resp.status}).")
                relay_diag = {
                    "hop2_tls": resp.headers.get("X-Relay-Hop2-TLS", "unknown"),
                    "hop2_group": resp.headers.get("X-Relay-Hop2-Group", "Group unavailable"),
                    "order_prefix_b64": resp.headers.get(
                        "X-Relay-Order-Ciphertext-Prefix", local_preview["prefix_b64"]
                    ),
                    "order_ciphertext_bytes": int(
                        resp.headers.get(
                            "X-Relay-Order-Ciphertext-Bytes", str(local_preview["ciphertext_bytes"])
                        )
                    ),
                    "receipt_prefix_b64": resp.headers.get("X-Relay-Receipt-Ciphertext-Prefix", ""),
                    "receipt_ciphertext_bytes": int(
                        resp.headers.get("X-Relay-Receipt-Ciphertext-Bytes", "0")
                    ),
                    "relay_elapsed_ms": float(resp.headers.get("X-Relay-Elapsed-Ms", "0")),
                }
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise WireError("peer_timeout", "Order request timed out or failed.") from exc

        # 3. Unwrap, authenticate, and verify receipt terms + WebVTT output.
        rpc_resp = strict_loads_json(resp_bytes)
        receipt_env, _ = unwrap_a2a_response(
            rpc_resp,
            expected_seller=seller_id,
            expected_order_id=order_id,
        )
        _rec_hdr, receipt = open_envelope(
            receipt_env,
            self._keys[seller_id]["receipt"],
            expected_seller=seller_id,
            expected_direction="receipt",
            expected_epoch=epoch,
            expected_order_id=order_id,
            seen_nonces=self._seen_receipt_nonces[seller_id],
        )

        if receipt["status"] == "declined":
            raise WireError(
                "seller_declined",
                f"{selected_offer['seller_name']} declined the order ({receipt['decline_code']}).",
            )
        if (
            receipt["offer_id"] != offer_id
            or receipt["credits"] != credits
            or receipt["mode"] != required_mode
            or receipt["revision"] != 1
            or receipt["format"] != "webvtt"
        ):
            raise WireError("invalid_receipt", "Seller receipt terms do not match the ordered terms.")

        try:
            cue_previews = validate_webvtt(receipt["vtt"], required_mode, SAMPLE_CUES)
        except EvidenceError as exc:
            raise WireError("invalid_receipt", exc.message) from exc

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        hop1_group = self._hop1_group or "Group unavailable"
        hop2_group = relay_diag["hop2_group"]
        return {
            "order_id": order_id,
            "seller_id": seller_id,
            "seller_name": str(selected_offer["seller_name"]),
            "offer_id": offer_id,
            "credits": credits,
            "mode": required_mode,
            "epoch": epoch,
            "vtt": receipt["vtt"],
            "cue_previews": cue_previews,
            "order_elapsed_ms": elapsed_ms,
            "badges": {
                "connection": connection_badge(hop1_tls, hop1_group, relay_diag["hop2_tls"], hop2_group),
                "sealed_message": {
                    "suite": SUITE_ID,
                    "order_prefix_b64": relay_diag["order_prefix_b64"],
                    "order_ciphertext_bytes": relay_diag["order_ciphertext_bytes"],
                    "receipt_prefix_b64": relay_diag["receipt_prefix_b64"],
                    "receipt_ciphertext_bytes": relay_diag["receipt_ciphertext_bytes"],
                    "relay_had_keys": False,
                    "relay_elapsed_ms": relay_diag["relay_elapsed_ms"],
                },
            },
        }


async def run_peer_server(
    paths: RunPaths,
    role: str,
    *,
    port: int,
    broker_port: int | None = None,
    mint_port: int | None = None,
    pine_port: int | None = None,
    parent_pid: int | None = None,
) -> None:
    ssl_ctx = build_server_ssl_context(paths, role)
    if role == "broker":
        app = create_broker_app(
            paths,
            seller_ports={
                "mint": mint_port or (port + 1),
                "pine": pine_port or (port + 2),
            },
        )
    else:
        # Sellers sit at broker+1 (mint) and broker+2 (pine); derive the broker from the role.
        offset = {"mint": 1, "pine": 2}.get(role, 1)
        app = create_seller_app(paths, role, broker_port=broker_port or (port - offset))

    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", port, ssl_context=ssl_ctx)
    await site.start()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:  # pragma: no cover
            pass
    watcher = (
        asyncio.create_task(watch_parent(parent_pid, stop_event)) if parent_pid is not None else None
    )
    try:
        await stop_event.wait()
    finally:
        if watcher is not None:
            watcher.cancel()
        await runner.cleanup()


async def watch_parent(parent_pid: int, stop_event: asyncio.Event, *, interval_s: float = 0.5) -> None:
    """Stop a peer once its `serve` parent is gone (SIGKILL, OOM).

    Peers share the parent's session, so an abnormal `serve` exit would leave them
    bound; the supervisor's restart would then fail closed on port_busy forever.
    """
    while not stop_event.is_set():
        if os.getppid() != parent_pid:
            stop_event.set()
            return
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_s)
        except asyncio.TimeoutError:
            pass


def minimal_peer_env(paths: RunPaths) -> dict[str, str]:
    """Minimal environment for peer processes: zero LLM/provider secrets or Cognee paths."""
    env: dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "APP_STATE_DIR": str(paths.state_root),
        "MARKET_RUN": paths.run,
        "PYTHONUNBUFFERED": "1",
    }
    for passthrough in ("HOME", "LANG", "LC_ALL", "TMPDIR"):
        val = os.environ.get(passthrough)
        if val:
            env[passthrough] = val
    return env


class PeerCluster:
    """Manages the 3 persistent loopback peer subprocesses (mint, pine, broker)."""

    def __init__(
        self,
        paths: RunPaths,
        *,
        base_port: int = DEFAULT_BASE_PORT,
        repo_root: Path | None = None,
    ) -> None:
        self.paths = paths
        self.broker_port = int(base_port)
        self.mint_port = self.broker_port + 1
        self.pine_port = self.broker_port + 2
        self.repo_root = repo_root or Path(__file__).resolve().parent.parent
        self._procs: dict[str, subprocess.Popen[bytes]] = {}

    async def _wait_healthy(
        self,
        role: str,
        port: int,
        timeout_s: float = 15.0,
        *,
        expected_pid: int | None = None,
    ) -> dict[str, Any]:
        ssl_ctx = build_client_ssl_context(self.paths, role)
        deadline = time.monotonic() + timeout_s
        url = f"https://127.0.0.1:{port}/health"
        health: dict[str, Any] | None = None
        async with aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(ssl=ssl_ctx),
            timeout=aiohttp.ClientTimeout(total=2.0),
            trust_env=False,
        ) as sess:
            while time.monotonic() < deadline:
                self._raise_if_exited(role)
                try:
                    async with sess.get(url, allow_redirects=False) as resp:
                        if resp.status == 200:
                            health = await resp.json()
                            break
                except (aiohttp.ClientError, TimeoutError, OSError):
                    pass
                await asyncio.sleep(0.08)
        if health is None:
            raise WireError("peer_timeout", f"Peer '{role}' did not become ready within {timeout_s}s.")
        if expected_pid is not None:
            # Fail closed: the answer must come from the child we spawned, still running,
            # never from a stale peer of the same run that still holds the port.
            self._raise_if_exited(role)
            if health.get("pid") != expected_pid or health.get("role") != role:
                raise WireError(
                    "port_busy",
                    f"Port {port} is served by another process, not the '{role}' peer just started.",
                )
        return health

    def _raise_if_exited(self, role: str) -> None:
        proc = self._procs.get(role)
        if proc is not None and proc.poll() is not None:
            raise WireError("peer_exited", f"Peer '{role}' exited prematurely (code {proc.returncode}).")

    async def start(self, timeout_s: float = 15.0) -> dict[str, Any]:
        if self._procs:
            return self.ports_info()
        peer_env = minimal_peer_env(self.paths)
        specs = [
            (
                "mint",
                self.mint_port,
                [
                    sys.executable,
                    "-m",
                    "market",
                    "--run",
                    self.paths.run,
                    "peer",
                    "mint",
                    "--port",
                    str(self.mint_port),
                    "--broker-port",
                    str(self.broker_port),
                    "--parent-pid",
                    str(os.getpid()),
                ],
            ),
            (
                "pine",
                self.pine_port,
                [
                    sys.executable,
                    "-m",
                    "market",
                    "--run",
                    self.paths.run,
                    "peer",
                    "pine",
                    "--port",
                    str(self.pine_port),
                    "--broker-port",
                    str(self.broker_port),
                    "--parent-pid",
                    str(os.getpid()),
                ],
            ),
            (
                "broker",
                self.broker_port,
                [
                    sys.executable,
                    "-m",
                    "market",
                    "--run",
                    self.paths.run,
                    "peer",
                    "broker",
                    "--port",
                    str(self.broker_port),
                    "--mint-port",
                    str(self.mint_port),
                    "--pine-port",
                    str(self.pine_port),
                    "--parent-pid",
                    str(os.getpid()),
                ],
            ),
        ]
        try:
            for role, port, argv in specs:
                proc = subprocess.Popen(  # nosec B603
                    argv,
                    cwd=str(self.repo_root),
                    env=peer_env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self._procs[role] = proc
                await self._wait_healthy(role, port, timeout_s=timeout_s, expected_pid=proc.pid)
        except Exception:
            await self.stop()
            raise
        return self.ports_info()

    def ports_info(self) -> dict[str, Any]:
        return {
            "broker_port": self.broker_port,
            "mint_port": self.mint_port,
            "pine_port": self.pine_port,
            "pids": {role: proc.pid for role, proc in self._procs.items()},
        }

    async def broker_health(self) -> dict[str, Any]:
        broker = self._procs.get("broker")
        return await self._wait_healthy(
            "broker",
            self.broker_port,
            timeout_s=3.0,
            expected_pid=broker.pid if broker is not None else None,
        )

    async def stop(self) -> None:
        for role in ("broker", "pine", "mint"):
            proc = self._procs.pop(role, None)
            if proc is None:
                continue
            if proc.poll() is None:
                proc.terminate()
                try:
                    await asyncio.to_thread(proc.wait, 3.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    await asyncio.to_thread(proc.wait, 2.0)


ALLOWED_WORKER_OPS = frozenset({"ping", "ask", "buy", "feedback", "ask_build", "shutdown"})
# Ops that unlink ready.json before writing to Cognee (memory.record_feedback).
MUTATING_WORKER_OPS = frozenset({"feedback"})


async def run_buyer_worker_loop(
    req_fd: int,
    resp_fd: int,
    service: Any,
) -> None:
    """Private pipe JSON-line server run inside the restartable buyer child process."""
    with os.fdopen(req_fd, "r", encoding="utf-8", buffering=1) as req_stream, os.fdopen(
        resp_fd, "w", encoding="utf-8", buffering=1
    ) as resp_stream:
        while True:
            line = await asyncio.to_thread(req_stream.readline)
            if not line:
                break
            try:
                msg = strict_loads_json(line.encode("utf-8"))
                op = msg.get("op")
                if op not in ALLOWED_WORKER_OPS:
                    out: dict[str, Any] = {
                        "ok": False,
                        "code": "bad_request",
                        "message": "Disallowed buyer worker operation.",
                    }
                elif op == "ping":
                    out = {"ok": True, "payload": {"status": "ok", "pid": os.getpid()}}
                elif op == "shutdown":
                    resp_stream.write(json.dumps({"ok": True, "payload": {"pid": os.getpid()}}) + "\n")
                    resp_stream.flush()
                    break
                elif op == "ask":
                    out = {"ok": True, "payload": await service.ask()}
                elif op == "buy":
                    out = {"ok": True, "payload": await service.buy()}
                elif op == "feedback":
                    out = {
                        "ok": True,
                        "payload": await service.feedback(str(msg.get("mode", "")), msg.get("cap")),
                    }
                elif op == "ask_build":
                    out = {"ok": True, "payload": await service.ask_build()}
                else:  # pragma: no cover
                    out = {"ok": False, "code": "bad_request", "message": "Unknown operation."}
            except Exception as exc:
                code = getattr(exc, "code", "memory_unavailable")
                message = getattr(exc, "message", "Buyer worker operation failed.")
                out = {"ok": False, "code": str(code), "message": str(message)}
            resp_stream.write(json.dumps(out) + "\n")
            resp_stream.flush()


class BuyerWorkerController:
    """Supervises the single restartable Cognee-owning buyer child process.

    Keeps the cutoff flag in the parent controller, persisted 0600 under run_dir,
    so buyer restarts and other processes never silently restore memory access.
    """

    def __init__(
        self,
        paths: RunPaths,
        *,
        broker_port: int,
        repo_root: Path | None = None,
        extra_env: Mapping[str, str] | None = None,
        # > WRITE_TIMEOUT_S + READ_TIMEOUT_S (120 s): P8 live feedback on Luxor.
        rpc_timeout_s: float = 125.0,
        # feedback = recall + write + verified recall + graph recall per dataset (2).
        mutating_rpc_timeout_s: float = 4 * READ_TIMEOUT_S + WRITE_TIMEOUT_S + 30.0,
    ) -> None:
        self.paths = paths
        self.broker_port = int(broker_port)
        self.repo_root = repo_root or Path(__file__).resolve().parent.parent
        self._extra_env = dict(extra_env or {})
        self._rpc_timeout_s = float(rpc_timeout_s)
        self._mutating_rpc_timeout_s = float(mutating_rpc_timeout_s)
        self._lock = asyncio.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._req_w: Any = None
        self._resp_r: Any = None
        self._pid: int | None = None

    def timeout_for(self, op: str) -> float:
        """Mutating ops must not be killed between the readiness unlink and the ready write."""
        return self._mutating_rpc_timeout_s if op in MUTATING_WORKER_OPS else self._rpc_timeout_s

    @property
    def cutoff(self) -> bool:
        return read_cutoff_flag(self.paths)

    @property
    def pid(self) -> int | None:
        return self._pid

    def set_cutoff(self, enabled: bool) -> dict[str, Any]:
        cut = write_cutoff_flag(self.paths, bool(enabled))
        return {
            "cutoff": cut,
            "status": "disconnected" if cut else "connected",
            "message": "Memory disconnected" if cut else "Memory connected",
            "pid": self._pid,
        }

    async def _spawn_unlocked(self) -> int:
        req_r, req_w = os.pipe()
        resp_r, resp_w = os.pipe()
        os.set_inheritable(req_r, True)
        os.set_inheritable(resp_w, True)
        env = dict(os.environ)
        env.pop("MARKET_DEMO_PASSWORD", None)
        env.pop("MARKET_DEMO_USER", None)
        env["APP_STATE_DIR"] = str(self.paths.state_root)
        env["MARKET_RUN"] = self.paths.run
        env["PYTHONUNBUFFERED"] = "1"
        env.update(self._extra_env)
        argv = self._worker_argv(req_r, resp_w)
        try:
            proc = subprocess.Popen(  # nosec B603
                argv,
                cwd=str(self.repo_root),
                env=env,
                pass_fds=(req_r, resp_w),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            os.close(req_r)
            os.close(req_w)
            os.close(resp_r)
            os.close(resp_w)
            raise
        os.close(req_r)
        os.close(resp_w)
        self._proc = proc
        self._req_w = os.fdopen(req_w, "w", encoding="utf-8", buffering=1)
        self._resp_r = os.fdopen(resp_r, "r", encoding="utf-8", buffering=1)
        try:
            res = await self._rpc_unlocked({"op": "ping"}, timeout_s=10.0)
        except BaseException:
            # A timed-out or broken ping must not leave the child running.
            await self._stop_unlocked()
            raise
        if not res.get("ok"):
            await self._stop_unlocked()
            raise WireError("worker_unavailable", "Buyer worker failed startup ping.")
        self._pid = int(res["payload"]["pid"])
        return self._pid

    def _worker_argv(self, req_fd: int, resp_fd: int) -> list[str]:
        return [
            sys.executable,
            "-m",
            "market",
            "--run",
            self.paths.run,
            "buyer-worker",
            "--broker-port",
            str(self.broker_port),
            "--req-fd",
            str(req_fd),
            "--resp-fd",
            str(resp_fd),
        ]

    def _abandon_worker_unlocked(self, pending: asyncio.Future[str]) -> subprocess.Popen[bytes] | None:
        """Kill the worker after a timeout, EOF or cancellation, and mark it for respawn.

        Responses carry no request id, and the reader thread of the abandoned request
        may still be blocked on the pipe, so the pipes are never reused: they are
        closed only once that thread has returned (EOF after the kill).
        """
        proc, req_w, resp_r = self._proc, self._req_w, self._resp_r
        self._proc = None
        self._req_w = None
        self._resp_r = None
        self._pid = None
        if proc is not None and proc.poll() is None:
            proc.kill()

        def _close_streams(fut: asyncio.Future[str]) -> None:
            if not fut.cancelled():
                fut.exception()  # consume: a write may fail with EPIPE after the kill
            for stream in (req_w, resp_r):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass

        pending.add_done_callback(_close_streams)
        return proc

    async def _discard_worker_unlocked(self, pending: asyncio.Future[str]) -> None:
        proc = self._abandon_worker_unlocked(pending)
        if proc is not None:
            try:
                await asyncio.to_thread(proc.wait, 3.0)
            except subprocess.TimeoutExpired:  # pragma: no cover - SIGKILL already sent
                pass
        await asyncio.wait({pending}, timeout=3.0)

    async def _rpc_unlocked(
        self, request: Mapping[str, Any], *, timeout_s: float | None = None
    ) -> dict[str, Any]:
        if self._proc is None or self._proc.poll() is not None:
            raise WireError("worker_unavailable", "Buyer worker process is not running.")
        req_w, resp_r = self._req_w, self._resp_r

        def _roundtrip() -> str:
            req_w.write(json.dumps(request) + "\n")
            req_w.flush()
            return resp_r.readline()

        limit = self._rpc_timeout_s if timeout_s is None else timeout_s
        pending: asyncio.Future[str] = asyncio.ensure_future(asyncio.to_thread(_roundtrip))
        try:
            done, _ = await asyncio.wait({pending}, timeout=limit)
        except asyncio.CancelledError:
            self._abandon_worker_unlocked(pending)
            raise
        if not done:
            await self._discard_worker_unlocked(pending)
            raise WireError("memory_timeout", "Buyer worker request timed out.")
        try:
            line = pending.result()
        except (OSError, ValueError) as exc:
            await self._discard_worker_unlocked(pending)
            raise WireError("worker_unavailable", "Buyer worker pipe failed.") from exc
        if not line:
            await self._discard_worker_unlocked(pending)
            raise WireError("worker_unavailable", "Buyer worker closed unexpectedly.")
        return strict_loads_json(line.encode("utf-8"), max_bytes=256 * 1024)

    async def _stop_unlocked(self) -> None:
        proc = self._proc
        if proc is not None and proc.poll() is None and self._req_w is not None:
            try:
                await self._rpc_unlocked({"op": "shutdown"}, timeout_s=3.0)
            except Exception:
                proc.terminate()
        for stream in (self._req_w, self._resp_r):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
        self._req_w = None
        self._resp_r = None
        if proc is not None:
            try:
                await asyncio.to_thread(proc.wait, 3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                await asyncio.to_thread(proc.wait, 2.0)
        self._proc = None

    async def start(self) -> int:
        async with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._pid is not None:
                return self._pid
            return await self._spawn_unlocked()

    async def stop(self) -> None:
        async with self._lock:
            await self._stop_unlocked()
            self._pid = None

    async def call(self, op: str, **kwargs: Any) -> dict[str, Any]:
        if op not in ALLOWED_WORKER_OPS or op == "shutdown":
            raise WireError("bad_request", "Operation is not allowlisted.")
        if op in ("ask", "buy", "feedback", "ask_build") and self.cutoff:
            raise WireError("memory_disconnected", "Memory disconnected")
        if self._lock.locked():
            raise WireError("memory_busy", "Another buyer operation is already in progress.")
        async with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                await self._spawn_unlocked()
            res = await self._rpc_unlocked({"op": op, **kwargs}, timeout_s=self.timeout_for(op))
            if not res.get("ok"):
                raise WireError(str(res.get("code", "memory_unavailable")), str(res.get("message", "Request failed.")))
            return res["payload"]

    async def restart(self) -> dict[str, Any]:
        if self._lock.locked():
            raise WireError("memory_busy", "Cannot restart buyer while an operation is in progress.")
        async with self._lock:
            old_pid = self._pid
            await self._stop_unlocked()
            new_pid = await self._spawn_unlocked()
            if old_pid is not None and new_pid == old_pid:
                raise WireError("restart_failed", "Buyer worker PID did not change after restart.")
            return {
                "status": "restarted",
                "old_pid": old_pid,
                "new_pid": new_pid,
                "cutoff": self.cutoff,
            }
