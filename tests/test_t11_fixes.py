"""Regression tests for the important findings of the Trail #11 review."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

import tests.test_restart as live_restart
from market.buyer import BuyerService
from market.memory import MemoryAdapter, MemoryError, resolve_run_paths
from market.peers import TELEMETRY_KEY, MarketplaceClient
from market.wire import init_run_crypto
from tests.test_memory import FakeCogneeSDK
from tests.test_peers import (
    _free_port_block,
    _start_inprocess_cluster,
    _stop_inprocess_cluster,
    _write_seeds,
)
from tests.test_restart import LIVE_E2E_ENV, M5_REFUSAL_CODES, live_e2e_enabled

REPO_ROOT = Path(__file__).resolve().parent.parent


# Finding 1: the paid live suite must never run under a bare `pytest -q`.


def test_live_e2e_gate_requires_exact_opt_in_value() -> None:
    assert LIVE_E2E_ENV == "MARKET_LIVE_E2E"
    assert live_e2e_enabled({}) is False
    for value in ("", "0", "true", "yes", " 1", "1 "):
        assert live_e2e_enabled({LIVE_E2E_ENV: value}) is False
    assert live_e2e_enabled({LIVE_E2E_ENV: "1"}) is True


def test_live_restart_module_is_skipped_unless_opted_in() -> None:
    marks = live_restart.pytestmark
    marks = marks if isinstance(marks, list) else [marks]
    skipif = [m for m in marks if m.name == "skipif"]
    assert len(skipif) == 1
    assert skipif[0].args[0] is (not live_e2e_enabled(os.environ))
    assert LIVE_E2E_ENV in skipif[0].kwargs["reason"]


def test_live_opt_in_is_documented_in_readme_and_test() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert f"{LIVE_E2E_ENV}=1 python -m pytest -q -rs tests/test_restart.py" in readme
    assert "--ignore=tests/test_restart.py" not in readme
    assert LIVE_E2E_ENV in (live_restart.__doc__ or "")
    assert LIVE_E2E_ENV in (
        live_restart.test_live_restart_m1_to_m5_and_paired_recall_latency.__doc__ or ""
    )


# Finding 2: M5 per-record omission and missing-store ablation through `buy`,
# each asserting the specific reason code and zero relay contact.


def _offline_buy_refusal(
    tmp_path: Path,
    *,
    with_feedback: bool,
    break_memory: str,
) -> None:
    offers, brief = _write_seeds(tmp_path)
    paths = resolve_run_paths(run="t11m5", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths)
    base_port = _free_port_block(3)

    async def _run() -> None:
        cluster = await _start_inprocess_cluster(paths, base_port)
        client = MarketplaceClient(paths, broker_port=cluster["broker_port"])
        try:
            sdk = FakeCogneeSDK()
            adapter = MemoryAdapter(paths, sdk=sdk)
            await adapter.load_seeds(offers, brief)
            if with_feedback:
                await adapter.record_feedback("speakers", 5)
            service = BuyerService(adapter, client=client)
            telemetry = cluster["broker_app"][TELEMETRY_KEY]

            # Control: the intact store does reach the relay, so the counter is live.
            before_control = telemetry["request_count"]
            control = await service.buy()
            assert control["status"] == "selected"
            assert telemetry["request_count"] > before_control

            hits_before = telemetry["request_count"]
            sellers_before = dict(telemetry["seller_hits"])
            if break_memory == "store_missing":
                sdk.records_by_dataset.clear()
                expected = {"incomplete_evidence"}
            elif break_memory == "store_unreachable":
                sdk.raise_on_recall = RuntimeError("synthetic missing Cognee store")
                expected = {"memory_unavailable"}
            else:
                sdk.omit_record_prefix = break_memory
                expected = {"incomplete_evidence"}
            assert paths.ready_file.is_file()

            with pytest.raises(MemoryError) as exc:
                await service.buy()
            assert exc.value.code in expected
            assert exc.value.code in M5_REFUSAL_CODES
            assert telemetry["request_count"] == hits_before
            assert telemetry["seller_hits"] == sellers_before
        finally:
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(_run())


@pytest.mark.parametrize(
    ("record_id", "with_feedback"),
    [("M1", False), ("P1", False), ("B1", False), ("F1", True)],
)
def test_m5_each_omitted_record_refuses_buy_before_relay(
    tmp_path: Path, record_id: str, with_feedback: bool
) -> None:
    _offline_buy_refusal(tmp_path, with_feedback=with_feedback, break_memory=record_id)


@pytest.mark.parametrize("break_memory", ["store_missing", "store_unreachable"])
def test_m5_missing_store_refuses_buy_with_memory_reason_before_relay(
    tmp_path: Path, break_memory: str
) -> None:
    _offline_buy_refusal(tmp_path, with_feedback=False, break_memory=break_memory)


def test_m5_refusal_codes_are_memory_codes_not_transport_codes() -> None:
    assert M5_REFUSAL_CODES == frozenset({"incomplete_evidence", "memory_unavailable"})
    for transport in ("tls_error", "peer_error", "peer_exited", "invalid_card"):
        assert transport not in M5_REFUSAL_CODES
