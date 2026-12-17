from __future__ import annotations

import asyncio
import json
import os
import socket
import statistics
import time
from pathlib import Path
from typing import Any, Sequence
from uuid import uuid4

import aiohttp
import pytest
from aiohttp import web

from market.buyer import SAMPLE_CUES, BuyerService
from market.memory import MemoryAdapter, resolve_run_paths
from market.peers import (
    EPOCH_KEY,
    PUBLISHED_KEY,
    STATS_KEY,
    TELEMETRY_KEY,
    BuyerWorkerController,
    MarketplaceClient,
    PeerCluster,
    create_broker_app,
    create_seller_app,
    minimal_peer_env,
    run_buyer_worker_loop,
)
from market.wire import (
    A2A_VERSION,
    EXTENSION_URI,
    SUITE_ID,
    TLS_LEAF_ROLES,
    WIRE_VERSION,
    WireError,
    build_client_ssl_context,
    build_server_ssl_context,
    init_run_crypto,
    load_role_keys,
    make_order_body,
    open_envelope,
    seal_envelope,
    unwrap_a2a_response,
    wrap_a2a_request,
)
from tests.test_memory import FakeCogneeSDK


def _free_port_block(count: int = 3) -> int:
    # Find a contiguous block of `count` free loopback TCP ports.
    for _ in range(40):
        socks: list[socket.socket] = []
        s0 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s0.bind(("127.0.0.1", 0))
        base = s0.getsockname()[1]
        socks.append(s0)
        ok = True
        for offset in range(1, count):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                s.bind(("127.0.0.1", base + offset))
                socks.append(s)
            except (OSError, OverflowError):
                s.close()
                ok = False
                break
        for s in socks:
            s.close()
        if ok:
            return base
    raise RuntimeError("Could not allocate contiguous free loopback ports.")


async def _start_inprocess_cluster(
    paths: Any,
    base_port: int,
    *,
    include_oak: bool = False,
    sellers: Sequence[str] | None = None,
) -> dict[str, Any]:
    if sellers is not None:
        seller_ports = {sid: base_port + idx for idx, sid in enumerate(sellers, start=1)}
    else:
        seller_ports = {"mint": base_port + 1, "pine": base_port + 2}
        if include_oak:
            seller_ports["oak"] = base_port + 3
    ports = {**seller_ports, "broker": base_port}
    apps = {sid: create_seller_app(paths, sid, broker_port=base_port) for sid in seller_ports}
    apps["broker"] = create_broker_app(paths, seller_ports=seller_ports)
    runners = {role: web.AppRunner(app, access_log=None) for role, app in apps.items()}

    async def start(role: str) -> None:
        runner = runners[role]
        await runner.setup()
        site = web.TCPSite(
            runner,
            "127.0.0.1",
            ports[role],
            ssl_context=build_server_ssl_context(paths, role),
        )
        await site.start()

    try:
        await start("broker")
        await asyncio.gather(*(start(sid) for sid in seller_ports))
        async with asyncio.timeout(5):
            await asyncio.gather(*(apps[sid][PUBLISHED_KEY].wait() for sid in seller_ports))
    except BaseException:
        for runner in runners.values():
            await runner.cleanup()
        raise
    return {
        **{f"{role}_port": port for role, port in ports.items()},
        **{f"{role}_app": app for role, app in apps.items()},
        "seller_order": tuple(seller_ports),
        "runners": list(runners.values()),
    }


async def _stop_inprocess_cluster(cluster: dict[str, Any]) -> None:
    for runner in reversed(cluster["runners"]):
        await runner.cleanup()


def _write_seeds(tmp_path: Path) -> tuple[Path, Path]:
    offers = tmp_path / "offers.txt"
    brief = tmp_path / "brief.txt"
    offers.write_text(
        "M1 Mint offers basic WebVTT for 2 credits.\n"
        "P1 Pine offers speakers WebVTT for 4 credits.\n",
        encoding="utf-8",
    )
    brief.write_text("B1 Harbor needs basic WebVTT within 5 credits.\n", encoding="utf-8")
    return offers, brief


