"""Regression tests for the Trail #6 review (REV6) important findings I1-I4."""

from __future__ import annotations

import asyncio
import os
import subprocess  # nosec B404
import sys
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import aiohttp
import pytest
from aiohttp import web

import market.peers as peers_mod
from market.buyer import SAMPLE_CUES
from market.memory import resolve_run_paths
from market.peers import (
    STATS_KEY,
    BuyerWorkerController,
    MarketplaceClient,
    PeerCluster,
    create_seller_app,
    minimal_peer_env,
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
    crypto_dir,
    init_run_crypto,
    load_role_keys,
    make_order_body,
    open_envelope,
    seal_envelope,
    unwrap_a2a_response,
    validate_order_body,
    wrap_a2a_request,
)
from tests.test_peers import _free_port_block

REPO_ROOT = Path(__file__).resolve().parent.parent
A2A_HEADERS = {
    "Content-Type": "application/json",
    "A2A-Version": A2A_VERSION,
    "A2A-Extensions": EXTENSION_URI,
}


def _paths(tmp_path: Path, run: str) -> Any:
    paths = resolve_run_paths(run=run, env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths)
    return paths


# --------------------------------------------------------------------------- I1


def test_i1_second_cluster_on_busy_ports_fails_closed(tmp_path: Path) -> None:
    paths = _paths(tmp_path, "busy1")
    base_port = _free_port_block(len(TLS_LEAF_ROLES))

    async def _run() -> None:
        first = PeerCluster(paths, base_port=base_port)
        second = PeerCluster(paths, base_port=base_port)
        try:
            info = await first.start(timeout_s=15.0)
            with pytest.raises(WireError) as exc:
                await second.start(timeout_s=15.0)
            assert exc.value.code in ("port_busy", "peer_exited")
            # The failed cluster reaped its own children and reports no PIDs.
            assert second.ports_info()["pids"] == {}
            # The original peers are still the ones serving the ports.
            health = await first.broker_health()
            assert health["pid"] == info["pids"]["broker"]
        finally:
            await second.stop()
            await first.stop()

    asyncio.run(_run())


def test_i1_peer_that_exits_early_fails_closed(tmp_path: Path) -> None:
    paths = _paths(tmp_path, "exit1")
    # Mint cannot load its application keys, so its process exits at startup.
    (crypto_dir(paths) / "mint_keys.json").unlink()
    base_port = _free_port_block(len(TLS_LEAF_ROLES))

    async def _run() -> None:
        cluster = PeerCluster(paths, base_port=base_port)
        try:
            with pytest.raises(WireError) as exc:
                await cluster.start(timeout_s=15.0)
            assert exc.value.code == "peer_exited"
            assert cluster.ports_info()["pids"] == {}
        finally:
            await cluster.stop()

    asyncio.run(_run())


def test_i1_health_pid_mismatch_is_port_busy(tmp_path: Path) -> None:
    """A healthy answer from a process other than the child just spawned is rejected."""
    paths = _paths(tmp_path, "pid1")
    base_port = _free_port_block(len(TLS_LEAF_ROLES))

    async def _run() -> None:
        # An in-process Mint (pid == this test process) already holds Mint's port.
        mint_app = create_seller_app(paths, "mint", broker_port=base_port)
        runner = web.AppRunner(mint_app, access_log=None)
        await runner.setup()
        site = web.TCPSite(
            runner, "127.0.0.1", base_port + 1, ssl_context=build_server_ssl_context(paths, "mint")
        )
        await site.start()
        cluster = PeerCluster(paths, base_port=base_port)
        try:
            with pytest.raises(WireError) as exc:
                await cluster.start(timeout_s=15.0)
            assert exc.value.code in ("port_busy", "peer_exited")
            assert cluster.ports_info()["pids"] == {}
        finally:
            await cluster.stop()
            await runner.cleanup()

    asyncio.run(_run())


# --------------------------------------------------------------------------- I2


async def _wait_port_healthy(paths: Any, role: str, port: int, deadline_s: float = 15.0) -> dict[str, Any]:
    ctx = build_client_ssl_context(paths, role)
    deadline = time.monotonic() + deadline_s
    async with aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(ssl=ctx),
        timeout=aiohttp.ClientTimeout(total=2.0),
        trust_env=False,
    ) as sess:
        while time.monotonic() < deadline:
            try:
                async with sess.get(f"https://127.0.0.1:{port}/health") as resp:
                    if resp.status == 200:
                        return await resp.json()
            except (aiohttp.ClientError, TimeoutError, OSError):
                pass
            await asyncio.sleep(0.1)
    raise AssertionError(f"{role} on {port} never became healthy")


