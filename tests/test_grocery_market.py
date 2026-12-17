"""Grocery selling agents on the marketplace: registry, cards, scoped directory, sealed orders, state."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import stat
from pathlib import Path
from typing import Any
from uuid import uuid4

import aiohttp
import pytest
from aiohttp import web
from hypothesis import given, settings, strategies as st

from market.__main__ import run_cli
from market.buyer import (
    KIND_PRODUCTS,
    OFFER_KINDS,
    SELLER_REGISTRY,
    VALID_OFFER_IDS,
    _matches_query,
    _registry_candidate_sellers,
    _search_terms,
)
from market.groceries import (
    GROCERY_SELLERS,
    ITEMS,
    SEED_RE,
    STORES,
    USUAL_LIST,
    flyer,
    quote,
)
from market.memory import (
    GROCERY_ORDERS_FILE,
    MemoryAdapter,
    MemoryError as MarketMemoryError,
    read_grocery_orders,
    record_grocery_delivery,
    resolve_run_paths,
)
from market.peers import (
    CARD_PATH,
    SELLER_OFFSETS,
    STATS_KEY,
    TELEMETRY_KEY,
    MarketplaceClient,
    _agent_card,
    _card_params,
    create_broker_app,
    create_seller_app,
    run_grocery_seed,
)
from market.wire import (
    EXTENSION_URI,
    MAX_WIRE_BYTES,
    SUITE_ID,
    TLS_LEAF_ROLES,
    WIRE_VERSION,
    WireError,
    build_client_ssl_context,
    crypto_dir,
    init_run_crypto,
    load_role_keys,
    make_epoch,
    make_order_body,
    make_receipt_body,
    open_envelope,
    rotate_run_tls,
    seal_envelope,
    unwrap_a2a_response,
    wrap_a2a_request,
    wrap_a2a_response,
)
from tests.test_directory import _serve
from tests.test_peers import _free_port_block, _start_inprocess_cluster, _stop_inprocess_cluster

GROCERY_IDS = ("corner", "greenleaf", "harvest", "valley")


def _paths(tmp_path: Path, run: str = "groc") -> Any:
    return resolve_run_paths(run=run, env={"APP_STATE_DIR": str(tmp_path / "st")})


def test_i1_i2_registry_order_ports_and_offer_ids() -> None:
    assert list(SELLER_REGISTRY) == [
        "mint", "pine", "oak", "cedar", "willow", "corner", "greenleaf", "harvest", "valley",
    ]
    assert {sid: SELLER_OFFSETS[sid] for sid in ("mint", "pine", "oak", "cedar", "willow")} == {
        "mint": 1, "pine": 2, "oak": 3, "cedar": 4, "willow": 5,
    }
    assert {sid: SELLER_OFFSETS[sid] for sid in GROCERY_IDS} == {
        "corner": 6, "greenleaf": 7, "harvest": 8, "valley": 9,
    }
    assert VALID_OFFER_IDS == ("M1", "P2", "P1", "O1", "C1", "C2", "W1", "G1", "G2", "G3", "G4", "G5")
    assert len(set(VALID_OFFER_IDS)) == len(VALID_OFFER_IDS)
    assert KIND_PRODUCTS == {
        "webvtt": "captions",
        "contract_review": "contract_review",
        "grocery_basket": "groceries",
    }
    assert {OFFER_KINDS[o] for o in ("G1", "G2", "G3", "G4", "G5")} == {"grocery_basket"}
    assert TLS_LEAF_ROLES == ("broker", *SELLER_REGISTRY)


def test_c6_canonical_queries_never_cross_products() -> None:
    rows = []
    for sid, seller in SELLER_REGISTRY.items():
        for oid, tier in seller.tiers.items():
            rows.append({
                "seller_id": sid,
                "deliverable_kind": seller.deliverable_kind,
                "company": seller.company,
                "service": seller.service,
                "label": tier.label,
                "mode": tier.mode,
                "description": tier.description,
                "tags": list(tier.tags),
                "record_id": oid,
            })
    queries = {
        "webvtt": ("captions", "basic captions", "workshop captions with speakers"),
        "contract_review": ("contract review", "quick contract review", "full contract review"),
        "grocery_basket": ("groceries", "grocery delivery", "organic groceries", "produce"),
    }
    for expected_kind, qlist in queries.items():
        for q in qlist:
            terms = _search_terms(q)
            matched = [r for r in rows if _matches_query(r, terms)]
            assert matched, f"Expected matches for {q!r}"
            assert {r["deliverable_kind"] for r in matched} == {expected_kind}


def test_init_seed_cli_and_missing_seed_fails_closed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # Invalid seed fails before creating crypto directory.
    bad_paths = _paths(tmp_path, "badseed")
    with pytest.raises(WireError) as exc_bad:
        init_run_crypto(bad_paths, grocery_seed="NOT-HEX")
    assert exc_bad.value.code == "bad_request"
    assert not crypto_dir(bad_paths).exists()

    # Default init writes a valid 16-hex random seed.
    rand_paths = _paths(tmp_path, "randseed")
    res = init_run_crypto(rand_paths)
    assert SEED_RE.fullmatch(res["grocery_seed"]) and res["grocery_seed"] != "demo"
    assert run_grocery_seed(rand_paths) == res["grocery_seed"]

    # CLI init --grocery-seed demo writes "demo", and rotate-tls preserves it.
    demo_paths = _paths(tmp_path, "demoseed")
    adapter = MemoryAdapter(demo_paths)
    rc = run_cli(["init", "--grocery-seed", "demo"], adapter_factory=lambda _r: adapter)
    assert rc == 0
    assert run_grocery_seed(demo_paths) == "demo"
    rotate_run_tls(demo_paths)
    assert run_grocery_seed(demo_paths) == "demo"

    # Combining --grocery-seed and --rotate-tls is an argparse error.
    with pytest.raises(SystemExit) as sys_exit:
        run_cli(["init", "--rotate-tls", "--grocery-seed", "demo"], adapter_factory=lambda _r: adapter)
    assert sys_exit.value.code == 2
    capsys.readouterr()

    # Missing seed in manifest -> invalid_keys everywhere grocery sellers are loaded.
    manifest_path = crypto_dir(demo_paths) / "crypto_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    del manifest["grocery_seed"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(WireError) as e1:
        run_grocery_seed(demo_paths)
    assert e1.value.code == "invalid_keys"
    with pytest.raises(WireError) as e2:
        create_seller_app(demo_paths, "corner", broker_port=9443)
    assert e2.value.code == "invalid_keys"
    with pytest.raises(WireError) as e3:
        create_broker_app(demo_paths, seller_ports={"corner": 9449})
    assert e3.value.code == "invalid_keys"
    with pytest.raises(WireError) as e4:
        MarketplaceClient(demo_paths, broker_port=9443)
    assert e4.value.code == "invalid_keys"


def test_i19_card_shape_strict_numbers_and_i9_directory_size() -> None:
    epoch = make_epoch()
    with pytest.raises(WireError) as exc_noseed:
        _agent_card("greenleaf", 9443, epoch)
    assert exc_noseed.value.code == "invalid_keys"

    card = _agent_card("greenleaf", 9443, epoch, seed="demo")
    params = _card_params(card, "greenleaf", 9443, seed="demo")
    assert params["store"] == {
        "distance_tenths": 11,
        "delivery": 3,
        "items": list(ITEMS),
    }
    assert [t["offer_id"] for t in params["tiers"]] == ["G2", "G3"]
    assert all("credits" not in t and "flyer" in t for t in params["tiers"])

    # Forged float or bool anywhere in params is rejected (I19).
    for mutate in (
        lambda c: c["capabilities"]["extensions"][0]["params"]["tiers"][0]["flyer"][0].__setitem__(0, 7.0),
        lambda c: c["capabilities"]["extensions"][0]["params"]["store"].__setitem__("delivery", 3.0),
        lambda c: c["capabilities"]["extensions"][0]["params"]["store"].__setitem__("distance_tenths", True),
    ):
        forged = copy.deepcopy(card)
        mutate(forged)
        with pytest.raises(WireError) as exc_forged:
            _card_params(forged, "greenleaf", 9443, seed="demo")
        assert exc_forged.value.code == "invalid_card"

    # Caption card with bool/float credits still rejected by _strict_numbers.
    cap_card = _agent_card("mint", 9443, epoch)
    cap_card["capabilities"]["extensions"][0]["params"]["tiers"][0]["credits"] = 2.0
    with pytest.raises(WireError) as exc_cap:
        _card_params(cap_card, "mint", 9443)
    assert exc_cap.value.code == "invalid_card"

    # I9: full 9-card directory at schema maximum (every flyer entry = 20, two digits) stays < 16 KiB.
    cards: dict[str, Any] = {}
    for sid in SELLER_REGISTRY:
        c = _agent_card(sid, 9443, epoch, seed="demo")
        if SELLER_REGISTRY[sid].deliverable_kind == "grocery_basket":
            for t in c["capabilities"]["extensions"][0]["params"]["tiers"]:
                t["flyer"] = [[20] * len(ITEMS) for _ in range(4)]
        cards[sid] = c
    encoded = json.dumps({"cards": cards}, separators=(",", ":")).encode("utf-8")
    assert len(encoded) < MAX_WIRE_BYTES


def test_order_state_read_write_and_permissions(tmp_path: Path) -> None:
    paths = _paths(tmp_path, "orderstate")
    assert read_grocery_orders(paths) == {"delivered": 0, "last_items": ()}

    s1 = record_grocery_delivery(paths, ["apples", "spinach", "apples"])
    assert s1 == {"delivered": 1, "last_items": ("spinach", "apples")}
    assert read_grocery_orders(paths) == s1
    order_file = paths.run_dir / GROCERY_ORDERS_FILE
    assert stat.S_IMODE(order_file.stat().st_mode) == 0o600

    s2 = record_grocery_delivery(paths, list(USUAL_LIST) + ["avocados"])
    assert s2["delivered"] == 2
    assert len(s2["last_items"]) == 8

    # Group-readable file refused.
    os.chmod(order_file, 0o640)
    with pytest.raises(MarketMemoryError) as exc_mode:
        read_grocery_orders(paths)
    assert exc_mode.value.code == "invalid_readiness"
    os.chmod(order_file, 0o600)

    # Corrupted payload refused.
    order_file.write_text(json.dumps({"delivered": True, "last_items": []}), encoding="utf-8")
    with pytest.raises(MarketMemoryError) as exc_bad:
        read_grocery_orders(paths)
    assert exc_bad.value.code == "invalid_readiness"

    # Non-canonical item order refused.
    order_file.write_text(json.dumps({"delivered": 1, "last_items": ["apples", "spinach"]}), encoding="utf-8")
    with pytest.raises(MarketMemoryError) as exc_order:
        read_grocery_orders(paths)
    assert exc_order.value.code == "invalid_readiness"

    # Symlink refused.
    target = tmp_path / "real.json"
    target.write_text(json.dumps({"delivered": 0, "last_items": []}), encoding="utf-8")
    order_file.unlink()
    order_file.symlink_to(target)
    with pytest.raises(MarketMemoryError) as exc_link:
        read_grocery_orders(paths)
    assert exc_link.value.code == "invalid_readiness"


def test_scoped_directory_i3_changed_flyer_and_e2e_sealed_grocery_orders(tmp_path: Path) -> None:
    paths = _paths(tmp_path, "groce2e")
    init_run_crypto(paths, grocery_seed="demo")
    base = _free_port_block(6)

    async def _run() -> None:
        cluster = await _start_inprocess_cluster(paths, base, sellers=("mint", *GROCERY_IDS))
        client = MarketplaceClient(paths, broker_port=base)
        try:
            # Scoped directory returns only requested sellers and updates telemetry only for them.
            telemetry = cluster["broker_app"][TELEMETRY_KEY]
            g_rows = await client.discover(sellers=GROCERY_IDS)
            assert [r["record_id"] for r in g_rows] == ["G1", "G2", "G3", "G4", "G5"]
            assert all("credits" not in r and "flyer" in r and "store" in r for r in g_rows)
            assert telemetry["directory_hits"]["mint"] == 0
            assert all(telemetry["directory_hits"][sid] == 1 for sid in GROCERY_IDS)

            # Empty sellers list makes zero network calls.
            before_reqs = telemetry["request_count"]
            assert await client.discover(sellers=[]) == []
            assert telemetry["request_count"] == before_reqs

            # Unscoped directory puts priced rows before grocery rows (V4).
            all_rows = await client.discover()
            assert [r["record_id"] for r in all_rows] == ["M1", "G1", "G2", "G3", "G4", "G5"]

            # Bad ?sellers queries return HTTP 400 invalid_card.
            ctx = build_client_ssl_context(paths, "broker")
            async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ctx)) as session:
                for qs in ("", "unknown", "corner,corner", "corner&sellers=greenleaf"):
                    async with session.get(f"https://127.0.0.1:{base}/directory?sellers={qs}") as resp:
                        assert resp.status == 400
                        body = await resp.json()
                        assert body["error"]["reason"] == "invalid_card"

            # End-to-end sealed orders for every grocery offer G1..G5.
            g_rows = await client.discover(sellers=GROCERY_IDS)
            for row in g_rows:
                q = quote(row["flyer"], row["store"]["delivery"], 1, USUAL_LIST)
                selected = {**row, "quote": q.to_dict()}
                order = await client.execute_order(selected, required_mode=row["mode"])
                assert order["offer_id"] == row["record_id"]
                assert order["deliverable_kind"] == "grocery_basket"
                assert "credits" not in order
                assert order["basket"] == {
                    "week": 1,
                    "lines": [[item, price] for item, price in q.lines],
                    "delivery": q.delivery,
                    "total": q.total,
                }
                assert "credit" not in order["receipt_text"].casefold()
                assert order["badges"]["connection"]["hop1_tls"] == "TLSv1.3"
                assert order["badges"]["connection"]["hop2_tls"] == "TLSv1.3"
                assert order["badges"]["sealed_message"]["relay_had_keys"] is False

            # Seller declines with well-formed grocery bodies (F5):
            # 1. price_mismatch (total +/- 1)
            g3 = next(r for r in g_rows if r["record_id"] == "G3")
            q3 = quote(g3["flyer"], g3["store"]["delivery"], 2, USUAL_LIST + ("avocados",))
            bad_total = q3.to_dict()
            bad_total["total"] = q3.total - 1
            with pytest.raises(WireError, match="price_mismatch") as exc_pm:
                await client.execute_order({**g3, "quote": bad_total}, required_mode="organic")
            assert exc_pm.value.code == "seller_declined"

            # 2. invalid_terms (out-of-stock item: avocados at Harvest G4)
            g4 = next(r for r in g_rows if r["record_id"] == "G4")
            bad_stock_quote = {
                "week": 2,
                "items": ["spinach", "avocados"],
                "missing": [],
                "lines": [["spinach", 8], ["avocados", 5]],
                "subtotal": 13,
                "delivery": 5,
                "total": 18,
            }
            with pytest.raises(WireError, match="invalid_terms") as exc_oos:
                await client.execute_order({**g4, "quote": bad_stock_quote}, required_mode="organic")
            assert exc_oos.value.code == "seller_declined"

            # 3. capability_unsupported (mode mismatch: G1 ordered as organic)
            g1 = next(r for r in g_rows if r["record_id"] == "G1")
            q1 = quote(g1["flyer"], g1["store"]["delivery"], 1, USUAL_LIST)
            with pytest.raises(WireError, match="capability_unsupported") as exc_mode:
                await client.execute_order({**g1, "quote": q1.to_dict()}, required_mode="organic")
            assert exc_mode.value.code == "seller_declined"

            # Verify directly that a seller's declined grocery receipt has basket=None and NO credits.
            buyer_keys = load_role_keys(paths, "buyer")
            corner_epoch = client._discovered_epochs["corner"]
            order_id = str(uuid4())
            hdr = {
                "v": WIRE_VERSION, "buyer": "harbor", "seller": "corner",
                "epoch": corner_epoch, "order_id": order_id, "direction": "order",
                "suite": SUITE_ID, "extension": EXTENSION_URI,
            }
            order_body = make_order_body(
                offer_id="G1", mode="conventional",
                basket={"week": 1, "items": list(USUAL_LIST), "total": 99},
            )
            env = seal_envelope(hdr, order_body, buyer_keys["corner"]["order"])
            async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ctx)) as session:
                async with session.post(
                    f"https://127.0.0.1:{base}/agents/corner/a2a",
                    json=wrap_a2a_request(env),
                    headers={"A2A-Version": "1.0", "A2A-Extensions": EXTENSION_URI},
                ) as resp:
                    assert resp.status == 200
                    rec_env, _ = unwrap_a2a_response(await resp.json(), expected_seller="corner", expected_order_id=order_id)
                    _, rec = open_envelope(
                        rec_env, buyer_keys["corner"]["receipt"],
                        expected_seller="corner", expected_direction="receipt",
                        expected_epoch=corner_epoch, expected_order_id=order_id,
                    )
                    assert rec["status"] == "declined"
                    assert rec["decline_code"] == "price_mismatch"
                    assert rec["basket"] is None
                    assert "credits" not in rec

            # I3: changed flyer on seller card drops seller from /directory.
            # Stop corner runner and replace with one serving a mutated flyer.
            corner_runner_idx = list(cluster["seller_order"]).index("corner")
            corner_card = _agent_card("corner", base, corner_epoch, seed="demo")
            corner_card["capabilities"]["extensions"][0]["params"]["tiers"][0]["flyer"][0][0] = 19
            await cluster["runners"][corner_runner_idx].cleanup()
            mutated = web.Application()

            async def _mutated_card(_req: web.Request) -> web.Response:
                return web.json_response(corner_card)

            mutated.router.add_get(CARD_PATH, _mutated_card)
            cluster["runners"][corner_runner_idx] = await _serve(
                paths, mutated, "corner", cluster["corner_port"]
            )
            after_rows = await client.discover(sellers=GROCERY_IDS)
            assert [r["record_id"] for r in after_rows] == ["G2", "G3", "G4", "G5"]
        finally:
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(_run())


def test_tampered_grocery_receipt_basket_rejected(tmp_path: Path) -> None:
    paths = _paths(tmp_path, "tamper")
    init_run_crypto(paths, grocery_seed="demo")
    base = _free_port_block(3)

    async def _run() -> None:
        epoch = make_epoch()
        card = _agent_card("corner", base, epoch, seed="demo")
        seller_keys = load_role_keys(paths, "corner")["corner"]

        # Fake broker serving corner's valid card, but forging a valid-schema receipt with a different line price.
        broker = web.Application()

        async def _dir_handler(_r: web.Request) -> web.Response:
            return web.json_response({"cards": {"corner": card}})

        async def _card_handler(_r: web.Request) -> web.Response:
            return web.json_response(card)

        broker.router.add_get("/directory", _dir_handler)
        broker.router.add_get(f"/agents/corner{CARD_PATH}", _card_handler)

        async def handle_a2a(request: web.Request) -> web.Response:
            payload = await request.json()
            env = payload["params"]["message"]["parts"][0]["data"]
            hdr, order = open_envelope(
                env, seller_keys["order"],
                expected_seller="corner", expected_direction="order", expected_epoch=epoch,
            )
            # Valid schema (total == sum(lines) + delivery) but wrong price for spinach (7 vs 6)!
            tampered_basket = {
                "week": 1,
                "lines": [["spinach", 7]],
                "delivery": 7,
                "total": 14,
            }
            rec_body = make_receipt_body(
                status="ok", order_id=hdr["order_id"], offer_id=order["offer_id"],
                mode=order["mode"], basket=tampered_basket,
            )
            rec_hdr = {
                "v": WIRE_VERSION, "buyer": "harbor", "seller": "corner",
                "epoch": epoch, "order_id": hdr["order_id"], "direction": "receipt",
                "suite": SUITE_ID, "extension": EXTENSION_URI,
            }
            sealed = seal_envelope(rec_hdr, rec_body, seller_keys["receipt"])
            return web.json_response(wrap_a2a_response(sealed))

        broker.router.add_post("/agents/corner/a2a", handle_a2a)
        runner = await _serve(paths, broker, "broker", base)
        client = MarketplaceClient(paths, broker_port=base)
        try:
            rows = await client.discover(sellers=("corner",))
            row = rows[0]
            q = quote(row["flyer"], row["store"]["delivery"], 1, ["spinach"])
            with pytest.raises(WireError) as exc:
                await client.execute_order({**row, "quote": q.to_dict()}, required_mode="conventional")
            assert exc.value.code == "invalid_receipt"
        finally:
            await client.close()
            await runner.cleanup()

    asyncio.run(_run())


_VOCAB = sorted(
    {
        word
        for seller in SELLER_REGISTRY.values()
        for tier in seller.tiers.values()
        for word in _search_terms(
            " ".join([seller.company, seller.service, tier.label, tier.description, *tier.tags])
        )
    }
)


@settings(max_examples=100, deadline=None)
@given(words=st.lists(st.sampled_from(_VOCAB), min_size=1, max_size=3))
def test_property_i20_registry_prematch_equals_live_match(words: list[str]) -> None:
    query = " ".join(words)
    terms = _search_terms(query)
    epoch = make_epoch()

    # Registry pre-match (production helper).
    pre_sellers = set(_registry_candidate_sellers(terms))

    # Live match over exact cards built by _agent_card.
    live_sellers = set()
    for sid in SELLER_REGISTRY:
        card = _agent_card(sid, 9443, epoch, seed="demo")
        params = _card_params(card, sid, 9443, seed="demo")
        for tier, skill in zip(params["tiers"], card["skills"], strict=True):
            row = {
                "company": params["company"],
                "service": params["service"],
                "label": skill["name"],
                "mode": tier["mode"],
                "description": skill["description"],
                "tags": skill["tags"],
            }
            if _matches_query(row, terms):
                live_sellers.add(sid)

    assert pre_sellers == live_sellers
