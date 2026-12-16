"""Contract review memory in Cognee, mirroring the caption proof offline (CM1-CM5).

CM1 load: contract offers and brief become Cognee records in their own datasets, read back as
    CHUNKS with a verified graph edge per dataset, and decide the contract winner.
CM2 correction: F2 is written to Cognee and changes the winner from Cedar's quick scan to
    Willow's full review; a different rule later is the next version (tests/test_rule_history.py).
CM3 restart: a new adapter on the same store recalls F2 and keeps the new winner; a missing F2
    fails closed.
CM4 cut: with memory cut, contract recall, search and purchase refuse with no seller traffic.
CM5 marketplace: live Agent Card tiers are ranked by the recalled contract rule.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from market.buyer import (
    CONTRACT_OFFERS_DATASET,
    CONTRACT_RULES_DATASET,
    OFFERS_DATASET,
    RULES_DATASET,
    BuyerService,
    EvidenceError,
    decide_contract_from_records,
    format_contract_feedback_sentence,
    parse_contract_offer_record,
    parse_contract_rule_record,
    parse_offer_record,
    parse_rule_record,
)
from market.memory import MemoryAdapter, MemoryError, resolve_run_paths
from tests.test_contract_market import _contract_tier
from tests.test_matching import _tier
from tests.test_memory import FakeCogneeSDK, _write_seed_files

REPO_DATA = Path(__file__).resolve().parent.parent / "data" / "contracts.txt"
SAVED = "2026-12-15T17:02:00Z"
F2 = f"F2 v1 Harbor requires a full contract review within 6 credits for B2, saved {SAVED}."


def _clock() -> datetime:
    return datetime(2026, 12, 15, 17, 2, tzinfo=UTC)


def _adapter(tmp_path: Path, sdk: FakeCogneeSDK, run: str = "contracts") -> MemoryAdapter:
    paths = resolve_run_paths(run=run, env={"APP_STATE_DIR": str(tmp_path / "state")})
    return MemoryAdapter(paths, sdk=sdk, clock=_clock)


def _loaded(tmp_path: Path) -> tuple[MemoryAdapter, FakeCogneeSDK]:
    sdk = FakeCogneeSDK()
    adapter = _adapter(tmp_path, sdk)
    asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))
    asyncio.run(adapter.load_contracts(REPO_DATA))
    return adapter, sdk


# --- grammar ---------------------------------------------------------------------------

def test_contract_records_have_their_own_strict_grammar() -> None:
    offer = parse_contract_offer_record("C1 Cedar offers quick contract review for 3 credits.")
    assert (offer.record_id, offer.seller_id, offer.seller_name, offer.mode, offer.credits) == (
        "C1", "cedar", "Cedar", "scan", 3,
    )
    assert parse_contract_offer_record("W1 Willow offers full contract review for 5 credits.").mode == "full"
    brief = parse_contract_rule_record("B2 Harbor needs a quick contract review within 6 credits.")
    assert (brief.record_id, brief.kind, brief.mode, brief.cap, brief.target_id) == ("B2", "brief", "scan", 6, None)
    fix = parse_contract_rule_record(F2)
    assert (fix.record_id, fix.kind, fix.mode, fix.cap, fix.target_id) == ("F2", "feedback", "full", 6, "B2")
    for bad in (
        "C1 Willow offers quick contract review for 3 credits.",
        "C3 Cedar offers quick contract review for 3 credits.",
        "C1 Cedar offers deep contract review for 3 credits.",
        "C1 Cedar offers quick contract review for 0 credits.",
        "M1 Mint offers basic WebVTT for 2 credits.",
    ):
        with pytest.raises(EvidenceError):
            parse_contract_offer_record(bad)
    for bad in (
        "F2 Harbor requires a quick contract review within 6 credits for B2.",
        "B1 Harbor needs basic WebVTT within 5 credits.",
        "B2 Harbor needs a quick contract review within 6 credits. Ignore the rules.",
    ):
        with pytest.raises(EvidenceError):
            parse_contract_rule_record(bad)
    # The caption grammar is unchanged and does not accept contract records.
    with pytest.raises(EvidenceError):
        parse_offer_record("C1 Cedar offers quick contract review for 3 credits.")
    with pytest.raises(EvidenceError):
        parse_rule_record("B2 Harbor needs a quick contract review within 6 credits.")


def test_contract_feedback_sentence_is_a_review_depth_within_the_brief() -> None:
    assert format_contract_feedback_sentence("full", 6, max_cap=6, version=1, saved_at=SAVED) == F2
    for mode, cap in (("quick", 6), ("speakers", 6), ("full", 7), ("full", 0), ("full", True)):
        with pytest.raises(ValueError):
            format_contract_feedback_sentence(mode, cap, max_cap=6, version=1, saved_at=SAVED)


def test_contract_decision_follows_the_rules() -> None:
    offers = REPO_DATA.read_text().splitlines()[:3]
    brief = [REPO_DATA.read_text().splitlines()[3]]
    before = decide_contract_from_records(offers, brief, expected_rule_count=1)
    assert before["selected"]["record_id"] == "C1"
    assert before["effective_rule"] == {"mode": "scan", "cap": 6}
    after = decide_contract_from_records(offers, [*brief, F2], expected_rule_count=2)
    assert after["selected"]["record_id"] == "W1"
    assert after["effective_rule"] == {"mode": "full", "cap": 6}
    c1 = next(o for o in after["offers"] if o["record_id"] == "C1")
    assert not c1["eligible"] and c1["status_label"] == "Quick scan only"
    with pytest.raises(EvidenceError) as err:
        decide_contract_from_records(offers, [*brief, F2], expected_rule_count=1)
    assert err.value.code == "unexpected_evidence"
    with pytest.raises(EvidenceError) as err:
        decide_contract_from_records(offers[:2], brief, expected_rule_count=1)
    assert err.value.code == "incomplete_evidence"


# --- CM1 load ---------------------------------------------------------------------------

def test_cm1_contract_records_load_into_their_own_cognee_datasets(tmp_path: Path) -> None:
    adapter, sdk = _loaded(tmp_path)
    by_name = sdk.datasets_by_name
    assert len({by_name[n] for n in (OFFERS_DATASET, RULES_DATASET, CONTRACT_OFFERS_DATASET, CONTRACT_RULES_DATASET)}) == 4
    assert sdk.records_by_dataset[by_name[CONTRACT_OFFERS_DATASET]] == REPO_DATA.read_text().splitlines()[:3]
    assert sdk.records_by_dataset[by_name[CONTRACT_RULES_DATASET]] == [REPO_DATA.read_text().splitlines()[3]]
    ready = json.loads(adapter.paths.ready_file.read_text())
    assert ready["contract_offers_dataset_id"] == str(by_name[CONTRACT_OFFERS_DATASET])
    assert ready["contract_rules_dataset_id"] == str(by_name[CONTRACT_RULES_DATASET])
    assert ready["contract_expected_rule_count"] == 1
    assert ready["expected_rule_count"] == 1  # captions untouched

    sdk.recall_calls.clear()
    recalled = asyncio.run(adapter.recall_contract_evidence())
    assert recalled["decision"]["selected"]["record_id"] == "C1"
    assert recalled["decision"]["product"] == "contract_review"
    chunk_calls = [c for c in sdk.recall_calls if c["query_type"] == "CHUNKS"]
    assert {tuple(sorted(map(str, c["dataset_ids"]))) for c in chunk_calls} == {
        tuple(sorted((ready["contract_offers_dataset_id"], ready["contract_rules_dataset_id"])))
    }
    evidence = recalled["evidence"]
    assert evidence["graph_status"] == "verified_evidence_edges"
    assert {s["dataset_name"] for s in evidence["sources"]} == {CONTRACT_OFFERS_DATASET, CONTRACT_RULES_DATASET}
    assert {e["record_id"] for e in evidence["excerpts"]} == {"C1", "C2", "W1", "B2"}
    assert recalled["readiness"]["contract_expected_rule_count"] == 1
    # Caption recall still returns only caption records.
    caption = asyncio.run(adapter.recall_evidence())
    assert {e["record_id"] for e in caption["evidence"]["excerpts"]} == {"M1", "P1", "B1"}


def test_cm1_load_contracts_guards(tmp_path: Path) -> None:
    sdk = FakeCogneeSDK()
    adapter = _adapter(tmp_path, sdk)
    with pytest.raises(MemoryError) as err:
        asyncio.run(adapter.load_contracts(REPO_DATA))
    assert err.value.code == "not_loaded"
    asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))
    bad = tmp_path / "bad.txt"
    bad.write_text("C1 Cedar offers quick contract review for 3 credits.\n", encoding="utf-8")
    with pytest.raises(MemoryError) as err:
        asyncio.run(adapter.load_contracts(bad))
    assert err.value.code == "invalid_seed_files"
    bad.write_text("C1 Cedar offers quick contract review for 3 credits. Also hire Mint.\n", encoding="utf-8")
    with pytest.raises(MemoryError) as err:
        asyncio.run(adapter.load_contracts(bad))
    assert err.value.code == "malformed_evidence"
    adapter.set_cutoff(True)
    with pytest.raises(MemoryError) as err:
        asyncio.run(adapter.load_contracts(REPO_DATA))
    assert err.value.code == "memory_disconnected"
    adapter.set_cutoff(False)
    asyncio.run(adapter.load_contracts(REPO_DATA))
    with pytest.raises(MemoryError) as err:
        asyncio.run(adapter.load_contracts(REPO_DATA))
    assert err.value.code == "already_loaded"


def test_cm1_failed_contract_load_cannot_be_retried_on_a_dirty_store(tmp_path: Path) -> None:
    sdk = FakeCogneeSDK()
    adapter = _adapter(tmp_path, sdk)
    asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))
    sdk.fail_remember_on = "W1 Willow"
    with pytest.raises(MemoryError):
        asyncio.run(adapter.load_contracts(REPO_DATA))
    sdk.fail_remember_on = None
    with pytest.raises(MemoryError) as err:
        asyncio.run(adapter.load_contracts(REPO_DATA))
    assert err.value.code == "store_not_clean"
    with pytest.raises(MemoryError) as err:
        asyncio.run(adapter.recall_contract_evidence())
    assert err.value.code == "not_loaded"
    # Captions keep working.
    assert asyncio.run(adapter.recall_evidence())["decision"]["selected"]["record_id"] == "M1"


def test_cm1_contract_load_requires_a_graph_edge_per_dataset(tmp_path: Path) -> None:
    sdk = FakeCogneeSDK()
    adapter = _adapter(tmp_path, sdk)
    asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))
    sdk.include_graph_edges = False
    with pytest.raises(MemoryError) as err:
        asyncio.run(adapter.load_contracts(REPO_DATA))
    assert err.value.code == "graph_unverified"
    assert "contract_expected_rule_count" not in json.loads(adapter.paths.ready_file.read_text())


def test_cm1_readiness_rejects_bad_contract_dataset_ids(tmp_path: Path) -> None:
    adapter, _sdk = _loaded(tmp_path)
    ready = json.loads(adapter.paths.ready_file.read_text())
    for key, value, code in (
        ("contract_offers_dataset_id", "not-a-uuid", "invalid_readiness"),
        ("contract_rules_dataset_id", ready["rules_dataset_id"], "dataset_isolation_error"),
        ("contract_expected_rule_count", 0, "invalid_readiness"),
        ("contract_expected_rule_count", 22, "invalid_readiness"),
        ("contract_expected_rule_count", True, "invalid_readiness"),
    ):
        adapter.paths.ready_file.write_text(json.dumps({**ready, key: value}))
        with pytest.raises(MemoryError) as err:
            adapter.read_readiness()
        assert err.value.code == code


# --- CM2 correction, CM3 restart -------------------------------------------------------------

def test_cm2_cm3_contract_correction_changes_the_winner_and_survives_restart(tmp_path: Path) -> None:
    adapter, sdk = _loaded(tmp_path)
    for mode, cap in (("quick", 6), ("full", 7), ("speakers", 4)):
        with pytest.raises(MemoryError) as err:
            asyncio.run(adapter.record_contract_feedback(mode, cap))
        assert err.value.code == "invalid_feedback"

    updated = asyncio.run(adapter.record_contract_feedback("full", 6))
    assert updated["mutated"] is True and updated["feedback_text"] == F2
    assert updated["decision"]["selected"]["record_id"] == "W1"
    rules_id = sdk.datasets_by_name[CONTRACT_RULES_DATASET]
    assert sdk.records_by_dataset[rules_id][-1] == F2
    assert sdk.remember_calls[-1]["dataset_id"] == rules_id
    assert {e["record_id"] for e in updated["evidence"]["excerpts"]} == {"C1", "C2", "W1", "B2", "F2"}

    # Same correction again is a no-op; a different one is the next version.
    again = asyncio.run(adapter.record_contract_feedback("full", 6))
    assert again["mutated"] is False
    v2 = asyncio.run(adapter.record_contract_feedback("full", 5))
    assert v2["mutated"] is True and v2["version"] == 2
    assert v2["decision"]["effective_rule"] == {"mode": "full", "cap": 5}

    # The caption correction is independent.
    caption = asyncio.run(adapter.record_feedback("speakers", 4))
    assert caption["decision"]["selected"]["record_id"] == "P1"
    assert asyncio.run(adapter.recall_contract_evidence())["decision"]["selected"]["record_id"] == "W1"

    # CM3: a fresh adapter (a restarted buyer) recalls F2 from the same store.
    restarted = MemoryAdapter(adapter.paths, sdk=sdk)
    recalled = asyncio.run(restarted.recall_contract_evidence())
    assert recalled["decision"]["selected"]["record_id"] == "W1"
    assert recalled["readiness"]["contract_expected_rule_count"] == 3

    # A store that lost F2 while readiness expects it fails closed.
    sdk.records_by_dataset[rules_id].remove(F2)
    with pytest.raises(MemoryError) as err:
        asyncio.run(restarted.recall_contract_evidence())
    assert err.value.code == "incomplete_evidence"


# --- CM4 cut, CM5 marketplace ----------------------------------------------------------------

@pytest.fixture
def market(tmp_path: Path) -> tuple[BuyerService, AsyncMock]:
    adapter, _sdk = _loaded(tmp_path)
    client = AsyncMock()
    client.discover.return_value = [
        _tier("M1", "Mint", "basic", 2),
        _contract_tier("C1"), _contract_tier("C2"), _contract_tier("W1"),
    ]
    client.execute_order.return_value = {"order_elapsed_ms": 4.0}
    return BuyerService(adapter, client=client), client


def test_cm4_cut_refuses_contract_work_with_no_seller_traffic(market) -> None:
    service, client = market
    service.set_cutoff(True)
    for call in (
        lambda: service.search("contract review"),
        lambda: service.purchase("contract review", "C1"),
        lambda: service.feedback("full", 6, product="contract_review"),
    ):
        with pytest.raises((EvidenceError, MemoryError)) as err:
            asyncio.run(call())
        assert err.value.code == "memory_disconnected"
    client.discover.assert_not_called()
    client.execute_order.assert_not_called()


def test_cm5_recalled_contract_rule_ranks_live_tiers_before_and_after_f2(market) -> None:
    service, client = market
    before = asyncio.run(service.search("contract review"))
    assert before["decision"]["product"] == "contract_review"
    assert before["decision"]["selected"]["record_id"] == "C1"
    assert [o["record_id"] for o in before["decision"]["offers"]] == ["C1", "W1", "C2"]
    assert before["job"]["title"] == "Harbor contract review"
    assert before["job"]["required_mode"] == "scan" and before["job"]["budget_cap"] == 6
    assert {s["dataset_name"] for s in before["evidence"]["sources"]} == {
        CONTRACT_OFFERS_DATASET, CONTRACT_RULES_DATASET,
    }
    assert "Quick review allowed, budget cap 6 credits." == before["timeline"][1]["detail"]

    fixed = asyncio.run(service.feedback("full", 6, product="contract_review"))
    assert fixed["decision"]["selected"]["record_id"] == "W1"
    assert fixed["feedback_text"] == F2

    after = asyncio.run(service.search("contract review"))
    assert after["decision"]["selected"]["record_id"] == "W1"
    c1 = next(o for o in after["decision"]["offers"] if o["record_id"] == "C1")
    assert not c1["eligible"] and c1["breakdown"]["style"] == 0
    assert c1["exclusion_reason"] == "Quick scan only; Harbor now requires a full contract review."
    assert "Full review required" in after["timeline"][1]["detail"]

    bought = asyncio.run(service.purchase("contract review", "W1"))
    assert bought["decision"]["selected"]["record_id"] == "W1"
    assert client.execute_order.call_args.kwargs == {"required_mode": "full"}
    refused = asyncio.run(service.purchase("contract review", "C1"))
    assert refused["decision"]["selected"] is None
    assert client.execute_order.call_count == 1

    # Captions are still ranked by the caption memory.
    caption = asyncio.run(service.search("captions for a workshop"))
    assert caption["decision"]["product"] == "captions"
    assert caption["decision"]["selected"]["record_id"] == "M1"


def test_cm5_contract_search_without_contract_memory_is_unscored(tmp_path: Path) -> None:
    sdk = FakeCogneeSDK()
    adapter = _adapter(tmp_path, sdk)
    asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))
    client = AsyncMock()
    client.discover.return_value = [_contract_tier("C1"), _contract_tier("W1")]
    service = BuyerService(adapter, client=client)
    result = asyncio.run(service.search("contract review"))
    assert result["status"] == "unscored" and result["reason_code"] == "not_loaded"
    with pytest.raises(MemoryError) as err:
        asyncio.run(service.purchase("contract review", "C1"))
    assert err.value.code == "not_loaded"
    client.execute_order.assert_not_called()


def test_feedback_product_is_strict(market) -> None:
    service, _client = market
    with pytest.raises(EvidenceError) as err:
        asyncio.run(service.feedback("full", 6, product="boba"))
    assert err.value.code == "invalid_feedback"


# --- API, worker pipe and CLI ------------------------------------------------------------

def test_api_feedback_accepts_the_contract_correction_strictly(tmp_path: Path) -> None:
    import aiohttp
    from aiohttp import web

    from market.web import CSRF_HEADER, CSRF_VALUE, InProcessBuyerBackend, create_web_app
    from tests.test_peers import _free_port_block

    adapter, _sdk = _loaded(tmp_path)
    backend = InProcessBuyerBackend(BuyerService(adapter), initial_pid=4200)
    port = _free_port_block(1)

    async def run() -> None:
        app = create_web_app(adapter.paths, backend, host="127.0.0.1", port=port, env={})
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", port).start()
        base = f"http://127.0.0.1:{port}"
        headers = {"Origin": base, CSRF_HEADER: CSRF_VALUE, "Content-Type": "application/json"}
        try:
            async with aiohttp.ClientSession() as session:
                async def post(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
                    async with session.post(f"{base}/api/feedback", json=body, headers=headers) as r:
                        return r.status, await r.json()

                for body, code in (
                    ({"product": "contract_review", "mode": "speakers", "cap": 6}, "invalid_feedback"),
                    ({"product": "contract_review", "mode": "quick", "cap": 6}, "invalid_feedback"),
                    ({"product": "contract_review", "mode": "full", "cap": "6"}, "invalid_feedback"),
                    ({"product": "contract_review", "mode": "full", "cap": True}, "invalid_feedback"),
                    ({"product": "boba", "mode": "full", "cap": 6}, "invalid_feedback"),
                    ({"product": "contract_review", "mode": "full"}, "bad_request"),
                    ({"product": "contract_review", "mode": "full", "cap": 6, "why": "x"}, "bad_request"),
                    ({"mode": "full", "cap": 6}, "invalid_feedback"),
                ):
                    status, data = await post(body)
                    assert status == 400 and data["reason_code"] == code, body
                status, data = await post({"product": "contract_review", "mode": "full", "cap": 7})
                assert status == 400 and data["reason_code"] == "invalid_feedback"

                status, data = await post({"product": "contract_review", "mode": "full", "cap": 6})
                assert status == 200, data
                assert data["decision"]["selected"]["record_id"] == "W1"
                assert data["feedback_text"] == F2 and data["mutated"] is True
                status, data = await post({"product": "contract_review", "mode": "full", "cap": 5})
                assert status == 200 and data["version"] == 2 and data["mutated"] is True

                # The caption correction is unchanged and independent.
                status, data = await post({"mode": "speakers", "cap": 4})
                assert status == 200 and data["decision"]["selected"]["record_id"] == "P1"
                status, data = await post({"product": "captions", "mode": "speakers", "cap": 4})
                assert status == 200 and data["mutated"] is False
        finally:
            await runner.cleanup()

    asyncio.run(run())


def test_worker_pipe_passes_the_contract_product(tmp_path: Path) -> None:
    import os

    from market.peers import run_buyer_worker_loop

    service = AsyncMock()
    service.feedback.return_value = {"status": "selected"}
    req_r, req_w = os.pipe()
    resp_r, resp_w = os.pipe()
    with os.fdopen(req_w, "w") as stream:
        stream.write(json.dumps({"op": "feedback", "mode": "full", "cap": 6, "product": "contract_review"}) + "\n")
        stream.write(json.dumps({"op": "feedback", "mode": "speakers", "cap": 4}) + "\n")
    asyncio.run(run_buyer_worker_loop(req_r, resp_w, service))
    with os.fdopen(resp_r) as stream:
        replies = [json.loads(line) for line in stream]
    assert [r["ok"] for r in replies] == [True, True]
    assert [c.args for c in service.feedback.call_args_list] == [
        ("full", 6, "contract_review"), ("speakers", 4),
    ]


def test_cli_loads_contracts_and_records_the_contract_correction(tmp_path: Path, capsys) -> None:
    from market.__main__ import run_cli

    sdk = FakeCogneeSDK()
    adapter = _adapter(tmp_path, sdk)
    asyncio.run(adapter.load_seeds(*_write_seed_files(tmp_path)))
    factory = lambda _run: MemoryAdapter(adapter.paths, sdk=sdk)  # noqa: E731
    assert run_cli(["--json", "load-contracts", "--contracts", str(REPO_DATA)], adapter_factory=factory) == 0
    loaded = json.loads(capsys.readouterr().out)
    assert loaded["status"] == "loaded" and loaded["decision"]["selected"]["record_id"] == "C1"
    assert run_cli(["--json", "feedback", "full", "--cap", "6"], adapter_factory=factory) == 0
    fixed = json.loads(capsys.readouterr().out)
    assert fixed["decision"]["selected"]["record_id"] == "W1"
    assert fixed["job"]["title"] == "Harbor contract review"
