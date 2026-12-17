"""Contract review sellers on the same marketplace: directory, search, ranking, sealed orders."""

from __future__ import annotations

import asyncio
import copy
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from market.buyer import (
    EvidenceError,
    OFFER_KINDS,
    SELLER_REGISTRY,
    BuyerService,
    _matches_query,
    _search_terms,
)
from market.contract_review import (
    CONTRACT_COMPANIES,
    CONTRACT_SELLERS,
    load_sample_contract,
    review_contract,
)
from market.groceries import GROCERY_SELLERS, ITEMS as GROCERY_ITEMS, STORES as GROCERY_STORES, flyer as grocery_flyer
from market.memory import MemoryAdapter, resolve_run_paths
from market.peers import MarketplaceClient, create_broker_app, create_seller_app
from market.wire import (
    WireError,
    init_run_crypto,
    make_order_body,
    make_receipt_body,
    validate_order_body,
    validate_receipt_body,
)
from tests.test_matching import _tier
from tests.test_memory import FakeCogneeSDK, _write_seed_files
from tests.test_peers import _free_port_block, _stop_inprocess_cluster

CONTRACT_IDS = {"cedar", "willow"}
GROCERY_IDS = set(GROCERY_SELLERS)


def _rows_from_registry(seed: str = "demo") -> list[dict[str, Any]]:
    rows = []
    for sid, seller in SELLER_REGISTRY.items():
        is_grocery = seller.deliverable_kind == "grocery_basket"
        for offer_id, tier in seller.tiers.items():
            row: dict[str, Any] = {
                "seller_id": sid, "seller_name": sid.title(), "company": seller.company,
                "service": seller.service, "deliverable_kind": seller.deliverable_kind,
                "label": tier.label, "record_id": offer_id, "mode": tier.mode,
                "description": tier.description,
                "card_path": f"/agents/{sid}/.well-known/agent-card.json", "tags": list(tier.tags),
            }
            if is_grocery:
                store = GROCERY_STORES[sid]
                row["store"] = {
                    "distance_tenths": store.distance_tenths,
                    "delivery": store.delivery,
                    "items": list(GROCERY_ITEMS),
                }
                row["flyer"] = [list(r) for r in grocery_flyer(seed, offer_id)]
            else:
                row["credits"] = tier.credits
            rows.append(row)
    return rows


def _matching(query: str) -> set[str]:
    terms = _search_terms(query)
    return {row["seller_id"] for row in _rows_from_registry() if _matches_query(row, terms)}


def test_registry_lists_contract_sellers_after_the_caption_sellers() -> None:
    assert list(SELLER_REGISTRY)[:5] == ["mint", "pine", "oak", "cedar", "willow"]
    assert list(SELLER_REGISTRY)[5:] == ["corner", "greenleaf", "harvest", "valley"]
    assert set(SELLER_REGISTRY) - {"mint", "pine", "oak"} == CONTRACT_IDS | GROCERY_IDS
    assert CONTRACT_IDS == set(CONTRACT_SELLERS)
    for sid in CONTRACT_IDS:
        seller = SELLER_REGISTRY[sid]
        assert seller.company == CONTRACT_COMPANIES[sid]
        assert seller.service == "Contract review"
        assert seller.deliverable_kind == "contract_review"
        for offer_id, tier in seller.tiers.items():
            mode, credits, description = CONTRACT_SELLERS[sid][offer_id]
            assert (tier.mode, tier.credits, tier.description) == (mode, credits, description)
            assert tier.label in ("Quick risk scan", "Full clause review")
            assert OFFER_KINDS[offer_id] == "contract_review"
    assert {OFFER_KINDS[o] for o in ("M1", "P1", "P2", "O1")} == {"webvtt"}


@pytest.mark.parametrize("query, expected", [
    ("contract review", CONTRACT_IDS),
    ("review my NDA", CONTRACT_IDS),
    ("contract", CONTRACT_IDS),
    ("full clause review", {"cedar", "willow"}),
    ("quick risk scan", {"cedar"}),
    ("captions for a workshop", {"mint", "pine", "oak"}),
    ("workshop subtitles", {"mint", "pine", "oak"}),
    ("boba tea nearby", set()),
])
def test_search_finds_the_right_product(query: str, expected: set[str]) -> None:
    assert _matching(query) == expected


def _contract_tier(offer_id: str) -> dict[str, Any]:
    return next(r for r in _rows_from_registry() if r["record_id"] == offer_id)


CONTRACTS_FILE = Path(__file__).resolve().parent.parent / "data" / "contracts.txt"


