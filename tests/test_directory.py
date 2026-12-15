from __future__ import annotations

import asyncio
import json
from copy import deepcopy
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web

from market.memory import RunPaths, resolve_run_paths
from market.peers import (
    PUBLISHED_KEY, STATS_KEY, TELEMETRY_KEY, MarketplaceClient, PeerCluster,
    create_broker_app, create_seller_app,
)
from market.wire import (
    MAX_WIRE_BYTES, WireError, build_client_ssl_context, build_server_ssl_context,
    crypto_dir, init_run_crypto, make_epoch,
)
from tests.test_peers import _free_port_block, _start_inprocess_cluster, _stop_inprocess_cluster


def test_cluster_respects_provisioned_roles_and_rejects_invalid_manifests(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="roles", env={"APP_STATE_DIR": str(tmp_path)})
    init_run_crypto(paths)
    manifest = crypto_dir(paths) / "crypto_manifest.json"
    data = json.loads(manifest.read_bytes())
    roles = data["roles"]
    ports = PeerCluster(paths).ports_info()
    assert set(ports) == {"pids", *(f"{role}_port" for role in roles)}
    for invalid in (
        '{"roles":["broker","mint","pine","unknown"]}',
        '{"roles":["broker","mint","mint"]}',
        '{"roles":[],"roles":["broker","mint","pine"]}',
    ):
        manifest.write_text(invalid)
        with pytest.raises(WireError) as err:
            PeerCluster(paths)
        assert err.value.code == "invalid_keys"


def test_live_directory_and_sealed_orders_for_every_tier(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="tiers", env={"APP_STATE_DIR": str(tmp_path)})
    init_run_crypto(paths)
    base = _free_port_block(4)

    async def run() -> None:
        cluster = await _start_inprocess_cluster(paths, base, include_oak=True)
        client = MarketplaceClient(paths, broker_port=base)
        try:
            rows = await client.discover()
            assert [(r["seller_id"], r["record_id"], r["mode"], r["credits"]) for r in rows] == [
                ("mint", "M1", "basic", 2),
                ("pine", "P2", "basic", 3),
                ("pine", "P1", "speakers", 4),
                ("oak", "O1", "speakers", 5),
            ]
            for row in rows:
                assert set(row) == {
                    "seller_id", "seller_name", "company", "service", "record_id",
                    "mode", "credits", "description", "card_path", "tags", "deliverable_kind", "label",
                }
                assert row["seller_name"] == row["seller_id"].title()
                assert row["company"] == f"{row['seller_name']} Captions"
                assert row["service"] == "Workshop captions"
                assert row["deliverable_kind"] == "webvtt" and row["label"]
                assert row["card_path"] == f"/agents/{row['seller_id']}/.well-known/agent-card.json"
                assert row["description"] and row["tags"] == ["webvtt", row["mode"]]
                receipt = await client.execute_order(row, required_mode=row["mode"])
                assert receipt["offer_id"] == row["record_id"]
                assert receipt["credits"] == row["credits"]
                assert ("Ana:" in receipt["vtt"]) == (row["mode"] == "speakers")
                assert receipt["badges"]["connection"]["hop2_tls"] == "TLSv1.3"
                assert receipt["badges"]["sealed_message"]["relay_had_keys"] is False

            for terms, mode, code in [
                (rows[1], "speakers", "capability_unsupported"),
                (rows[2], "basic", "capability_unsupported"),
                (dict(rows[1], credits=4), "basic", "price_mismatch"),
                (dict(rows[1], record_id="M1"), "basic", "invalid_terms"),
            ]:
                with pytest.raises(WireError, match=code) as exc:
                    await client.execute_order(terms, required_mode=mode)
                assert exc.value.code == "seller_declined"
        finally:
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(run())


async def _serve(paths: RunPaths, app: web.Application, role: str, port: int) -> web.AppRunner:
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", port, ssl_context=build_server_ssl_context(paths, role))
    await site.start()
    return runner


