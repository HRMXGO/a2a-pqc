"""Offline contract for live discovery, ranking and explicit tier purchases."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from market.buyer import BuyerService, EvidenceError, OFFERS_DATASET, RULES_DATASET
from market.memory import MemoryAdapter, MemoryError, resolve_run_paths
from tests.test_memory import FakeCogneeSDK, _write_seed_files

QUERY = "captions for a workshop"


def _tier(offer_id: str, name: str, mode: str, credits: int) -> dict[str, Any]:
    return {
        "record_id": offer_id,
        "seller_id": name.lower(),
        "seller_name": name,
        "company": f"{name} Captions",
        "service": "Workshop captions",
        "description": f"{name} {mode} captions",
        "mode": mode,
        "credits": credits,
        "card_path": f"/agents/{name.lower()}/.well-known/agent-card.json",
        "tags": ["webvtt", mode],
    }


@pytest.fixture
def marketplace(tmp_path: Path) -> tuple[BuyerService, FakeCogneeSDK, AsyncMock]:
    sdk = FakeCogneeSDK()
    paths = resolve_run_paths(run="matching", env={"APP_STATE_DIR": str(tmp_path / "state")})
    adapter = MemoryAdapter(paths, sdk=sdk)
    client = AsyncMock()
    client.discover.return_value = [
        _tier("O1", "Oak", "speakers", 5),
        _tier("P1", "Pine", "speakers", 4),
        _tier("M1", "Mint", "basic", 2),
        _tier("P2", "Pine", "basic", 3),
    ]
    client.execute_order.return_value = {"order_elapsed_ms": 8.5}
    service = BuyerService(adapter, client=client)
    asyncio.run(service.load(*_write_seed_files(tmp_path)))
    sdk.recall_calls.clear()
    return service, sdk, client


@pytest.mark.parametrize("query", [
    QUERY, "captions for a workshop recording", "captions for workshop recordings",
    "Caption my workshop", "WebVTT", "workshop subtitles",
])
def test_search_scores_live_tiers_and_keeps_memory_evidence(marketplace, query: str) -> None:
    service, sdk, client = marketplace
    result = asyncio.run(service.search(query))
    assert result["query"] == query
    assert result["action"] == "search"
    assert result["status"] == "selected"
    assert result["decision"]["selected"]["record_id"] == "M1"
    offers = result["decision"]["offers"]
    assert [(o["record_id"], o["score"]) for o in offers] == [
        ("M1", 100), ("P2", 98), ("P1", 96), ("O1", 94),
    ]
    assert offers[1]["breakdown"] == {"style": 40, "budget": 40, "price": 18}
    assert offers[1]["company"] == "Pine Captions"
    assert offers[1]["card_path"] == "/agents/pine/.well-known/agent-card.json"
    assert all(o["eligible"] and o["exclusion_reason"] is None for o in offers)
    assert [o["record_id"] for o in offers if o["selected"]] == ["M1"]
    assert {r["record_id"] for r in result["evidence"]["excerpts"]} == {"M1", "P1", "B1"}
    assert result["evidence"]["graph_links"]
    assert result["timing_ms"]["recall_ms"] >= 0
    assert set(sdk.recall_calls[0]["dataset_ids"]) == {
        sdk.datasets_by_name[name] for name in (OFFERS_DATASET, RULES_DATASET)
    }
    client.discover.assert_awaited_once_with(sellers=["mint", "pine", "oak"])
    client.execute_order.assert_not_awaited()


@pytest.mark.parametrize(("offer_id", "mode"), [("P2", "basic"), ("P1", "speakers"), ("O1", "speakers")])
def test_purchase_orders_the_exact_tier_after_new_recall_and_discovery(
    marketplace, offer_id: str, mode: str,
) -> None:
    service, sdk, client = marketplace
    asyncio.run(service.search(QUERY))
    sdk.recall_calls.clear()
    result = asyncio.run(service.purchase(QUERY, offer_id))
    assert result["query"] == QUERY
    assert result["action"] == "purchase"
    assert result["order"] == client.execute_order.return_value
    decision = result["decision"]
    assert decision["effective_rule"] == {"mode": "basic", "cap": 5}
    assert decision["selected"]["record_id"] == offer_id
    assert [o["record_id"] for o in decision["offers"] if o["selected"]] == [offer_id]
    assert len(decision["excluded"]) == 3
    client.execute_order.assert_awaited_once_with(decision["selected"], required_mode=mode)
    assert sdk.recall_calls[0]["query_type"] == "CHUNKS"
    assert client.discover.await_count == 2


def test_saved_correction_restricts_existing_selection_and_reranks_the_live_tiers(marketplace) -> None:
    service, _, client = marketplace
    asyncio.run(service.search(QUERY))
    asyncio.run(service.feedback("speakers", 4))
    for offer_id in ("M1", "P2", "O1"):
        result = asyncio.run(service.purchase(QUERY, offer_id))
        assert result["status"] == "refused" and "order" not in result
        assert result["decision"]["selected"] is None
        assert not any(o["selected"] for o in result["decision"]["offers"])
    client.execute_order.assert_not_awaited()
    decision = asyncio.run(service.search(QUERY))["decision"]
    assert decision["effective_rule"] == {"mode": "speakers", "cap": 4}
    assert [r["record_id"] for r in decision["rules"]] == ["B1", "F1"]
    assert decision["selected"]["record_id"] == "P1"
    assert [(o["record_id"], o["score"]) for o in decision["offers"]] == [
        ("P1", 96), ("M1", 60), ("P2", 58), ("O1", 54),
    ]
    assert decision["offers"][1]["status_label"] == "Missing speaker names"
    assert decision["offers"][-1]["status_label"] == "Over budget"
    assert all(o["exclusion_reason"] for o in decision["offers"] if not o["eligible"])


def test_no_eligible_tier_under_tight_cap(marketplace) -> None:
    service, _, client = marketplace
    asyncio.run(service.feedback("speakers", 3))
    result = asyncio.run(service.search(QUERY))
    assert result["status"] == "refused"
    assert result["reason_code"] == "no_eligible_seller"
    assert result["decision"]["selected"] is None
    assert not any(o["eligible"] for o in result["decision"]["offers"])
    client.execute_order.assert_not_awaited()


def test_disappearing_tier_is_not_replaced_by_another_offer_from_the_same_seller(marketplace) -> None:
    service, _, client = marketplace
    asyncio.run(service.search(QUERY))
    client.discover.return_value = [_tier("P2", "Pine", "basic", 3)]
    result = asyncio.run(service.purchase(QUERY, "P1"))
    assert result["status"] == "refused"
    assert result["decision"]["selected"] is None
    assert result["decision"]["offers"][0]["score"] == 100
    client.discover.return_value = []
    assert asyncio.run(service.search(QUERY))["status"] == "empty"
    client.execute_order.assert_not_awaited()


@pytest.mark.parametrize("query", [
    "boba tea nearby", "workshop catering", "caption a photo", "chapters", "translate subtitles",
])
def test_unrelated_request_cannot_be_purchased_with_a_known_offer_id(marketplace, query: str) -> None:
    service, sdk, client = marketplace
    assert asyncio.run(service.search(query)) == {"status": "empty", "query": query, "offers": []}
    assert sdk.recall_calls == []
    result = asyncio.run(service.purchase(query, "M1"))
    assert result["status"] == "refused" and "order" not in result
    assert sdk.recall_calls[0]["query_type"] == "CHUNKS"
    client.execute_order.assert_not_awaited()


def test_search_uses_live_service_description_and_tags(marketplace) -> None:
    from market.buyer import _matches_query, _search_terms

    service, _, client = marketplace
    first, second = client.discover.return_value[:2]
    # Live matching checks service, description and tags directly.
    synthetic = [
        {**first, "service": "Reception", "description": "Entrance", "tags": ["invitation"]},
        {**second, "service": "Seminar", "description": "Dialogue", "tags": ["keynote"]},
    ]
    for query in ("seminar", "dialogue", "keynote"):
        terms = _search_terms(query)
        assert [r["record_id"] for r in synthetic if _matches_query(r, terms)] == ["P1"]
    # Through BuyerService, registry pre-match scopes discovery and live rows are still filtered.
    client.discover.return_value = [
        {**first, "service": "Reception", "description": "Entrance", "tags": ["invitation"]},
        {**second, "service": "Workshop captions", "description": "Plain dialogue", "tags": ["webvtt"]},
    ]
    assert [o["record_id"] for o in asyncio.run(service.search("dialogue"))["decision"]["offers"]] == ["P1"]
    assert [o["record_id"] for o in asyncio.run(service.search("webvtt"))["decision"]["offers"]] == ["P1"]
    client.discover.return_value = synthetic
    assert asyncio.run(service.search(QUERY))["status"] == "empty"
    assert asyncio.run(service.purchase("keynote", "O1"))["status"] == "refused"
    client.execute_order.assert_not_awaited()


@pytest.mark.parametrize(("query", "ids"), [
    ("Closed captioning for my workshop", ["M1", "P2", "P1", "O1"]),
    ("Pine captions", ["P2", "P1"]),
    ("WebVTT with speaker names", ["P1", "O1"]),
    ("captions without speaker names", ["M1", "P2"]),
    ("speaker-labeled captions", ["P1", "O1"]),
    ("Basic workshop subtitles", ["M1", "P2"]),
])
def test_search_terms_filter_live_tiers_without_changing_the_saved_rule(marketplace, query, ids) -> None:
    service, _, _ = marketplace
    decision = asyncio.run(service.search(query))["decision"]
    assert [o["record_id"] for o in decision["offers"]] == ids
    assert decision["effective_rule"] == {"mode": "basic", "cap": 5}


def test_basic_tiers_mentioning_speaker_names_do_not_offer_them(marketplace) -> None:
    service, _, client = marketplace
    for tier in client.discover.return_value:
        if tier["mode"] == "basic":
            tier["description"] = "Basic WebVTT captions without speaker names."
    query = "captions with speaker names"
    decision = asyncio.run(service.search(query))["decision"]
    assert [o["record_id"] for o in decision["offers"]] == ["P1", "O1"]
    assert asyncio.run(service.purchase(query, "M1"))["status"] == "refused"
    client.execute_order.assert_not_awaited()


def test_unseeded_search_only_discovers_and_never_authorizes_purchase(marketplace, tmp_path: Path) -> None:
    _, sdk, client = marketplace
    paths = resolve_run_paths(run="unseeded", env={"APP_STATE_DIR": str(tmp_path / "state")})
    adapter = MemoryAdapter(paths, sdk=sdk)
    adapter.recall_evidence = AsyncMock(wraps=adapter.recall_evidence)
    service = BuyerService(adapter, client=client)
    assert asyncio.run(service.search("boba tea nearby")) == {
        "status": "empty", "query": "boba tea nearby", "offers": [],
    }
    adapter.recall_evidence.assert_not_awaited()
    result = asyncio.run(service.search(QUERY))
    assert result == {
        "status": "unscored", "reason_code": "not_loaded",
        "query": QUERY, "offers": client.discover.return_value,
    }
    assert all("score" not in o and "selected" not in o for o in result["offers"])
    assert sdk.recall_calls == []
    client.discover.reset_mock()
    with pytest.raises(MemoryError) as exc:
        asyncio.run(service.purchase(QUERY, "P1"))
    assert exc.value.code == "not_loaded"
    client.discover.assert_not_awaited()
    client.execute_order.assert_not_awaited()


def test_search_does_not_mask_incomplete_or_disconnected_memory(marketplace) -> None:
    service, sdk, client = marketplace
    sdk.omit_record_prefix = "B1"
    with pytest.raises(MemoryError) as exc:
        asyncio.run(service.search(QUERY))
    assert exc.value.code == "incomplete_evidence"
    service.set_cutoff(True)
    client.discover.reset_mock()
    with pytest.raises(EvidenceError) as exc:
        asyncio.run(service.search(QUERY))
    assert exc.value.code == "memory_disconnected"
    client.discover.assert_not_awaited()


@pytest.mark.parametrize("query", ["  ", "x" * 121, 12, None])
def test_invalid_search_input_never_starts_discovery_or_recall(marketplace, query) -> None:
    service, sdk, client = marketplace
    with pytest.raises(EvidenceError) as exc:
        asyncio.run(service.search(query))
    assert exc.value.code == "bad_request"
    assert not sdk.recall_calls
    client.discover.assert_not_awaited()


@pytest.mark.parametrize("offer_id", [None, "", " ", 3])
def test_purchase_never_autoselects_on_a_missing_or_malformed_id(marketplace, offer_id) -> None:
    service, _, client = marketplace
    with pytest.raises(EvidenceError) as exc:
        asyncio.run(service.purchase(QUERY, offer_id))
    assert exc.value.code == "bad_request"
    client.execute_order.assert_not_awaited()


@pytest.mark.parametrize("missing", ["M1", "P1", "B1", "F1"])
def test_card_only_tier_still_depends_on_both_memory_sources(marketplace, missing: str) -> None:
    service, sdk, client = marketplace
    asyncio.run(service.feedback("speakers", 5))
    sdk.omit_record_prefix = missing
    with pytest.raises(MemoryError) as exc:
        asyncio.run(service.purchase(QUERY, "O1"))
    assert exc.value.code == "incomplete_evidence"
    client.discover.assert_not_awaited()
    client.execute_order.assert_not_awaited()


def test_card_cannot_override_the_recalled_bulletin(marketplace) -> None:
    service, _, client = marketplace
    client.discover.return_value = [_tier("M1", "Mint", "basic", 3)]
    with pytest.raises(EvidenceError) as exc:
        asyncio.run(service.purchase(QUERY, "M1"))
    assert exc.value.code == "conflicting_evidence"
    client.execute_order.assert_not_awaited()


@pytest.mark.parametrize("when", ["before_recall", "after_recall", "after_discovery"])
def test_cutoff_stops_the_next_operation(marketplace, when: str) -> None:
    service, sdk, client = marketplace
    if when == "before_recall":
        service.set_cutoff(True)
    elif when == "after_recall":
        recall = service.adapter.recall_evidence

        async def recall_then_cut(**kwargs: Any) -> dict[str, Any]:
            result = await recall(**kwargs)
            service.set_cutoff(True)
            return result

        service.adapter.recall_evidence = recall_then_cut
    else:
        async def discover_then_cut(*_args: Any, **_kwargs: Any) -> Any:
            service.set_cutoff(True)
            return client.discover.return_value

        client.discover.side_effect = discover_then_cut
    with pytest.raises(EvidenceError) as exc:
        asyncio.run(service.purchase(QUERY, "P1"))
    assert exc.value.code == "memory_disconnected"
    if when == "before_recall":
        assert not sdk.recall_calls
    if when != "after_discovery":
        client.discover.assert_not_awaited()
    client.execute_order.assert_not_awaited()