def _market(tmp_path: Path, contracts: Path = CONTRACTS_FILE) -> tuple[BuyerService, AsyncMock]:
    sdk = FakeCogneeSDK()
    paths = resolve_run_paths(run="contracts", env={"APP_STATE_DIR": str(tmp_path / "state")})
    client = AsyncMock()
    client.discover.return_value = [
        _tier("M1", "Mint", "basic", 2),
        _contract_tier("C1"), _contract_tier("C2"), _contract_tier("W1"),
    ]
    client.execute_order.return_value = {"order_elapsed_ms": 4.0}
    adapter = MemoryAdapter(paths, sdk=sdk)
    asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))
    asyncio.run(adapter.load_contracts(contracts))
    return BuyerService(adapter, client=client), client


@pytest.fixture
def market(tmp_path: Path) -> tuple[BuyerService, AsyncMock]:
    return _market(tmp_path)


def test_contract_search_ranks_under_the_recalled_contract_brief(market) -> None:
    service, _client = market
    result = asyncio.run(service.search("contract review"))
    offers = result["decision"]["offers"]
    assert [o["record_id"] for o in offers] == ["C1", "W1", "C2"]
    assert all(o["eligible"] for o in offers)
    assert result["decision"]["selected"]["record_id"] == "C1"
    assert result["decision"]["product"] == "contract_review"
    assert result["job"]["title"] == "Harbor contract review"
    assert result["job"]["budget_cap"] == 6
    assert "Selected Cedar at 3 credits for a Quick risk scan." == result["decision"]["summary"]
    rule_step = result["timeline"][1]
    assert "budget cap 6 credits" in rule_step["detail"]
    # Every contract tier text comes from the recalled Cognee bulletin.
    assert {o["text"] for o in offers} == set(CONTRACTS_FILE.read_text().splitlines()[:3])


def test_contract_purchase_orders_the_exact_tier(market) -> None:
    service, client = market
    result = asyncio.run(service.purchase("contract review", "W1"))
    assert result["decision"]["selected"]["record_id"] == "W1"
    sent, kwargs = client.execute_order.call_args
    assert sent[0]["record_id"] == "W1" and kwargs == {"required_mode": "full"}


def test_contract_tier_over_the_brief_cap_is_refused(tmp_path: Path) -> None:
    tight = tmp_path / "contracts.txt"
    tight.write_text(
        CONTRACTS_FILE.read_text().replace("within 6 credits", "within 4 credits"), encoding="utf-8"
    )
    service, client = _market(tmp_path, tight)
    result = asyncio.run(service.search("full clause review"))
    assert result["decision"]["selected"] is None
    assert {o["status_label"] for o in result["decision"]["offers"]} == {"Over budget"}
    refused = asyncio.run(service.purchase("full clause review", "W1"))
    assert refused["decision"]["selected"] is None
    client.execute_order.assert_not_called()


def test_live_card_cannot_override_the_recalled_contract_bulletin(market) -> None:
    service, client = market
    client.discover.return_value = [dict(_contract_tier("W1"), credits=2)]
    with pytest.raises(EvidenceError) as err:
        asyncio.run(service.search("contract review"))
    assert err.value.code == "conflicting_evidence"


def test_caption_search_is_unchanged_when_contract_sellers_are_live(market) -> None:
    service, _client = market
    result = asyncio.run(service.search("captions for a workshop"))
    assert [o["record_id"] for o in result["decision"]["offers"]] == ["M1"]
    assert result["decision"]["product"] == "captions"
    assert result["job"]["title"] == "Harbor Workshop Captions"


def test_cutoff_refuses_contract_search_with_no_seller_traffic(market) -> None:
    service, client = market
    service.set_cutoff(True)
    with pytest.raises(Exception) as err:
        asyncio.run(service.search("contract review"))
    assert getattr(err.value, "code", None) == "memory_disconnected"
    client.discover.assert_not_called()
    client.execute_order.assert_not_called()


# --- wire -------------------------------------------------------------------------------

def _contract_order() -> dict[str, Any]:
    return make_order_body(offer_id="W1", credits=5, mode="full", contract=load_sample_contract())


def test_contract_order_and_receipt_bodies_are_strict() -> None:
    order = _contract_order()
    assert order["format"] == "contract_review" and "cues" not in order
    for mutate in (
        lambda b: b.update(format="webvtt"),
        lambda b: b.update(offer_id="M1"),
        lambda b: b.update(mode="speakers"),
        lambda b: b.update(contract=""),
        lambda b: b.update(contract="x" * 9000),
        lambda b: b.update(cues=[]),
        lambda b: b.pop("contract"),
    ):
        body = copy.deepcopy(order)
        mutate(body)
        with pytest.raises(WireError):
            validate_order_body(body)
    # Caption orders cannot claim a contract-review offer.
    with pytest.raises(WireError):
        make_order_body(offer_id="C1", credits=3, mode="basic", cues=[])

    review = review_contract(load_sample_contract(), "full")
    receipt = make_receipt_body(
        status="ok", order_id="7d0b4c4e-0d7e-4a63-9a39-8a0f2b6c2d11", offer_id="W1",
        credits=5, mode="full", review=review,
    )
    assert receipt["format"] == "contract_review" and receipt["review"] == review and "vtt" not in receipt
    for mutate in (
        lambda b: b.update(review=None),
        lambda b: b.update(vtt="WEBVTT"),
        lambda b: b["review"].update(tier="scan"),
        lambda b: b.update(decline_code="invalid_terms"),
    ):
        body = copy.deepcopy(receipt)
        mutate(body)
        with pytest.raises(WireError):
            validate_receipt_body(body)
    declined = make_receipt_body(
        status="declined", order_id="7d0b4c4e-0d7e-4a63-9a39-8a0f2b6c2d11", offer_id="C1",
        credits=3, mode="scan", decline_code="price_mismatch",
    )
    assert declined["review"] is None


