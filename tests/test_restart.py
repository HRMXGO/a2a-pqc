"""Opt-in live Cognee + Anthropic end-to-end proof (M1-M5). Makes paid calls.

Skipped unless MARKET_LIVE_E2E=1 is set, so a bare `pytest -q` never makes
paid or network calls. Run it explicitly and confirm the output says
`1 passed` (a skip is not a proof):

    MARKET_LIVE_E2E=1 python -m pytest -q -rs tests/test_restart.py
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import statistics
import subprocess  # nosec B404
import sys
import time
from pathlib import Path
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import pytest

from market.memory import RECALL_QUERY, MemoryAdapter, resolve_run_paths
from market.peers import PeerCluster
from tests.test_peers import _free_port_block

REPO_ROOT = Path(__file__).resolve().parent.parent

LIVE_E2E_ENV = "MARKET_LIVE_E2E"

# M5 must refuse for a memory reason; a TLS, port or peer failure is not a pass.
M5_REFUSAL_CODES = frozenset({"incomplete_evidence", "memory_unavailable"})


def live_e2e_enabled(env: Mapping[str, str]) -> bool:
    return env.get(LIVE_E2E_ENV) == "1"


pytestmark = pytest.mark.skipif(
    not live_e2e_enabled(os.environ),
    reason=f"paid live Cognee/Anthropic suite; set {LIVE_E2E_ENV}=1 to run it",
)


def _run_market(
    args: list[str],
    *,
    env: dict[str, str],
    timeout_s: float = 180.0,
) -> tuple[int, dict[str, Any], str]:
    proc = subprocess.run(  # nosec B603
        [sys.executable, "-m", "market", "--json", *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    out = proc.stdout.strip()
    payload: dict[str, Any] = {}
    if out:
        try:
            payload = json.loads(out)
        except json.JSONDecodeError:
            idx = out.find("\n{")
            candidate = out[idx + 1 :] if idx != -1 else out[out.find("{") :]
            try:
                payload = json.loads(candidate) if candidate.startswith("{") else {"raw_stdout": out}
            except json.JSONDecodeError:
                payload = {"raw_stdout": out}
    return proc.returncode, payload, proc.stderr


def test_live_restart_m1_to_m5_and_paired_recall_latency(tmp_path: Path) -> None:
    """Opt-in live Cognee + Anthropic Opus 5.5 end-to-end M1-M5 integration test.

    Skipped unless MARKET_LIVE_E2E=1 is set; requires an authorized provider
    key in the environment or ignored `.env`.
    """
    state_dir = tmp_path / "state"
    seeds_dir = tmp_path / "seeds"
    seeds_dir.mkdir(mode=0o700)
    offers_copy = seeds_dir / "offers.txt"
    brief_copy = seeds_dir / "brief.txt"
    shutil.copyfile(REPO_ROOT / "data" / "offers.txt", offers_copy)
    shutil.copyfile(REPO_ROOT / "data" / "brief.txt", brief_copy)

    run_name = "livee2e"
    base_env = dict(os.environ)
    base_env["APP_STATE_DIR"] = str(state_dir)
    base_env["MARKET_RUN"] = run_name
    base_env["PYTHONUNBUFFERED"] = "1"
    base_env["LOG_LEVEL"] = "ERROR"
    base_env.setdefault(
        "FASTEMBED_CACHE_PATH",
        str((REPO_ROOT / ".market-state" / "models" / "fastembed").resolve()),
    )

    # 1. Init per-run crypto keys and TLS 1.3 leaves in a separate process
    rc, init_out, err = _run_market(["init"], env=base_env)
    assert rc == 0, f"init failed: {init_out} {err}"
    assert init_out["status"] == "initialized"

    # 2. M1: Load both seed sources into distinct Cognee datasets, verify readback & graph
    rc, load_out, err = _run_market(
        ["load", "--offers", str(offers_copy), "--brief", str(brief_copy)],
        env=base_env,
        timeout_s=240.0,
    )
    assert rc == 0, f"load failed: {load_out} {err}"
    assert load_out["status"] == "loaded"
    assert load_out["offers_dataset_id"] != load_out["rules_dataset_id"]
    assert len(load_out["excerpts"]) >= 3

    # Remove seed copies completely so fresh-process recall CANNOT reread seed files (M2/M3)
    shutil.rmtree(seeds_dir)
    assert not offers_copy.exists() and not brief_copy.exists()

    # 3. M2 + M3: Fresh separate process `ask` recalls Mint at 2 credits with source IDs
    rc, ask1, err = _run_market(["ask"], env=base_env)
    assert rc == 0, f"fresh ask failed: {ask1} {err}"
    assert ask1["pid"] != load_out["pid"]
    assert ask1["decision"]["selected"]["seller_id"] == "mint"
    assert ask1["decision"]["selected"]["credits"] == 2
    assert len(ask1["evidence"]["excerpts"]) >= 3
    assert ask1["timing_ms"]["recall_ms"] >= 0

    # 4. Launch persistent TLS 1.3 peers and run fresh-process `buy` -> Mint basic VTT
    from market.wire import TLS_LEAF_ROLES
    paths = resolve_run_paths(run=run_name, env=base_env, repo_root=REPO_ROOT)
    base_port = _free_port_block(len(TLS_LEAF_ROLES))

    async def _run_with_peers() -> dict[str, Any]:
        cluster = PeerCluster(paths, base_port=base_port, repo_root=REPO_ROOT)
        await cluster.start(timeout_s=15.0)
        try:
            rc_b1, buy1, err_b1 = await asyncio.to_thread(
                _run_market,
                ["buy", "--broker-port", str(base_port)],
                env=base_env,
            )
            assert rc_b1 == 0, f"buy1 failed: {buy1} {err_b1}"
            assert buy1["order"]["seller_id"] == "mint"
            assert "Doors open." in buy1["order"]["vtt"]
            assert "Ana:" not in buy1["order"]["vtt"]
            assert buy1["order"]["badges"]["connection"]["hop1_tls"] == "TLSv1.3"
            assert buy1["order"]["badges"]["connection"]["hop2_tls"] == "TLSv1.3"

            # 5. Record producer speaker correction in a separate process
            rc_fb, fb_out, err_fb = await asyncio.to_thread(
                _run_market,
                ["feedback", "speakers", "--cap", "5"],
                env=base_env,
                timeout_s=180.0,
            )
            assert rc_fb == 0, f"feedback failed: {fb_out} {err_fb}"
            assert fb_out["decision"]["selected"]["seller_id"] == "pine"

            # 6. M3: Identical `buy` command in a fresh process hires Pine with speaker names!
            rc_b2, buy2, err_b2 = await asyncio.to_thread(
                _run_market,
                ["buy", "--broker-port", str(base_port)],
                env=base_env,
            )
            assert rc_b2 == 0, f"buy2 failed: {buy2} {err_b2}"
            assert buy2["pid"] != buy1["pid"]
            assert buy2["order"]["seller_id"] == "pine"
            assert buy2["order"]["credits"] == 4
            assert "Ana: Doors open." in buy2["order"]["vtt"]
            assert "Bo: Welcome." in buy2["order"]["vtt"]

            # 7. Load reviewed build decision excerpt and ask in a fresh process
            rc_lb, lb_out, err_lb = await asyncio.to_thread(
                _run_market,
                ["load-build"],
                env=base_env,
                timeout_s=180.0,
            )
            assert rc_lb == 0, f"load-build failed: {lb_out} {err_lb}"
            rc_ab, ab_out, err_ab = await asyncio.to_thread(
                _run_market,
                ["ask-build"],
                env=base_env,
            )
            assert rc_ab == 0, f"ask-build failed: {ab_out} {err_ab}"
            assert ab_out["checkpoint_id"] == lb_out["checkpoint_id"]
            assert isinstance(ab_out["pid"], int) and ab_out["pid"] != buy2["pid"]

            # 8. Paired same-state recall latency: 2 serial per-UUID vs 1 multi-UUID (n=3)
            adapter = MemoryAdapter(paths, dotenv_path=REPO_ROOT / ".env")
            ready = adapter.read_readiness()
            sdk = adapter._get_sdk()
            u_off = UUID(ready["offers_dataset_id"])
            u_rul = UUID(ready["rules_dataset_id"])
            serial_ms: list[float] = []
            multi_ms: list[float] = []
            for _ in range(3):
                t0 = time.perf_counter()
                await sdk.recall(
                    RECALL_QUERY,
                    query_type=sdk.SearchType.CHUNKS,
                    scope="graph",
                    dataset_ids=[u_off],
                    top_k=8,
                    only_context=False,
                )
                await sdk.recall(
                    RECALL_QUERY,
                    query_type=sdk.SearchType.CHUNKS,
                    scope="graph",
                    dataset_ids=[u_rul],
                    top_k=8,
                    only_context=False,
                )
                serial_ms.append((time.perf_counter() - t0) * 1000.0)

                t1 = time.perf_counter()
                await sdk.recall(
                    RECALL_QUERY,
                    query_type=sdk.SearchType.CHUNKS,
                    scope="graph",
                    dataset_ids=[u_off, u_rul],
                    top_k=8,
                    only_context=False,
                )
                multi_ms.append((time.perf_counter() - t1) * 1000.0)

            # 9. M5: Independent missing-store ablation (remove Cognee stores, keep ready.json)
            hits_before = (await cluster.broker_health())["telemetry"]["request_count"]
            shutil.rmtree(paths.system_root)
            shutil.rmtree(paths.data_root)
            assert paths.ready_file.is_file()

            rc_m5, m5_out, _err_m5 = await asyncio.to_thread(
                _run_market,
                ["buy", "--broker-port", str(base_port)],
                env=base_env,
            )
            assert rc_m5 != 0
            assert m5_out.get("status") == "error"
            assert m5_out.get("reason_code") in M5_REFUSAL_CODES, m5_out
            hits_after = (await cluster.broker_health())["telemetry"]["request_count"]
            assert hits_after == hits_before, "Relay must receive ZERO requests during M5 ablation!"

            return {
                "offers_dataset_id": load_out["offers_dataset_id"],
                "rules_dataset_id": load_out["rules_dataset_id"],
                "build_dataset_id": lb_out["build_dataset_id"],
                "build_checkpoint_id": lb_out["checkpoint_id"],
                "graph_status": load_out.get("graph_status"),
                "graph_links_count": len(load_out.get("graph_links", [])),
                "pids": {
                    "load": load_out["pid"],
                    "ask1": ask1["pid"],
                    "buy1": buy1["pid"],
                    "buy2": buy2["pid"],
                    "ask_build": ab_out["pid"],
                },
                "serial_recall_median_ms": round(statistics.median(serial_ms), 2),
                "multi_uuid_recall_median_ms": round(statistics.median(multi_ms), 2),
                "recall_speedup_x": round(
                    statistics.median(serial_ms) / max(0.01, statistics.median(multi_ms)), 2
                ),
            }
        finally:
            await cluster.stop()

    summary = asyncio.run(_run_with_peers())
    report_log = paths.logs_dir / "live_e2e_summary.json"
    report_log.parent.mkdir(parents=True, exist_ok=True)
    report_log.write_text(json.dumps(summary, indent=2), encoding="utf-8")