def test_inprocess_e2e_mint_pine_isolation_and_negatives(tmp_path: Path) -> None:
    offers, brief = _write_seeds(tmp_path)
    paths = resolve_run_paths(run="peers1", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths)
    base_port = _free_port_block(3)

    async def _run() -> None:
        cluster = await _start_inprocess_cluster(paths, base_port)
        sdk = FakeCogneeSDK()
        adapter = MemoryAdapter(paths, sdk=sdk)
        await adapter.load_seeds(offers, brief)
        client = MarketplaceClient(paths, broker_port=cluster["broker_port"])
        service = BuyerService(adapter, client=client)

        try:
            # 1. Baseline purchase hires Mint at 2 credits; Pine has 0 hits
            buy_mint = await service.buy()
            assert buy_mint["status"] == "selected"
            assert buy_mint["order"]["seller_id"] == "mint"
            assert buy_mint["order"]["credits"] == 2
            assert "Doors open." in buy_mint["order"]["vtt"]
            assert "Ana:" not in buy_mint["order"]["vtt"]
            assert buy_mint["order"]["badges"]["connection"]["hop1_tls"] == "TLSv1.3"
            assert buy_mint["order"]["badges"]["connection"]["hop2_tls"] == "TLSv1.3"
            assert buy_mint["order"]["badges"]["sealed_message"]["relay_had_keys"] is False
            assert buy_mint["order"]["badges"]["sealed_message"]["order_ciphertext_bytes"] >= 16
            assert cluster["broker_app"][TELEMETRY_KEY]["seller_hits"]["mint"] == 2  # card + a2a
            assert cluster["broker_app"][TELEMETRY_KEY]["seller_hits"]["pine"] == 0
            # Plaintext canary never appears in relay telemetry
            relay_dump = json.dumps(cluster["broker_app"][TELEMETRY_KEY])
            assert "Doors open" not in relay_dump and "Welcome" not in relay_dump

            # 2. Record speaker correction -> buy hires Pine at 4 credits with visible names
            await service.feedback("speakers", 5)
            buy_pine = await service.buy()
            assert buy_pine["status"] == "selected"
            assert buy_pine["order"]["seller_id"] == "pine"
            assert buy_pine["order"]["credits"] == 4
            assert "Ana: Doors open." in buy_pine["order"]["vtt"]
            assert "Bo: Welcome." in buy_pine["order"]["vtt"]
            assert cluster["broker_app"][TELEMETRY_KEY]["seller_hits"]["pine"] == 2
            assert cluster["broker_app"][TELEMETRY_KEY]["seller_hits"]["mint"] == 2  # unchanged!

            # 3. Cutoff blocks purchase with ZERO relay requests
            req_before = cluster["broker_app"][TELEMETRY_KEY]["request_count"]
            adapter.set_cutoff(True)
            with pytest.raises(Exception) as exc_cut:
                await service.buy()
            assert getattr(exc_cut.value, "code", None) == "memory_disconnected"
            assert cluster["broker_app"][TELEMETRY_KEY]["request_count"] == req_before
            adapter.set_cutoff(False)

            # 4. Stale price / unsupported mode declined cleanly by seller (never switches seller)
            with pytest.raises(WireError) as exc_price:
                await client.execute_order(
                    {"seller_id": "pine", "seller_name": "Pine", "record_id": "P1", "credits": 1},
                    required_mode="speakers",
                )
            assert exc_price.value.code == "seller_declined"
            assert "price_mismatch" in exc_price.value.message

            with pytest.raises(WireError) as exc_cap:
                await client.execute_order(
                    {"seller_id": "mint", "seller_name": "Mint", "record_id": "M1", "credits": 2},
                    required_mode="speakers",
                )
            assert exc_cap.value.code == "seller_declined"
            assert "capability_unsupported" in exc_cap.value.message

            # 5. Direct broker negative HTTP checks (unknown seller 404, missing A2A headers 400,
            #    tampered ciphertext rejected, duplicate order declined, health endpoints)
            b_ctx = build_client_ssl_context(paths, "broker")
            async with aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(ssl=b_ctx), trust_env=False
            ) as raw_sess:
                base_url = f"https://127.0.0.1:{cluster['broker_port']}"
                async with raw_sess.get(f"{base_url}/health") as r:
                    assert r.status == 200
                    hd = await r.json()
                    assert hd["telemetry"]["has_application_keys"] is False
                async with raw_sess.get(f"{base_url}/agents/unknown/.well-known/agent-card.json") as r:
                    assert r.status == 404
                async with raw_sess.post(f"{base_url}/agents/unknown/a2a", data=b"{}") as r:
                    assert r.status == 404
                async with raw_sess.post(f"{base_url}/agents/mint/a2a", data=b"{}") as r:
                    assert r.status == 400  # missing A2A headers

                # Send a valid sealed order then replay same order_id with fresh nonce -> declined
                keys = load_role_keys(paths, "buyer")
                epoch = cluster["mint_app"][EPOCH_KEY]
                oid = str(uuid4())
                hdr = {
                    "v": WIRE_VERSION,
                    "buyer": "harbor",
                    "seller": "mint",
                    "epoch": epoch,
                    "order_id": oid,
                    "direction": "order",
                    "suite": SUITE_ID,
                    "extension": EXTENSION_URI,
                }
                body = make_order_body(offer_id="M1", credits=2, mode="basic", cues=SAMPLE_CUES)
                a2a_hdrs = {
                    "Content-Type": "application/json",
                    "A2A-Version": A2A_VERSION,
                    "A2A-Extensions": EXTENSION_URI,
                }
                req1 = wrap_a2a_request(seal_envelope(hdr, body, keys["mint"]["order"]))
                async with raw_sess.post(f"{base_url}/agents/mint/a2a", json=req1, headers=a2a_hdrs) as r:
                    assert r.status == 200
                # Same order_id with new nonce -> Mint declines with duplicate_order
                declined_before = cluster["mint_app"][STATS_KEY]["orders_declined"]
                req2 = wrap_a2a_request(seal_envelope(hdr, body, keys["mint"]["order"]))
                async with raw_sess.post(f"{base_url}/agents/mint/a2a", json=req2, headers=a2a_hdrs) as r:
                    assert r.status == 200
                    dup_payload = await r.json()
                dup_env, _meta = unwrap_a2a_response(dup_payload, expected_seller="mint", expected_order_id=oid)
                _dup_hdr, dup_receipt = open_envelope(
                    dup_env,
                    keys["mint"]["receipt"],
                    expected_seller="mint",
                    expected_direction="receipt",
                    expected_epoch=epoch,
                    expected_order_id=oid,
                )
                assert dup_receipt["status"] == "declined"
                assert dup_receipt["decline_code"] == "duplicate_order"
                assert cluster["mint_app"][STATS_KEY]["orders_declined"] == declined_before + 1
                # Replaying exact req1 (reused nonce) -> Mint rejects with 400 -> broker returns 502
                async with raw_sess.post(f"{base_url}/agents/mint/a2a", json=req1, headers=a2a_hdrs) as r:
                    assert r.status == 502

                # Check Mint health endpoint directly over verified TLS
                m_ctx = build_client_ssl_context(paths, "mint")
                async with aiohttp.ClientSession(
                    connector=aiohttp.TCPConnector(ssl=m_ctx), trust_env=False
                ) as msess:
                    async with msess.get(f"https://127.0.0.1:{cluster['mint_port']}/health") as r:
                        assert r.status == 200
                        assert (await r.json())["role"] == "mint"
        finally:
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(_run())


