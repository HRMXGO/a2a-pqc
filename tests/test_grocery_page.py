"""Grocery page rendering, logos, receipt, download, restart, and voice handlers in Node (page_harness.mjs)."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from market.buyer import BuyerService
from market.groceries import USUAL_LIST
from market.memory import MemoryAdapter, resolve_run_paths
from market.peers import MarketplaceClient
from market.voice import VoiceGuard
from market.web import InProcessBuyerBackend, create_web_app
from market.wire import init_run_crypto
from tests.test_memory import FakeCogneeSDK, _write_seed_files
from tests.test_peers import _free_port_block, _start_inprocess_cluster, _stop_inprocess_cluster
from tests.test_session_memory import make_store
from tests.test_voice import Clock

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "market" / "static"
HARNESS = ROOT / "tests" / "page_harness.mjs"
GROCERIES_FILE = ROOT / "data" / "groceries.txt"
NODE = shutil.which("node")
ALL_TEST_SELLERS = ("mint", "pine", "corner", "greenleaf", "harvest", "valley")


def _no_credit(obj: Any) -> None:
    """AC-6: no rendered grocery DOM text or spoken output may contain 'credit'."""
    assert "credit" not in json.dumps(obj).casefold(), obj


def _drive_grocery(tmp_path: Path, scenario: str, *, load_groceries: bool = True) -> dict[str, Any]:
    paths = resolve_run_paths(run=f"gpage{scenario.replace('_', '')[:16]}", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths, grocery_seed="demo")
    sdk = FakeCogneeSDK()
    store, _sess_cognee, _sess_cache = make_store()
    ticks = [0]

    def _clock() -> datetime:
        ticks[0] += 1
        return datetime(2026, 12, 16, 17, 0, ticks[0], tzinfo=UTC)

    adapter = MemoryAdapter(paths, sdk=sdk, session_store=store, clock=_clock)
    offers_file, brief_file = _write_seed_files(tmp_path)
    base = _free_port_block(len(ALL_TEST_SELLERS) + 2)
    web_port = base + len(ALL_TEST_SELLERS) + 1

    async def main() -> dict[str, Any]:
        await adapter.load_seeds(offers_file, brief_file)
        if load_groceries:
            await adapter.load_groceries(GROCERIES_FILE)
        cluster = await _start_inprocess_cluster(paths, base, sellers=ALL_TEST_SELLERS)
        client = MarketplaceClient(paths, broker_port=base)
        service = BuyerService(adapter, client=client)
        guard = VoiceGuard.for_run(paths.run_dir, clock=Clock())
        app = create_web_app(
            paths,
            InProcessBuyerBackend(service, initial_pid=101),
            port=web_port,
            env={},
            voice_guard=guard,
        )
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", web_port).start()
        try:
            t0 = time.perf_counter()
            proc = await asyncio.create_subprocess_exec(
                NODE,
                str(HARNESS),
                f"http://127.0.0.1:{web_port}",
                str(STATIC / "index.html"),
                str(STATIC / "app.js"),
                scenario,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={**os.environ, "TZ": "UTC"},
            )
            out, err = await asyncio.wait_for(proc.communicate(), timeout=60)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            assert proc.returncode == 0, err.decode()[-2000:]
            payload = json.loads(out.decode().strip().splitlines()[-1])
            payload["elapsed_ms"] = elapsed_ms
            return payload
        finally:
            await runner.cleanup()
            await client.close()
            await _stop_inprocess_cluster(cluster)

    return asyncio.run(main())


@pytest.mark.skipif(NODE is None, reason="Node.js is needed to run the page script")
def test_grocery_unscored_page_shows_logos_distance_delivery_and_no_credits(tmp_path: Path) -> None:
    result = _drive_grocery(tmp_path, "grocery_unscored", load_groceries=False)
    step = result["steps"]["unscored"]
    _no_credit(step)

    assert step["title"] == "4 demo sellers online"
    assert step["headline"] == "Get this week's groceries delivered."
    assert step["style_label"] == "Produce"
    assert step["budget_label"] == "Budget per week"
    assert step["rule"] == "Grocery memory isn't loaded, so these stores are listed but not scored."

    expected_logos = {
        "Corner Fresh": "/static/logos/corner.svg",
        "Greenleaf Market": "/static/logos/greenleaf.svg",
        "Harvest Co-op": "/static/logos/harvest.svg",
        "Valley Organics": "/static/logos/valley.svg",
    }
    by_company = {c["company"]: c for c in step["cards"]}
    assert set(by_company) == set(expected_logos)
    for company, logo_src in expected_logos.items():
        card = by_company[company]
        assert card["head_imgs"] == [{"src": logo_src, "alt": "", "cls": "logo"}]
        assert card["head_initials"] == []
        assert card["card_imgs"] == [{"src": logo_src, "alt": "", "cls": "logo"}]

    assert any("4.2 mi" in t and "$7 delivery" in t and "Not scored" in t for t in by_company["Corner Fresh"]["tiers"])
    assert any("1.1 mi" in t and "$3 delivery" in t and "Not scored" in t for t in by_company["Greenleaf Market"]["tiers"])
    assert any("2.5 mi" in t and "$5 delivery" in t and "Not scored" in t for t in by_company["Harvest Co-op"]["tiers"])
    assert any("9.8 mi" in t and "$14 delivery" in t and "Not scored" in t for t in by_company["Valley Organics"]["tiers"])


@pytest.mark.skipif(NODE is None, reason="Node.js is needed to run the page script")
def test_grocery_page_full_flow_logos_f8_v2_v3_and_voice(tmp_path: Path) -> None:
    result = _drive_grocery(tmp_path, "grocery", load_groceries=True)
    steps = result["steps"]

    # AC-4: caption sellers keep plain letter initials and have no SVG logos.
    for card in steps["captions"]["cards"]:
        assert card["head_imgs"] == []
        assert card["card_imgs"] == []
        assert len(card["head_initials"]) == 1 and len(card["head_initials"][0]) == 1

    # V3: clarify options include Groceries, and not_offered text includes groceries.
    assert "Groceries" in steps["clarify_options"]
    assert steps["not_offered"] == {
        "title": "No seller offers that here",
        "explanation": "💡House can buy workshop captions, a contract review or groceries.",
    }

    # Week 1 scored search: logos, F8 outcome, dollar request_budget, Produce/Budget per week, AC-6.
    w1 = steps["week1"]
    _no_credit(w1)
    assert w1["title"] == "💡House recommends Corner Fresh"
    assert w1["headline"] == "Get this week's groceries delivered."
    assert w1["budget_label"] == "Budget per week"
    assert w1["memory"]["label"] == "Produce"
    assert w1["memory"]["budget"] == "$60 a week, delivery included"
    assert "grocery brief (B3)" in w1["memory"]["source"]
    assert "💡House picked the best list match, then the lowest delivered total that fits your rules." in w1["explanation"]
    assert "You asked to spend at most $60." in w1["explanation"]
    assert w1["choice_info"] == "Corner Fresh · Conventional produce · $45 delivered"
    assert w1["buy_button"] == "Ask 💡House to buy groceries"
    assert any("Budget $60" in line for line in w1["chat_tail"])
    for card in w1["cards"]:
        assert len(card["head_imgs"]) == 1 and card["head_imgs"][0]["alt"] == ""
        assert card["head_initials"] == []
        assert len(card["card_imgs"]) == 1 and card["card_imgs"][0]["src"] == card["head_imgs"][0]["src"]

    # Week 1 Tap Buy: SD2 week/total sent on /api/buy, receipt logo + table, V2a download receipt.
    buy_calls = [c["body"] for c in result["calls"] if c["path"] == "/api/buy"]
    assert len(buy_calls) == 1
    assert buy_calls[0]["offer_id"] == "G1"
    assert buy_calls[0]["week"] == 1
    assert buy_calls[0]["total"] == 45
    assert buy_calls[0]["items"] == list(USUAL_LIST)

    w1b = steps["week1_bought"]
    _no_credit(w1b)
    rec1 = w1b["receipt"]
    assert rec1["visible"] is True
    assert rec1["heading"] == "Week 1 delivery from Corner Fresh"
    assert rec1["icon_hidden"] is True
    assert rec1["logo_hidden"] is False
    assert rec1["logo_src"] == "/static/logos/corner.svg"
    assert rec1["logo_alt"] == ""
    assert rec1["download_label"] == "Download receipt"
    assert len(rec1["body_rows"]) == 7
    assert rec1["foot_rows"] == ["Delivery fee | $7", "Total | $45"]
    # V2a: #btn-download downloads text/plain receipt (NOT undefined .vtt).
    dl = w1b["download"]
    assert dl["filename"] == "harbor-corner-conventional-receipt.txt"
    assert dl["type"] == "text/plain;charset=utf-8"
    assert dl["text"] and "Corner Fresh" in dl["text"] and "$45" in dl["text"]

    # V2b (post-purchase fallback): restart with cleared searched falls back to "groceries", not "contract review".
    rb = steps["restart_after_buy"]
    _no_credit(rb)
    assert rb["ask_calls"] == [{"query": "groceries"}]

    # A6 greeting after pinning organic rule.
    _no_credit(steps["greeting"])
    assert steps["greeting"]["log"] == ["💡House | I remember: organic produce, $60 budget."]

    # Week 2 8-item search: exact §5.13 tier row strings, rejected rows, Harvest 7/8 reason, AC-6.
    w2 = steps["week2"]
    _no_credit(w2)
    assert w2["title"] == "💡House recommends Greenleaf Market"
    assert w2["budget_label"] == "Budget per week"
    assert w2["memory"]["style"] == "Organic produce required"
    assert w2["memory"]["budget"] == "$60 a week, delivery included"
    by_company = {c["company"]: c for c in w2["cards"]}
    greenleaf_tiers = by_company["Greenleaf Market"]["tiers"]
    assert any(
        "Organic produce · 8/8 items · $52 + $3 delivery = $55 · 1.1 mi" in t["text"]
        and not t["rejected"]
        for t in greenleaf_tiers
    )
    assert any(t["rejected"] and t["reason"] == "Rejected · Not organic" for t in greenleaf_tiers)
    assert any(
        "Organic produce · 7/8 items · $50 + $5 delivery = $55 · 2.5 mi" in t["text"]
        and "7/8 items: no avocados" in t["text"]
        and "Fewer of your items than Greenleaf (7 vs 8)." in t["text"]
        for t in by_company["Harvest Co-op"]["tiers"]
    )
    assert any(
        t["rejected"] and t["reason"] == "Rejected · Over budget: $63 > $60"
        for t in by_company["Valley Organics"]["tiers"]
    )
    assert any(
        t["rejected"] and t["reason"] == "Rejected · Not organic"
        for t in by_company["Corner Fresh"]["tiers"]
    )

    # V2b: restart snapshots narrowing() before clearDecision() and forwards items/line/budget to /api/ask.
    rw2 = steps["restart_week2"]
    _no_credit(rw2)
    eight = list(USUAL_LIST) + ["avocados"]
    assert rw2["ask_calls"] == [{"query": "groceries", "budget": 60, "items": eight, "line": "organic"}]

    # §18.3: Voice challenge + confirm buys Greenleaf organic ($55) with muted read-back and grocery receipt.
    vb = steps["voice_bought"]
    _no_credit(vb)
    assert vb["title"] == "💡House ordered from Greenleaf Market for $55"
    rec2 = vb["receipt"]
    assert rec2["visible"] is True
    assert rec2["heading"] == "Week 2 delivery from Greenleaf Market"
    assert rec2["logo_hidden"] is False and rec2["logo_src"] == "/static/logos/greenleaf.svg"
    assert len(rec2["body_rows"]) == 8
    assert rec2["foot_rows"] == ["Delivery fee | $3", "Total | $55"]
    # SD9: /api/voice/challenge sends narrowing (items/line/budget) and NEVER week/total.
    ch_call = next(c["body"] for c in vb["voice_calls"] if c["path"] == "/api/voice/challenge")
    assert ch_call["offer_id"] == "G3"
    assert ch_call["items"] == eight and ch_call["line"] == "organic" and ch_call["budget"] == 60
    assert "week" not in ch_call and "total" not in ch_call
    # Read-back was spoken with mic muted, and spoken receipt was delivered.
    assert any(
        s["muted"] and "To confirm, say: buy Greenleaf, organic, fifty five dollars." in s["text"]
        for s in vb["spoken"]
    )
    assert any("Bought Greenleaf, 55 dollars delivered." in s["text"] for s in vb["spoken"])
