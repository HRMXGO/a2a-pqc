"""Grocery BuyerService decisions, F1 recall map, F2 shown-price guard, I15 delivery state, §18 expect."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from hypothesis import given, settings, strategies as st

from market.buyer import (
    BuyerService,
    EvidenceError,
    _rank_groceries,
    _rank_matches,
    validate_expect,
    validate_items,
    validate_line,
)
from market.groceries import ITEMS, USUAL_LIST, WEEKS, quote as grocery_quote
from market.memory import MemoryAdapter, read_grocery_orders, resolve_run_paths
from market.peers import STATS_KEY, MarketplaceClient
from market.wire import WireError, init_run_crypto
from tests.test_contract_market import _contract_tier, _rows_from_registry
from tests.test_matching import _tier
from tests.test_memory import FakeCogneeSDK, _write_seed_files
from tests.test_peers import _free_port_block, _start_inprocess_cluster, _stop_inprocess_cluster

REPO_ROOT = Path(__file__).resolve().parent.parent
GROCERIES_FILE = REPO_ROOT / "data" / "groceries.txt"
CONTRACTS_FILE = REPO_ROOT / "data" / "contracts.txt"
GROCERY_IDS = ("corner", "greenleaf", "harvest", "valley")


def _clock() -> datetime:
    return datetime(2026, 12, 16, 17, 0, tzinfo=UTC)


def _grocery_rows(seed: str = "demo") -> list[dict[str, Any]]:
    return [r for r in _rows_from_registry(seed) if r["deliverable_kind"] == "grocery_basket"]


def _setup_service(tmp_path: Path, *, load_groceries: bool = True, load_contracts: bool = False) -> tuple[BuyerService, MemoryAdapter, AsyncMock]:
    sdk = FakeCogneeSDK()
    paths = resolve_run_paths(run="grocbuyer", env={"APP_STATE_DIR": str(tmp_path / "state")})
    adapter = MemoryAdapter(paths, sdk=sdk, clock=_clock)
    asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))
    if load_contracts:
        asyncio.run(adapter.load_contracts(CONTRACTS_FILE))
    if load_groceries:
        asyncio.run(adapter.load_groceries(GROCERIES_FILE))
    client = AsyncMock()
    client.discover.return_value = _rows_from_registry("demo")
    client.execute_order.return_value = {
        "order_id": "00000000-0000-4000-8000-000000000001",
        "seller_id": "corner",
        "seller_name": "Corner",
        "offer_id": "G1",
        "mode": "conventional",
        "deliverable_kind": "grocery_basket",
        "basket": {"week": 1, "lines": [], "delivery": 7, "total": 45},
        "order_elapsed_ms": 2.0,
    }
    return BuyerService(adapter, client=client), adapter, client


def test_f9_rank_matches_dispatches_groceries_before_reading_credits(tmp_path: Path) -> None:
    service, adapter, _ = _setup_service(tmp_path)
    memory = asyncio.run(adapter.recall_grocery_evidence(include_graph=False))
    rows = _grocery_rows("demo")
    assert all("credits" not in r for r in rows)
    dec = _rank_matches(
        {"groceries": memory["decision"]},
        rows,
        budget=60,
        week=1,
        wanted=USUAL_LIST,
    )
    assert dec["product"] == "groceries"
    assert dec["selected"]["record_id"] == "G1"
    assert dec["selected"]["quote"]["total"] == 45


def test_demo_week1_a3b_and_week2_decisions_replay_through_service(tmp_path: Path) -> None:
    service, adapter, client = _setup_service(tmp_path)

    # A2: Week 1, 7 items, under $60 -> Corner Fresh ($45) wins.
    r1 = asyncio.run(service.search("groceries", budget=60))
    assert r1["status"] == "selected"
    d1 = r1["decision"]
    assert d1["grocery"] == {"week": 1, "items": list(USUAL_LIST), "line": "not_mentioned"}
    assert [(o["record_id"], o["quote"]["total"], o["eligible"]) for o in d1["offers"]] == [
        ("G1", 45, True), ("G2", 49, True), ("G3", 55, True), ("G4", 57, True), ("G5", 58, True),
    ]
    assert d1["selected"]["record_id"] == "G1"
    # Timeline & job wording (F9) and AC-6 (zero "credit").
    assert "Grocery brief:" in r1["timeline"][1]["detail"]
    assert "Week 1 list: 7 items" in r1["timeline"][1]["detail"]
    assert r1["job"]["format"] == "Grocery delivery"
    assert r1["job"]["week"] == 1 and r1["job"]["item_count"] == 7
    assert "credit" not in json.dumps(r1).casefold()

    # A3: Purchase G1 at week 1, $45 -> advances delivery counter to 1 (week 2).
    p1 = asyncio.run(service.purchase("groceries", "G1", budget=60, week=1, total=45))
    assert p1["status"] == "selected" and "order" in p1
    assert read_grocery_orders(adapter.paths) == {"delivered": 1, "last_items": USUAL_LIST}
    assert "credit" not in json.dumps(p1).casefold()

    # A3b / A4: Week 2, same 7 items, session line="organic" -> Greenleaf organic G3 ($49) wins.
    r_a3b = asyncio.run(service.search("groceries", budget=60, line="organic"))
    d_a3b = r_a3b["decision"]
    assert d_a3b["grocery"] == {"week": 2, "items": list(USUAL_LIST), "line": "organic"}
    assert d_a3b["selected"]["record_id"] == "G3"
    assert d_a3b["selected"]["quote"]["total"] == 49
    by_id = {o["record_id"]: o for o in d_a3b["offers"]}
    assert by_id["G1"]["status_label"] == "Not organic" and not by_id["G1"]["eligible"]
    assert by_id["G2"]["status_label"] == "Not organic" and not by_id["G2"]["eligible"]
    assert by_id["G4"]["quote"]["total"] == 55 and by_id["G4"]["eligible"]
    assert by_id["G5"]["quote"]["total"] == 58 and by_id["G5"]["eligible"]

    # A5: Permanent rule F3 v1 organic within $60.
    asyncio.run(service.feedback("organic", 60, "groceries"))

    # A7: Week 2, 8 items (usual + avocados), under $60 -> Greenleaf organic 8/8 $55 beats Harvest 7/8 $55.
    eight = list(USUAL_LIST) + ["avocados"]
    r2 = asyncio.run(service.search("groceries", budget=60, items=eight))
    d2 = r2["decision"]
    assert d2["grocery"] == {"week": 2, "items": eight, "line": "not_mentioned"}
    assert d2["selected"]["record_id"] == "G3"
    assert d2["selected"]["quote"]["total"] == 55
    by_id2 = {o["record_id"]: o for o in d2["offers"]}
    assert by_id2["G3"]["status_label"] == "8/8 items"
    assert by_id2["G4"]["eligible"] is True
    assert by_id2["G4"]["status_label"] == "7/8 items: no avocados"
    assert "Fewer of your items than Greenleaf (7 vs 8)." in by_id2["G4"]["exclusion_reason"]
    assert by_id2["G5"]["eligible"] is False
    assert by_id2["G5"]["status_label"] == "Over budget: $63 > $60"
    assert by_id2["G1"]["status_label"] == "Not organic"
    assert by_id2["G2"]["status_label"] == "Not organic"
    assert "Your grocery rule:" in r2["timeline"][1]["detail"]
    assert "Week 2 list: 8 items" in r2["timeline"][1]["detail"]
    assert "credit" not in json.dumps(r2).casefold()


def test_f1_purchase_recalls_only_its_own_product_memory(tmp_path: Path) -> None:
    service, adapter, _ = _setup_service(tmp_path, load_groceries=True, load_contracts=True)

    calls: list[str] = []
    orig_cap = adapter.recall_evidence
    orig_con = adapter.recall_contract_evidence
    orig_gro = adapter.recall_grocery_evidence

    async def spy_cap(**kw: Any) -> dict[str, Any]:
        calls.append("captions")
        return await orig_cap(**kw)

    async def spy_con(**kw: Any) -> dict[str, Any]:
        calls.append("contract_review")
        return await orig_con(**kw)

    async def spy_gro(**kw: Any) -> dict[str, Any]:
        calls.append("groceries")
        return await orig_gro(**kw)

    adapter.recall_evidence = spy_cap  # type: ignore[method-assign]
    adapter.recall_contract_evidence = spy_con  # type: ignore[method-assign]
    adapter.recall_grocery_evidence = spy_gro  # type: ignore[method-assign]

    asyncio.run(service.purchase("groceries", "G1", budget=60, week=1, total=45))
    assert calls == ["groceries"]

    calls.clear()
    asyncio.run(service.purchase("captions for a workshop", "M1"))
    assert calls == ["captions"]

    calls.clear()
    asyncio.run(service.purchase("contract review", "C1"))
    assert calls == ["contract_review"]


def test_f2_shown_price_guard_and_i15_delivery_atomicity_with_real_cluster(tmp_path: Path) -> None:
    sdk = FakeCogneeSDK()
    paths = resolve_run_paths(run="grocf2", env={"APP_STATE_DIR": str(tmp_path / "state")})
    init_run_crypto(paths, grocery_seed="demo")
    adapter = MemoryAdapter(paths, sdk=sdk, clock=_clock)
    asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))
    asyncio.run(adapter.load_groceries(GROCERIES_FILE))
    base = _free_port_block(5)

    async def _run() -> None:
        cluster = await _start_inprocess_cluster(paths, base, sellers=GROCERY_IDS)
        client = MarketplaceClient(paths, broker_port=base)
        service = BuyerService(adapter, client=client)
        try:
            # Stale total ($44 instead of $45) refused before sealing -> zero seller orders.
            with pytest.raises(EvidenceError, match="The prices changed since your search. Search again.") as exc_t:
                await service.purchase("groceries", "G1", budget=60, week=1, total=44)
            assert exc_t.value.code == "bad_request"
            assert cluster["corner_app"][STATS_KEY] == {"orders_ok": 0, "orders_declined": 0, "orders_rejected": 0}
            assert read_grocery_orders(paths) == {"delivered": 0, "last_items": ()}

            # Valid week-1 purchase succeeds and advances week to 2.
            ok = await service.purchase("groceries", "G1", budget=60, week=1, total=45)
            assert ok["status"] == "selected"
            assert ok["order"]["basket"]["total"] == 45
            assert cluster["corner_app"][STATS_KEY]["orders_ok"] == 1
            assert read_grocery_orders(paths) == {"delivered": 1, "last_items": USUAL_LIST}

            # Stale week (week=1 now that delivered=1 -> week 2) refused BEFORE recall/discovery!
            recall_before = len(sdk.recall_calls)
            with pytest.raises(EvidenceError, match="The prices changed since your search. Search again.") as exc_w:
                await service.purchase("groceries", "G1", budget=60, week=1, total=45)
            assert exc_w.value.code == "bad_request"
            assert len(sdk.recall_calls) == recall_before
            assert cluster["corner_app"][STATS_KEY]["orders_ok"] == 1

            # I15: if execute_order fails (e.g., invalid_receipt or seller_declined), delivery counter stays at 1.
            orig_exec = client.execute_order

            async def fail_exec(*_a: Any, **_kw: Any) -> dict[str, Any]:
                raise WireError("seller_declined", "declined")

            client.execute_order = fail_exec  # type: ignore[method-assign]
            with pytest.raises(WireError):
                await service.purchase("groceries", "G3", budget=60, week=2, total=49, line="organic")
            assert read_grocery_orders(paths)["delivered"] == 1
            client.execute_order = orig_exec  # type: ignore[method-assign]
        finally:
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(_run())


def test_validation_guards_expect_and_unscored_and_conflicts(tmp_path: Path) -> None:
    service, adapter, client = _setup_service(tmp_path)

    # §18.4: validate_expect accepts both forms and rejects mixed/extra/bools.
    assert validate_expect({"seller_id": "pine", "mode": "speakers", "credits": 4}) == ("credits", "pine", "speakers", 4)
    assert validate_expect({"seller_id": "greenleaf", "mode": "organic", "total": 55}) == ("total", "greenleaf", "organic", 55)
    for bad in (
        {"seller_id": "pine", "mode": "speakers", "credits": 4, "total": 4},
        {"seller_id": "pine", "mode": "speakers", "credits": True},
        {"seller_id": "greenleaf", "mode": "organic", "total": True},
        {"seller_id": "greenleaf", "mode": "organic", "total": "55"},
        {"seller_id": "greenleaf", "mode": "organic", "total": 55, "extra": 1},
    ):
        with pytest.raises(EvidenceError) as exc:
            validate_expect(bad)
        assert exc.value.code == "bad_request"

    # Cross-product expect rejected.
    with pytest.raises(EvidenceError) as exc_cross1:
        asyncio.run(
            service.purchase(
                "groceries", "G1", week=1, total=45,
                expect={"seller_id": "corner", "mode": "conventional", "credits": 45},
            )
        )
    assert exc_cross1.value.code == "bad_request"
    with pytest.raises(EvidenceError) as exc_cross2:
        asyncio.run(
            service.purchase(
                "captions for a workshop", "M1",
                expect={"seller_id": "mint", "mode": "basic", "total": 2},
            )
        )
    assert exc_cross2.value.code == "bad_request"

    # Grocery expect mismatch triggers offer_changed before sealing (I27).
    with pytest.raises(EvidenceError) as exc_chg:
        asyncio.run(
            service.purchase(
                "groceries", "G1", week=1, total=45,
                expect={"seller_id": "corner", "mode": "conventional", "total": 44},
            )
        )
    assert exc_chg.value.code == "offer_changed"
    client.execute_order.assert_not_awaited()

    # Grocery fields on non-grocery search/purchase refused.
    with pytest.raises(EvidenceError):
        asyncio.run(service.search("captions for a workshop", items=["spinach"]))
    with pytest.raises(EvidenceError):
        asyncio.run(service.search("captions for a workshop", line="organic"))
    with pytest.raises(EvidenceError):
        asyncio.run(service.purchase("captions for a workshop", "M1", week=1, total=2))
    with pytest.raises(EvidenceError):
        asyncio.run(service.purchase("groceries", "G1"))  # missing week/total

    # validate_items / validate_line negatives.
    assert validate_items(None) is None
    assert validate_line(None) is None
    assert validate_line("organic") == "organic"
    for bad_items in ([], ["mango"], ["spinach", "spinach"], "spinach"):
        with pytest.raises(EvidenceError):
            validate_items(bad_items)
    for bad_line in ("conventional", "any", 1):
        with pytest.raises(EvidenceError):
            validate_line(bad_line)

    # Mixed grocery + caption matches refused.
    with pytest.raises(EvidenceError, match="Search for groceries on their own.") as exc_mix:
        _rank_matches({}, [_tier("M1", "Mint", "basic", 2), _grocery_rows("demo")[0]])
    assert exc_mix.value.code == "bad_request"

    # Bulletin conflict (tampered delivery fee on live row).
    memory = asyncio.run(adapter.recall_grocery_evidence(include_graph=False))
    bad_rows = _grocery_rows("demo")
    bad_rows[0] = {**bad_rows[0], "store": {**bad_rows[0]["store"], "delivery": 99}}
    with pytest.raises(EvidenceError) as exc_conf:
        _rank_groceries(memory["decision"], bad_rows, week=1, wanted=USUAL_LIST)
    assert exc_conf.value.code == "conflicting_evidence"

    # Unscored search when grocery memory not loaded.
    unloaded_service, _, _ = _setup_service(tmp_path / "unloaded", load_groceries=False)
    res_unscored = asyncio.run(unloaded_service.search("groceries"))
    assert res_unscored["status"] == "unscored" and res_unscored["reason_code"] == "not_loaded"
    assert len(res_unscored["offers"]) == 5

    # Deterministic edge cases: Harvest out of stock on avocados only; distance tie-breaker on G3 vs G4 ($15 each).
    demo_rows = _grocery_rows("demo")
    avo = _rank_groceries(memory["decision"], demo_rows, week=1, wanted=("avocados",))
    by_avo = {o["record_id"]: o for o in avo["offers"]}
    assert by_avo["G4"]["eligible"] is False
    assert by_avo["G4"]["status_label"] == "None of your items in stock"

    tie = _rank_groceries(memory["decision"], demo_rows, week=1, wanted=("carrots", "oranges"), line="organic")
    assert tie["selected"]["record_id"] == "G3" and tie["selected"]["quote"]["total"] == 15
    by_tie = {o["record_id"]: o for o in tie["offers"]}
    assert by_tie["G4"]["eligible"] is True and by_tie["G4"]["quote"]["total"] == 15
    assert "Further away than Greenleaf (2.5 mi vs 1.1 mi)." == by_tie["G4"]["exclusion_reason"]


@settings(max_examples=100, deadline=None)
@given(
    seed=st.one_of(st.just("demo"), st.text(alphabet="0123456789abcdef", min_size=16, max_size=16)),
    week=st.integers(1, WEEKS),
    wanted=st.lists(st.sampled_from(ITEMS), min_size=1, max_size=len(ITEMS), unique=True),
    cap=st.integers(1, 60),
    rule_mode=st.sampled_from(("any", "organic")),
    chat_line=st.sampled_from((None, "organic")),
    exclude=st.lists(st.sampled_from(GROCERY_IDS), max_size=4, unique=True),
)
def test_property_i12_i16_i17_rank_groceries_invariants(
    seed: str,
    week: int,
    wanted: list[str],
    cap: int,
    rule_mode: str,
    chat_line: str | None,
    exclude: list[str],
) -> None:
    lines = GROCERIES_FILE.read_text(encoding="utf-8").splitlines()
    from market.buyer import decide_grocery_from_records

    memory = decide_grocery_from_records(lines[:5], [lines[5]], expected_rule_count=1)
    memory["effective_rule"] = {"mode": rule_mode, "cap": cap}
    rows = _grocery_rows(seed)
    dec = _rank_groceries(
        memory,
        rows,
        budget=cap,
        exclude=exclude,
        week=week,
        wanted=wanted,
        line=chat_line,
    )
    selected_rows = [o for o in dec["offers"] if o["selected"]]
    assert len(selected_rows) <= 1  # I12
    assert (dec["selected"] is not None) == (len(selected_rows) == 1)
    if dec["selected"] is not None:
        sel = dec["selected"]
        assert sel["eligible"] is True
        assert sel["quote"]["total"] <= cap  # I17
        assert sel["seller_id"] not in exclude
        assert len(sel["quote"]["items"]) >= 1
        if rule_mode == "organic" or chat_line == "organic":
            assert sel["mode"] == "organic"  # I16
        # Verify selected is strictly minimal among eligible offers by the total order.
        def _key(o: dict[str, Any]) -> tuple[Any, ...]:
            return (
                -len(o["quote"]["items"]),
                o["quote"]["total"],
                o["store"]["distance_tenths"],
                o["seller_id"],
                o["record_id"],
            )
        elig = [o for o in dec["offers"] if o["eligible"]]
        assert sel["record_id"] == min(elig, key=_key)["record_id"]