def test_worker_loop_inprocess_over_private_pipes(tmp_path: Path) -> None:
    offers, brief = _write_seeds(tmp_path)
    build_file = tmp_path / "build.txt"
    build_file.write_text(
        "CHECKPOINT 01M9XPZNB47866NTK3HW3EGTJF: Fail-closed F1 prevents regressing to Mint.\n",
        encoding="utf-8",
    )
    paths = resolve_run_paths(run="wloop", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths)
    base_port = _free_port_block(3)

    async def _run() -> None:
        cluster = await _start_inprocess_cluster(paths, base_port)
        sdk = FakeCogneeSDK()
        adapter = MemoryAdapter(paths, sdk=sdk, build_excerpt_path=build_file)
        await adapter.load_seeds(offers, brief)
        await adapter.load_build_decision()
        client = MarketplaceClient(paths, broker_port=cluster["broker_port"])
        service = BuyerService(adapter, client=client)

        req_r, req_w = os.pipe()
        resp_r, resp_w = os.pipe()
        worker_task = asyncio.create_task(run_buyer_worker_loop(req_r, resp_w, service))

        def _send(obj: dict[str, Any]) -> dict[str, Any]:
            req_file.write(json.dumps(obj) + "\n")
            req_file.flush()
            return json.loads(resp_file.readline())

        try:
            with os.fdopen(req_w, "w", encoding="utf-8", buffering=1) as req_file, os.fdopen(
                resp_r, "r", encoding="utf-8", buffering=1
            ) as resp_file:
                p = await asyncio.to_thread(_send, {"op": "ping"})
                assert p["ok"] is True and p["payload"]["pid"] == os.getpid()

                a = await asyncio.to_thread(_send, {"op": "ask"})
                assert a["ok"] is True and a["payload"]["decision"]["selected"]["seller_id"] == "mint"

                query = {"query": "captions for a workshop"}
                search = await asyncio.to_thread(_send, {"op": "search", **query})
                assert search["ok"] and search["payload"]["decision"]["selected"]["record_id"] == "M1"
                other = await asyncio.to_thread(_send, {"op": "search", "query": "boba tea nearby"})
                assert other["ok"] and other["payload"]["offers"] == []
                choice = await asyncio.to_thread(_send, {"op": "purchase", **query, "offer_id": "P1"})
                assert choice["ok"] and choice["payload"]["order"]["mode"] == "speakers"

                b = await asyncio.to_thread(_send, {"op": "buy"})
                assert b["ok"] is True and b["payload"]["order"]["seller_id"] == "mint"

                fb = await asyncio.to_thread(_send, {"op": "feedback", "mode": "speakers", "cap": 5})
                assert fb["ok"] is True and fb["payload"]["decision"]["selected"]["seller_id"] == "pine"

                ba = await asyncio.to_thread(_send, {"op": "ask_build"})
                assert ba["ok"] is True and ba["payload"]["checkpoint_id"] == "01M9XPZNB47866NTK3HW3EGTJF"

                bad = await asyncio.to_thread(_send, {"op": "shell_exec"})
                assert bad["ok"] is False and bad["code"] == "bad_request"

                # Error in worker returns safe error JSON
                adapter.set_cutoff(True)
                err = await asyncio.to_thread(_send, {"op": "ask"})
                assert err["ok"] is False and err["code"] == "memory_disconnected"

                sd = await asyncio.to_thread(_send, {"op": "shutdown"})
                assert sd["ok"] is True
            await worker_task
        finally:
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(_run())