def test_i2_hand_started_peers_without_broker_port_serve_valid_pine_card(tmp_path: Path) -> None:
    paths = _paths(tmp_path, "hand1")
    base_port = _free_port_block(3)
    env = minimal_peer_env(paths)
    env["MARKET_BASE_PORT"] = str(base_port)
    procs: list[subprocess.Popen[bytes]] = []

    async def _run() -> None:
        for role in ("mint", "pine", "broker"):
            # The documented CLI-only path: `python -m market peer <role>`, no port flags.
            procs.append(
                subprocess.Popen(  # nosec B603
                    [sys.executable, "-m", "market", "--run", paths.run, "peer", role],
                    cwd=str(REPO_ROOT),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            )
        for role, offset in (("mint", 1), ("pine", 2), ("broker", 0)):
            await _wait_port_healthy(paths, role, base_port + offset)
        client = MarketplaceClient(paths, broker_port=base_port)
        try:
            order = await client.execute_order(
                {"seller_id": "pine", "seller_name": "Pine", "record_id": "P1", "credits": 4},
                required_mode="speakers",
            )
            assert order["seller_id"] == "pine"
            assert "Ana: Doors open." in order["vtt"]
        finally:
            await client.close()

    try:
        asyncio.run(_run())
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.terminate()
        for proc in procs:
            try:
                proc.wait(5.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(2.0)


# --------------------------------------------------------------------------- I3


async def _start_seller(paths: Any, role: str, port: int, *, epoch: str | None = None) -> tuple[web.Application, web.AppRunner]:
    app = create_seller_app(paths, role, broker_port=port - 1, epoch=epoch)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", port, ssl_context=build_server_ssl_context(paths, role))
    await site.start()
    return app, runner


def _sealed_order(
    keys: dict[str, dict[str, bytes]], seller: str, epoch: str, body: dict[str, Any], order_id: str | None = None
) -> tuple[str, dict[str, Any]]:
    oid = order_id or str(uuid4())
    hdr = {
        "v": WIRE_VERSION,
        "buyer": "harbor",
        "seller": seller,
        "epoch": epoch,
        "order_id": oid,
        "direction": "order",
        "suite": SUITE_ID,
        "extension": EXTENSION_URI,
    }
    return oid, wrap_a2a_request(seal_envelope(hdr, body, keys[seller]["order"]))


async def _post_and_open(
    sess: aiohttp.ClientSession,
    port: int,
    keys: dict[str, dict[str, bytes]],
    seller: str,
    epoch: str,
    oid: str,
    req: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    async with sess.post(f"https://127.0.0.1:{port}/a2a", json=req, headers=A2A_HEADERS) as resp:
        status = resp.status
        payload = await resp.json()
    if status != 200:
        return status, payload
    envelope, _meta = unwrap_a2a_response(payload, expected_seller=seller, expected_order_id=oid)
    _hdr, receipt = open_envelope(
        envelope,
        keys[seller]["receipt"],
        expected_seller=seller,
        expected_direction="receipt",
        expected_epoch=epoch,
        expected_order_id=oid,
    )
    return status, receipt


def _mint_body(**overrides: Any) -> dict[str, Any]:
    body = make_order_body(offer_id="M1", credits=2, mode="basic", cues=SAMPLE_CUES)
    body.update(overrides)
    return validate_order_body(body)


def test_i3_seller_declines_duplicate_capacity_and_bad_terms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _paths(tmp_path, "terms1")
    port = _free_port_block(3) + 1
    keys = load_role_keys(paths, "buyer")
    monkeypatch.setattr(peers_mod, "MAX_EPOCH_ORDERS", 4)

    async def _run() -> None:
        app, runner = await _start_seller(paths, "mint", port)
        epoch = app[peers_mod.EPOCH_KEY]
        stats = app[STATS_KEY]
        ctx = build_client_ssl_context(paths, "mint")
        try:
            async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ctx), trust_env=False) as sess:
                # 1. A valid order is served.
                oid, req = _sealed_order(keys, "mint", epoch, _mint_body())
                status, receipt = await _post_and_open(sess, port, keys, "mint", epoch, oid, req)
                assert status == 200 and receipt["status"] == "ok"

                # 2. Same order_id, fresh nonce: declined as duplicate_order (exact delta).
                declined_before = stats["orders_declined"]
                _oid, dup = _sealed_order(keys, "mint", epoch, _mint_body(), order_id=oid)
                status, receipt = await _post_and_open(sess, port, keys, "mint", epoch, oid, dup)
                assert status == 200
                assert receipt["status"] == "declined"
                assert receipt["decline_code"] == "duplicate_order"
                assert stats["orders_declined"] == declined_before + 1

                # 3. Wrong offer for this seller: invalid_terms.
                bad_offer = _mint_body(offer_id="P1")
                oid3, req3 = _sealed_order(keys, "mint", epoch, bad_offer)
                status, receipt = await _post_and_open(sess, port, keys, "mint", epoch, oid3, req3)
                assert (status, receipt["status"], receipt["decline_code"]) == (200, "declined", "invalid_terms")

                # 4. Tampered cue text (well-formed, but not the sample terms): invalid_terms.
                cues = [dict(c) for c in SAMPLE_CUES]
                cues[0]["text"] = "Tampered cue."
                oid4, req4 = _sealed_order(keys, "mint", epoch, _mint_body(cues=cues))
                status, receipt = await _post_and_open(sess, port, keys, "mint", epoch, oid4, req4)
                assert (status, receipt["status"], receipt["decline_code"]) == (200, "declined", "invalid_terms")

                # 5. The epoch holds MAX_EPOCH_ORDERS (=4) distinct orders; the 5th is declined.
                oid5, req5 = _sealed_order(keys, "mint", epoch, _mint_body())
                status, receipt = await _post_and_open(sess, port, keys, "mint", epoch, oid5, req5)
                assert receipt["status"] == "ok"
                oid6, req6 = _sealed_order(keys, "mint", epoch, _mint_body())
                status, receipt = await _post_and_open(sess, port, keys, "mint", epoch, oid6, req6)
                assert (status, receipt["status"], receipt["decline_code"]) == (200, "declined", "epoch_capacity")
        finally:
            await runner.cleanup()

    asyncio.run(_run())


def test_i3_order_sealed_for_old_epoch_rejected_by_restarted_seller(tmp_path: Path) -> None:
    paths = _paths(tmp_path, "epoch1")
    port = _free_port_block(3) + 1
    keys = load_role_keys(paths, "buyer")

    async def _run() -> None:
        app_a, runner_a = await _start_seller(paths, "mint", port)
        epoch_a = app_a[peers_mod.EPOCH_KEY]
        oid, stale_req = _sealed_order(keys, "mint", epoch_a, _mint_body())
        await runner_a.cleanup()

        # Restarted seller on the same port with a fresh epoch B.
        app_b, runner_b = await _start_seller(paths, "mint", port)
        assert app_b[peers_mod.EPOCH_KEY] != epoch_a
        ctx = build_client_ssl_context(paths, "mint")
        try:
            async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ctx), trust_env=False) as sess:
                status, payload = await _post_and_open(sess, port, keys, "mint", epoch_a, oid, stale_req)
                assert status == 400
                assert payload["error"]["reason"] == "epoch_mismatch"
                assert app_b[STATS_KEY]["orders_rejected"] == 1
                assert app_b[STATS_KEY]["orders_ok"] == 0
        finally:
            await runner_b.cleanup()

    asyncio.run(_run())