# --- end to end through broker, TLS 1.3 and sealed AES-256-GCM ---------------------------

async def _start(paths: Any, base: int) -> dict[str, Any]:
    from aiohttp import web

    from market.peers import PUBLISHED_KEY
    from market.wire import build_server_ssl_context

    sellers = {"mint": base + 1, "cedar": base + 2, "willow": base + 3}
    apps = {sid: create_seller_app(paths, sid, broker_port=base) for sid in sellers}
    apps["broker"] = create_broker_app(paths, seller_ports=sellers)
    ports = {**sellers, "broker": base}
    runners = {role: web.AppRunner(app, access_log=None) for role, app in apps.items()}
    for role in ("broker", *sellers):
        await runners[role].setup()
        await web.TCPSite(
            runners[role], "127.0.0.1", ports[role], ssl_context=build_server_ssl_context(paths, role)
        ).start()
    async with asyncio.timeout(5):
        await asyncio.gather(*(apps[sid][PUBLISHED_KEY].wait() for sid in sellers))
    return {"runners": list(runners.values()), **{f"{r}_app": a for r, a in apps.items()}}


def test_contract_review_is_delivered_sealed_end_to_end(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="contracte2e", env={"APP_STATE_DIR": str(tmp_path)})
    init_run_crypto(paths)
    base = _free_port_block(4)
    sample = load_sample_contract()

    async def run() -> None:
        cluster = await _start(paths, base)
        client = MarketplaceClient(paths, broker_port=base)
        try:
            rows = await client.discover()
            contract_rows = [r for r in rows if r["deliverable_kind"] == "contract_review"]
            assert [(r["seller_id"], r["record_id"], r["mode"], r["credits"]) for r in contract_rows] == [
                ("cedar", "C1", "scan", 3), ("willow", "W1", "full", 5), ("cedar", "C2", "full", 6),
            ]
            for row in contract_rows:
                assert row["company"] == CONTRACT_COMPANIES[row["seller_id"]]
                assert row["service"] == "Contract review"
                order = await client.execute_order(row, required_mode=row["mode"])
                assert order["deliverable_kind"] == "contract_review"
                assert order["review"] == review_contract(sample, row["mode"])
                assert order["review_text"].startswith(order["review"]["tier_name"])
                assert f"Reviewed by {row['company']}" in order["review_text"]
                assert "vtt" not in order and "cue_previews" not in order
                assert order["badges"]["sealed_message"]["relay_had_keys"] is False
                assert order["badges"]["connection"]["hop1_tls"] == "TLSv1.3"
                assert order["badges"]["connection"]["hop2_tls"] == "TLSv1.3"
            # A seller cannot be asked for a tier it does not sell.
            with pytest.raises(WireError) as err:
                await client.execute_order(dict(contract_rows[0], record_id="C1"), required_mode="full")
            assert err.value.code == "seller_declined"
            # Captions still work alongside.
            mint = next(r for r in rows if r["seller_id"] == "mint")
            caption = await client.execute_order(mint, required_mode="basic")
            assert caption["vtt"].startswith("WEBVTT")
        finally:
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(run())


def test_buyer_rejects_a_review_that_does_not_match_the_contract(tmp_path: Path, monkeypatch) -> None:
    paths = resolve_run_paths(run="contracttamper", env={"APP_STATE_DIR": str(tmp_path)})
    init_run_crypto(paths)
    base = _free_port_block(4)

    def lying_review(text: str, tier: str) -> dict[str, Any]:
        review = review_contract(text, tier)
        review["findings"] = review["findings"][1:]
        review["counts"] = {
            r: sum(1 for f in review["findings"] if f["risk"] == r) for r in ("high", "medium", "low")
        }
        return review

    async def run() -> None:
        cluster = await _start(paths, base)
        client = MarketplaceClient(paths, broker_port=base)
        try:
            rows = await client.discover()
            row = next(r for r in rows if r["record_id"] == "W1")
            monkeypatch.setattr("market.peers.review_contract", lying_review)
            with pytest.raises(WireError) as err:
                await client.execute_order(row, required_mode="full")
            assert err.value.code == "invalid_receipt"
        finally:
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(run())