def test_real_subprocess_peer_cluster_and_restartable_buyer_worker(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="subproc1", env={"APP_STATE_DIR": str(tmp_path / "st")})
    roles = init_run_crypto(paths)["roles"]
    base_port = _free_port_block(len(roles))

    # Verify minimal peer env excludes LLM_API_KEY and provider secrets
    peer_env = minimal_peer_env(paths)
    assert "LLM_API_KEY" not in peer_env and "ANTHROPIC_API_KEY" not in peer_env

    async def _run() -> None:
        cluster = PeerCluster(paths, base_port=base_port)
        worker = BuyerWorkerController(paths, broker_port=base_port)
        client = MarketplaceClient(paths, broker_port=base_port)
        try:
            info = await cluster.start(timeout_s=15.0)
            assert set(info["pids"]) == set(roles)
            assert len(set(info["pids"].values())) == len(roles)
            if "oak" in roles:
                assert info["oak_port"] == base_port + 3
            else:
                assert "oak_port" not in info
            assert os.getpid() not in info["pids"].values()
            # Cheapest first; equal prices keep registry order (captions, contract review), then groceries.
            expected = ["M1", "P2", "C1", "P1", "O1", "W1", "C2", "G1", "G2", "G3", "G4", "G5"]
            assert [row["record_id"] for row in await client.discover()] == expected

            # Execute real multi-process TLS 1.3 + AES-256-GCM order against Pine
            order = await client.execute_order(
                {"seller_id": "pine", "seller_name": "Pine", "record_id": "P1", "credits": 4},
                required_mode="speakers",
            )
            assert order["seller_id"] == "pine"
            assert "Ana: Doors open." in order["vtt"]
            assert order["badges"]["connection"]["hop1_tls"] == "TLSv1.3"
            assert order["badges"]["connection"]["hop2_tls"] == "TLSv1.3"
            b_health = await cluster.broker_health()
            assert b_health["telemetry"]["seller_hits"]["pine"] == 2
            assert b_health["telemetry"]["seller_hits"]["mint"] == 0

            # Real restartable buyer child process changes PID cleanly & preserves cutoff flag
            pid1 = await worker.start()
            assert pid1 != os.getpid()
            ping1 = await worker.call("ping")
            assert ping1["pid"] == pid1

            worker.set_cutoff(True)
            restart_res = await worker.restart()
            assert restart_res["old_pid"] == pid1
            assert restart_res["new_pid"] != pid1
            assert restart_res["cutoff"] is True

            # Cutoff persists across restart -> ask/buy refused with zero relay requests
            hits_before = (await cluster.broker_health())["telemetry"]["request_count"]
            with pytest.raises(WireError) as exc_cut:
                await worker.call("buy")
            assert exc_cut.value.code == "memory_disconnected"
            assert (await cluster.broker_health())["telemetry"]["request_count"] == hits_before
        finally:
            await client.close()
            await worker.stop()
            await cluster.stop()

    asyncio.run(_run())