# --------------------------------------------------------------------------- I4

_SLOW_WORKER = """
import asyncio, os, sys
from market.peers import run_buyer_worker_loop

class SlowService:
    async def ask(self):
        await asyncio.sleep(float(sys.argv[3]))
        return {"stale": "ask"}

    async def buy(self):
        os._exit(3)  # the worker dies mid-request: the parent sees EOF

asyncio.run(run_buyer_worker_loop(int(sys.argv[1]), int(sys.argv[2]), SlowService()))
"""


class _SlowWorkerController(BuyerWorkerController):
    def __init__(self, *args: Any, script: Path, sleep_s: float, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._script = script
        self._sleep_s = sleep_s

    def _worker_argv(self, req_fd: int, resp_fd: int) -> list[str]:
        return [sys.executable, str(self._script), str(req_fd), str(resp_fd), str(self._sleep_s)]


def test_i4_timed_out_worker_is_recycled_and_next_call_gets_its_own_response(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="slow1", env={"APP_STATE_DIR": str(tmp_path / "st")})
    script = tmp_path / "slow_worker.py"
    script.write_text(_SLOW_WORKER, encoding="utf-8")

    async def _run() -> None:
        worker = _SlowWorkerController(
            paths,
            broker_port=1,
            repo_root=REPO_ROOT,
            extra_env={"PYTHONPATH": str(REPO_ROOT)},
            script=script,
            sleep_s=1.5,
            rpc_timeout_s=0.5,
        )
        try:
            pid1 = await worker.start()
            proc1 = worker._proc
            assert proc1 is not None
            with pytest.raises(WireError) as exc:
                await worker.call("ask")
            assert exc.value.code == "memory_timeout"
            # The timed-out worker was killed and reaped, not left running the operation.
            assert proc1.poll() is not None
            # Wait past the point where the stale ask reply would have been written.
            await asyncio.sleep(1.5)
            ping = await worker.call("ping")
            assert "stale" not in ping
            assert ping["status"] == "ok"
            assert ping["pid"] != pid1
            assert ping["pid"] == worker.pid
        finally:
            await worker.stop()

    asyncio.run(_run())


def test_i4_worker_eof_is_reaped_and_respawned(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="eof1", env={"APP_STATE_DIR": str(tmp_path / "st")})
    script = tmp_path / "slow_worker.py"
    script.write_text(_SLOW_WORKER, encoding="utf-8")

    async def _run() -> None:
        worker = _SlowWorkerController(
            paths,
            broker_port=1,
            repo_root=REPO_ROOT,
            extra_env={"PYTHONPATH": str(REPO_ROOT)},
            script=script,
            sleep_s=0.0,
        )
        try:
            pid1 = await worker.start()
            proc1 = worker._proc
            assert proc1 is not None
            with pytest.raises(WireError) as exc:
                await worker.call("buy")
            assert exc.value.code == "worker_unavailable"
            # The dead worker was reaped and marked for respawn.
            assert proc1.poll() == 3
            assert worker.pid is None
            ping = await worker.call("ping")
            assert ping["pid"] != pid1
            assert ping["pid"] == worker.pid
        finally:
            await worker.stop()

    asyncio.run(_run())
