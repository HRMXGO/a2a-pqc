"""Manual latency and footprint benchmark for scoped directory, cards, quotes, and 10-role cluster.

Run by hand (not collected by pytest):
    PYTHONPATH=. python tests/bench_directory.py
"""

from __future__ import annotations

import asyncio
import resource
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from market.buyer import SELLER_REGISTRY, _registry_candidate_sellers, _search_terms
from market.groceries import USUAL_LIST, flyer, quote
from market.memory import resolve_run_paths
from market.peers import (
    MarketplaceClient,
    PeerCluster,
    _agent_card,
    _card_params,
)
from market.wire import TLS_LEAF_ROLES, init_run_crypto, make_epoch
from tests.test_peers import _free_port_block, _start_inprocess_cluster, _stop_inprocess_cluster

REPO_ROOT = Path(__file__).resolve().parents[1]


def _percentile(samples: list[float], pct: float) -> float:
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, int(len(ordered) * pct)))
    return ordered[idx]


def _prematch(query: str) -> list[str]:
    return _registry_candidate_sellers(_search_terms(query))


async def _bench_directory(tmp_dir: Path) -> dict[str, Any]:
    paths = resolve_run_paths(run="benchdir", env={"APP_STATE_DIR": str(tmp_dir / "st")})
    init_run_crypto(paths, grocery_seed="demo")
    all_sellers = tuple(SELLER_REGISTRY)
    base = _free_port_block(len(all_sellers) + 1)
    cluster = await _start_inprocess_cluster(paths, base, sellers=all_sellers)
    client = MarketplaceClient(paths, broker_port=base)
    try:
        scopes: dict[str, tuple[str, ...] | None] = {
            "unscoped_9": None,
            "captions_3": ("mint", "pine", "oak"),
            "contracts_2": ("cedar", "willow"),
            "groceries_4": ("corner", "greenleaf", "harvest", "valley"),
        }
        results: dict[str, dict[str, float]] = {}
        for label, scope in scopes.items():
            for _ in range(30):
                await client.discover(sellers=scope)
            samples: list[float] = []
            for _ in range(400):
                t0 = time.perf_counter()
                await client.discover(sellers=scope)
                samples.append((time.perf_counter() - t0) * 1000.0)
            results[label] = {
                "p50_ms": round(statistics.median(samples), 3),
                "p95_ms": round(_percentile(samples, 0.95), 3),
            }
        # Unmatched query (registry pre-match only, 0 network calls)
        t0 = time.perf_counter()
        for _ in range(20_000):
            assert _prematch("boba tea nearby") == []
        unmatched_us = (time.perf_counter() - t0) / 20_000 * 1e6
        results["unmatched_prematch"] = {"mean_us": round(unmatched_us, 3)}
        return results
    finally:
        await client.close()
        await _stop_inprocess_cluster(cluster)


def _bench_pure() -> dict[str, float]:
    epoch = make_epoch()
    card = _agent_card("greenleaf", 9443, epoch, seed="demo")
    # Warm cache
    _card_params(card, "greenleaf", 9443, seed="demo")
    n = 20_000
    t0 = time.perf_counter()
    for _ in range(n):
        _card_params(card, "greenleaf", 9443, seed="demo")
    card_check_us = (time.perf_counter() - t0) / n * 1e6

    rows = flyer("demo", "G3")
    eight = USUAL_LIST + ("avocados",)
    t0 = time.perf_counter()
    for _ in range(n):
        quote(rows, 3, 2, eight)
    quote_us = (time.perf_counter() - t0) / n * 1e6
    return {
        "card_check_us": round(card_check_us, 3),
        "quote_8_items_us": round(quote_us, 3),
    }


async def _bench_cluster_start(tmp_dir: Path) -> dict[str, Any]:
    paths = resolve_run_paths(run="benchcluster", env={"APP_STATE_DIR": str(tmp_dir / "cl")})
    init_run_crypto(paths, grocery_seed="demo")
    times: list[float] = []
    for _ in range(3):
        base = _free_port_block(len(TLS_LEAF_ROLES))
        cluster = PeerCluster(paths, base_port=base, repo_root=REPO_ROOT)
        t0 = time.perf_counter()
        try:
            await cluster.start(timeout_s=30.0)
            times.append(round(time.perf_counter() - t0, 3))
        finally:
            await cluster.stop()
    # Measure single peer process RSS after importing market.peers.
    code = (
        "import resource, sys, market.peers; "
        "rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss; "
        "print(rss / (1024*1024) if sys.platform == 'darwin' else rss / 1024)"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, check=True, cwd=str(REPO_ROOT),
    )
    rss_mb = round(float(proc.stdout.strip()), 1)
    return {
        "roles": len(TLS_LEAF_ROLES),
        "cluster_start_s": times,
        "peer_rss_mb": rss_mb,
        "estimated_9_sellers_plus_broker_mb": round(rss_mb * len(TLS_LEAF_ROLES), 1),
    }


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        dir_stats = asyncio.run(_bench_directory(tmp_dir))
        pure_stats = _bench_pure()
        cluster_stats = asyncio.run(_bench_cluster_start(tmp_dir))
    print("DIRECTORY:", dir_stats)
    print("PURE:", pure_stats)
    print("CLUSTER:", cluster_stats)


if __name__ == "__main__":
    main()