def test_paired_same_operation_latency_persistent_vs_fresh_peer(tmp_path: Path) -> None:
    """Measure 20 paired verified encrypted orders: fresh server/connection vs persistent reuse."""
    paths = resolve_run_paths(run="bench1", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths)
    offer = {"seller_id": "pine", "seller_name": "Pine", "record_id": "P1", "credits": 4}
    iterations = 20

    async def _run() -> dict[str, Any]:
        # Baseline: fresh seller+broker AppRunner + fresh client session per transaction
        baseline_ms: list[float] = []
        base_port = _free_port_block(3)
        for _ in range(iterations):
            t0 = time.perf_counter()
            cluster = await _start_inprocess_cluster(paths, base_port)
            client = MarketplaceClient(paths, broker_port=cluster["broker_port"])
            try:
                res = await client.execute_order(offer, required_mode="speakers")
                assert res["seller_id"] == "pine"
            finally:
                await client.close()
                await _stop_inprocess_cluster(cluster)
            baseline_ms.append((time.perf_counter() - t0) * 1000.0)

        # Candidate: persistent peers + reused verified TLS 1.3 aiohttp session
        t_start = time.perf_counter()
        cluster = await _start_inprocess_cluster(paths, base_port)
        client = MarketplaceClient(paths, broker_port=cluster["broker_port"])
        await client.open()
        startup_ms = (time.perf_counter() - t_start) * 1000.0
        candidate_ms: list[float] = []
        reconnect_ms: list[float] = []
        try:
            # 1 warmup order to establish TLS 1.3 keepalive pool
            await client.execute_order(offer, required_mode="speakers")
            for _ in range(iterations):
                t0 = time.perf_counter()
                res = await client.execute_order(offer, required_mode="speakers")
                assert res["seller_id"] == "pine"
                candidate_ms.append((time.perf_counter() - t0) * 1000.0)

            # Separate reconnect-only vs reuse-only comparison on persistent peers
            for _ in range(iterations):
                t0 = time.perf_counter()
                fresh_cli = MarketplaceClient(paths, broker_port=cluster["broker_port"])
                try:
                    res = await fresh_cli.execute_order(offer, required_mode="speakers")
                    assert res["seller_id"] == "pine"
                finally:
                    await fresh_cli.close()
                reconnect_ms.append((time.perf_counter() - t0) * 1000.0)
        finally:
            await client.close()
            await _stop_inprocess_cluster(cluster)

        def _p95(vals: list[float]) -> float:
            s = sorted(vals)
            idx = max(0, min(len(s) - 1, int(0.95 * len(s) + 0.9999) - 1))
            return s[idx]

        base_med = statistics.median(baseline_ms)
        cand_med = statistics.median(candidate_ms)
        reconn_med = statistics.median(reconnect_ms)
        return {
            "n": iterations,
            "baseline_median_ms": round(base_med, 3),
            "baseline_p95_ms": round(_p95(baseline_ms), 3),
            "candidate_startup_ms": round(startup_ms, 3),
            "candidate_median_ms": round(cand_med, 3),
            "candidate_p95_ms": round(_p95(candidate_ms), 3),
            "reconnect_median_ms": round(reconn_med, 3),
            "persistent_speedup_x": round(base_med / cand_med, 2),
            "reuse_vs_reconnect_x": round(reconn_med / cand_med, 2),
        }

    stats_out = asyncio.run(_run())
    assert stats_out["persistent_speedup_x"] > 2.0
    assert stats_out["reuse_vs_reconnect_x"] > 1.2
    # Persist timing summary inside ignored .market-state for phase report citation
    log_path = paths.logs_dir / "p5_latency.json"
    log_path.write_text(json.dumps(stats_out, indent=2), encoding="utf-8")