def test_only_pinned_live_publications_are_listed(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="live", env={"APP_STATE_DIR": str(tmp_path)})
    init_run_crypto(paths)
    base = _free_port_block(3)

    async def run() -> None:
        cluster = await _start_inprocess_cluster(paths, base)
        client = MarketplaceClient(paths, broker_port=base)
        other = MarketplaceClient(paths, broker_port=base)
        try:
            initial = await client.discover()
            assert [r["record_id"] for r in initial] == ["M1", "P2", "P1"]
            telemetry = cluster["broker_app"][TELEMETRY_KEY]
            assert telemetry["directory_hits"] == {"mint": 1, "pine": 1}
            assert telemetry["seller_hits"] == {"mint": 0, "pine": 0}

            # Preserve a valid card, but stop the real process.
            ctx = build_client_ssl_context(paths, "broker")
            async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ctx)) as session:
                async with session.get(f"https://127.0.0.1:{base}{initial[0]['card_path']}") as response:
                    card = await response.json()
            await cluster["runners"][0].cleanup()
            assert [r["record_id"] for r in await other.discover()] == ["P2", "P1"]
            assert telemetry["directory_hits"] == {"mint": 2, "pine": 2}
            with pytest.raises(WireError, match="unavailable"):
                await other.execute_order(initial[0], required_mode="basic")
            assert telemetry["seller_hits"]["mint"] == 1  # only the original card request

            # A pinned endpoint is reachable but changed epoch without publishing.
            card["capabilities"]["extensions"][0]["params"]["epoch"] = make_epoch()
            replacement = web.Application()
            redirect = False
            followed = False

            async def stale(_request: web.Request) -> web.Response:
                if redirect:
                    raise web.HTTPFound("/elsewhere")
                return web.json_response(card)

            async def elsewhere(_request: web.Request) -> web.Response:
                nonlocal followed
                followed = True
                return web.json_response(card)

            replacement.router.add_get("/.well-known/agent-card.json", stale)
            replacement.router.add_get("/elsewhere", elsewhere)
            cluster["runners"][0] = await _serve(paths, replacement, "mint", base + 1)
            assert [r["record_id"] for r in await other.discover()] == ["P2", "P1"]
            with pytest.raises(WireError) as stale_err:
                await client.execute_order(initial[0], required_mode="basic")
            assert stale_err.value.code == "peer_error"
            redirect = True
            assert [r["record_id"] for r in await other.discover()] == ["P2", "P1"]
            assert not followed
            await cluster["runners"][0].cleanup()

            # Re-registration makes a new search valid, but a stale client cannot
            # dispatch to the replacement epoch even if the public terms match.
            fresh = create_seller_app(paths, "mint", broker_port=base)
            cluster["runners"][0] = await _serve(paths, fresh, "mint", base + 1)
            await asyncio.wait_for(fresh[PUBLISHED_KEY].wait(), 3)
            with pytest.raises(WireError) as changed:
                await client.execute_order(initial[0], required_mode="basic")
            assert changed.value.code == "epoch_mismatch"
            assert fresh[STATS_KEY]["orders_ok"] == 0
            assert await client.discover() == initial
            assert (await client.execute_order(initial[0], required_mode="basic"))["credits"] == 2
        finally:
            await client.close()
            await other.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(run())


def test_forged_publications_and_untrusted_card_routes_fail_closed(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="forgery", env={"APP_STATE_DIR": str(tmp_path)})
    init_run_crypto(paths)
    base = _free_port_block(3)

    async def run() -> None:
        cluster = await _start_inprocess_cluster(paths, base)
        client = MarketplaceClient(paths, broker_port=base)
        try:
            origin = f"https://127.0.0.1:{base}"
            ctx = build_client_ssl_context(paths, "broker")
            async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ctx)) as session:
                async with session.get(origin + "/agents/pine/.well-known/agent-card.json") as resp:
                    assert resp.status == 200 and "X-Publication-Digest" not in resp.headers
                    card = await resp.json()
                publish = origin + "/directory/pine"
                proof = {"X-Publication-Proof": "0" * 64}
                async with session.post(publish, json=card) as resp:
                    assert resp.status == 403
                async with session.post(publish, json=card, headers=proof) as resp:
                    assert resp.status == 403  # copied public card with forged proof
                async with session.post(origin + "/directory/unknown", json=card, headers=proof) as resp:
                    assert resp.status == 404

                bad_route = deepcopy(card)
                bad_route["supportedInterfaces"][0]["url"] = "https://outside.invalid/a2a"
                bad_owner = deepcopy(card)
                bad_owner["capabilities"]["extensions"][0]["params"]["seller"] = "mint"
                wrong_terms = deepcopy(card)
                wrong_terms["capabilities"]["extensions"][0]["params"]["tiers"][0]["credits"] = 3.0
                for forged in (bad_route, bad_owner, wrong_terms):
                    with pytest.raises(WireError) as exc:
                        client._validate_agent_card(forged, "pine")
                    assert exc.value.code == "invalid_card"
                    async with session.post(publish, json=forged, headers=proof) as resp:
                        assert resp.status == 400

                headers = {**proof, "Content-Type": "application/json"}
                for payload in (b'{"k":1,"k":1}', b"x" * (MAX_WIRE_BYTES + 1), b"[" * 2000):
                    async with session.post(publish, data=payload, headers=headers) as resp:
                        assert resp.status == 400
            # Failed attempts leave the genuine registration and order counters intact.
            assert [r["record_id"] for r in await client.discover()] == ["M1", "P2", "P1"]
            assert cluster["pine_app"][STATS_KEY]["orders_ok"] == 0
        finally:
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(run())


def test_invalid_directory_never_yields_partial_or_stale_results(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="garbage", env={"APP_STATE_DIR": str(tmp_path)})
    init_run_crypto(paths)
    base = _free_port_block(2)

    async def run() -> None:
        # A broker with no publications never scouts even a configured port.
        app = create_broker_app(paths, seller_ports={"mint": base + 1})
        broker = await _serve(paths, app, "broker", base)
        client = MarketplaceClient(paths, broker_port=base)
        try:
            assert await client.discover() == []
            assert app[TELEMETRY_KEY]["directory_hits"] == {"mint": 0}
        finally:
            await broker.cleanup()
        fake_broker = web.Application()

        async def respond(_request: web.Request) -> web.Response:
            return web.Response(body=payload, content_type="application/json")

        fake_broker.router.add_get("/directory", respond)
        broker = await _serve(paths, fake_broker, "broker", base)
        try:
            for payload in [
                b'{"cards": {}, "cards": {}}',
                b'{"cards": {"mint": null}}',
                b'{"cards": {"stranger": {}}}',
                b'{"cards": []}',
                json.dumps({"cards": {"mint": "x" * MAX_WIRE_BYTES}}).encode(),
            ]:
                with pytest.raises(WireError) as exc:
                    await client.discover()
                assert exc.value.code == "invalid_card"
        finally:
            await client.close()
            await broker.cleanup()

    asyncio.run(run())