def test_cli_buy_card_negatives_and_peer_server_lifecycle(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from market.__main__ import run_cli
    from market.peers import run_peer_server

    offers, brief = _write_seeds(tmp_path)
    paths = resolve_run_paths(run="clibuy", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths)
    base_port = _free_port_block(4)

    async def _run_all() -> None:
        # Exercise run_peer_server lifecycle cleanly
        srv_task = asyncio.create_task(
            run_peer_server(paths, "mint", port=base_port + 3, broker_port=base_port)
        )
        await asyncio.sleep(0.15)
        srv_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await srv_task

        cluster = await _start_inprocess_cluster(paths, base_port)
        sdk = FakeCogneeSDK()
        adapter = MemoryAdapter(paths, sdk=sdk)
        await adapter.load_seeds(offers, brief)
        client = MarketplaceClient(paths, broker_port=cluster["broker_port"])

        try:
            # Agent Card validation negatives
            with pytest.raises(WireError):
                client._validate_agent_card({}, "mint")
            with pytest.raises(WireError):
                client._validate_agent_card(
                    {
                        "supportedInterfaces": [
                            {
                                "url": f"https://127.0.0.1:{base_port}/agents/mint/a2a",
                                "protocolBinding": "JSONRPC",
                                "protocolVersion": "1.0",
                            }
                        ],
                        "capabilities": {"extensions": []},
                    },
                    "mint",
                )
            with pytest.raises(WireError):
                create_seller_app(paths, "unknown", broker_port=base_port)

            # BuyerWorkerController disallowed op check
            worker = BuyerWorkerController(paths, broker_port=base_port)
            assert worker.cutoff is False
            assert worker.pid is None
            with pytest.raises(WireError) as exc_badop:
                await worker.call("shutdown")
            assert exc_badop.value.code == "bad_request"
        finally:
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(_run_all())

    # CLI buy against a real subprocess PeerCluster (human output + VTT printed)
    sdk2 = FakeCogneeSDK()
    paths2 = resolve_run_paths(run="clibuy2", env={"APP_STATE_DIR": str(tmp_path / "st2")})
    init_run_crypto(paths2)
    adapter2 = MemoryAdapter(paths2, sdk=sdk2)
    asyncio.run(adapter2.load_seeds(offers, brief))
    cli_port = _free_port_block(len(TLS_LEAF_ROLES))
    rc = run_cli(
        ["buy", "--broker-port", str(cli_port), "--launch-peers"],
        adapter_factory=lambda _r: adapter2,
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "WEBVTT" in out and "Doors open." in out and "TLSv1.3" in out

