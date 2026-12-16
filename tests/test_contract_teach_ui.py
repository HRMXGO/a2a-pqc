"""Teaching Harbor a contract preference from the page, end to end.

The page script runs in Node against a minimal DOM built from index.html (tests/page_harness.mjs),
talking to a real local web app: in-process TLS 1.3 sealed peers and the offline Cognee stand-in.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from market.buyer import BuyerService
from market.memory import MemoryAdapter, resolve_run_paths
from market.peers import PUBLISHED_KEY, MarketplaceClient, create_broker_app, create_seller_app
from market.web import InProcessBuyerBackend, create_web_app
from market.wire import build_server_ssl_context, init_run_crypto
from tests.test_memory import FakeCogneeSDK, _write_seed_files
from tests.test_peers import _free_port_block

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "market" / "static"
HARNESS = ROOT / "tests" / "page_harness.mjs"
NODE = shutil.which("node")


def test_contract_preferences_markup_and_wiring() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "next step" not in js
    depth = html.split('<fieldset id="review-depth"', 1)[1].split("</fieldset>", 1)[0]
    assert "<legend>Review depth</legend>" in depth
    radios = re.findall(r'<input type="radio" name="reviewDepth" [^>]+>', depth)
    assert len(radios) == 2
    assert 'value="scan"' in radios[0] and "checked" in radios[0]
    assert 'value="full"' in radios[1] and "checked" not in radios[1]
    assert "Quick risk scan" in depth and "Full clause review" in depth
    assert 'id="style-label"' in html and 'id="depth-hint"' in html
    assert "Uncapped liability is a deal-breaker" in js
    assert '{ product: "contract_review", mode: reviewDepth.value, cap: budget.valueAsNumber }' in js
    assert 'byId("review-depth").addEventListener("change", updatePreferences)' in js
    assert "Your correction v${latest.version}" in js and "History in Cognee" in js
    assert "once" not in js.split("function ruleSource", 1)[1].split("function showOrder", 1)[0]
    assert "innerHTML" not in js and "localStorage" not in js
    assert not re.search(r"<style\b|\s(?:style|on\w+)=|<script(?![^>]*\bsrc=)", html, re.I)


async def _serve(tmp_path: Path, run: str) -> tuple[list[web.AppRunner], str]:
    paths = resolve_run_paths(run=run, env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths)
    base = _free_port_block(5)
    sellers = {"mint": base + 1, "cedar": base + 2, "willow": base + 3}
    apps = {sid: create_seller_app(paths, sid, broker_port=base) for sid in sellers}
    apps["broker"] = create_broker_app(paths, seller_ports=sellers)
    ports = {**sellers, "broker": base}
    runners = []
    for role in ("broker", *sellers):
        runner = web.AppRunner(apps[role], access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", ports[role], ssl_context=build_server_ssl_context(paths, role)).start()
        runners.append(runner)
    async with asyncio.timeout(5):
        await asyncio.gather(*(apps[sid][PUBLISHED_KEY].wait() for sid in sellers))
    times = iter([datetime(2026, 12, 15, 17, 2, tzinfo=UTC), datetime(2026, 12, 15, 17, 5, 30, tzinfo=UTC)])
    last = [datetime(2026, 12, 15, 17, 9, tzinfo=UTC)]
    adapter = MemoryAdapter(paths, sdk=FakeCogneeSDK(), clock=lambda: next(times, last[0]))
    await adapter.load_seeds(*_write_seed_files(tmp_path))
    await adapter.load_contracts(ROOT / "data" / "contracts.txt")
    service = BuyerService(adapter, client=MarketplaceClient(paths, broker_port=base))
    web_port = base + 4
    app = create_web_app(paths, InProcessBuyerBackend(service, initial_pid=4300), host="127.0.0.1", port=web_port, env={})
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", web_port).start()
    runners.append(runner)
    return runners, f"http://127.0.0.1:{web_port}"


def _drive(tmp_path: Path, run: str, scenario: str) -> dict[str, Any]:
    async def run_page() -> dict[str, Any]:
        runners, url = await _serve(tmp_path, run)
        try:
            proc = await asyncio.create_subprocess_exec(
                NODE, str(HARNESS), url, str(STATIC / "index.html"), str(STATIC / "app.js"), scenario,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                env={**os.environ, "TZ": "UTC"},  # the page shows saved times in local time
            )
            out, err = await asyncio.wait_for(proc.communicate(), timeout=60)
            assert proc.returncode == 0, err.decode()[-2000:]
            return json.loads(out.decode().strip().splitlines()[-1])
        finally:
            for runner in reversed(runners):
                await runner.cleanup()

    return asyncio.run(run_page())


@pytest.mark.skipif(NODE is None, reason="Node.js is needed to run the page script")
def test_page_teaches_harbor_a_contract_preference(tmp_path: Path) -> None:
    result = _drive(tmp_path, "teachui", "contract-teach")
    steps = result["steps"]

    search = steps["search"]
    assert search["title"] == "Harbor recommends Cedar Contract Review"
    assert search["label"] == "Review depth"
    assert search["style"] == "Quick risk scan" and search["budget"] == "Up to 6 credits"
    assert search["source"] == (
        "From your contract brief (B2) in Cognee. Change it any time: Harbor follows your latest rule and keeps the history."
    )
    assert search["rule"] is None
    assert search["change_hidden"] is False and search["testing_hidden"] is False
    assert "contract_offers_v1" in search["sources"] and "contract_rules_v1" in search["sources"]
    assert "B2 Harbor needs a quick contract review within 6 credits." in search["excerpts"]

    form = steps["form"]
    assert form["form_hidden"] is False and form["depth_hidden"] is False and form["caption_style_hidden"] is True
    assert form["depth_hint"] == "A quick risk scan runs the four key risk checks and costs less."
    assert form["save_disabled"] is True and form["budget"] == "6"  # nothing changed yet
    assert form["cap_hint"] == "This is the rule Harbor follows now. Change it to save a new version."
    full = steps["full"]
    assert full["depth_hint"].startswith("Uncapped liability is a deal-breaker")
    assert full["save_disabled"] is False
    assert full["cap_hint"].startswith("Saving replaces Harbor’s current rule. Cognee keeps the earlier versions")

    saved = steps["saved"]
    assert saved["style"] == "Full clause review"
    assert saved["source"] == "Your correction v1 (replaced your contract brief B2). History in Cognee: B2 · v1 17:02."
    assert saved["change_hidden"] is False  # the next rule replaces this one
    assert "F2 v1 Harbor requires a full contract review within 6 credits for B2, saved 2026-12-15T17:02:00Z." in saved["excerpts"]
    assert saved["explanation"].startswith(
        "Version 1 of your rule: Harbor now looks for a full clause review within 6 credits."
    )

    assert steps["again"] == {"save_disabled": True, "budget": "6"}
    saved2 = steps["saved2"]
    assert saved2["style"] == "Quick risk scan" and saved2["budget"] == "Up to 5 credits"
    assert saved2["source"] == (
        "Your correction v2 (replaced v1 from 17:02). History in Cognee: B2 · v1 17:02 · v2 17:05."
    )
    assert "From your correction v2" in saved2["excerpts"] and "From your correction v1" in saved2["excerpts"]

    restarted = steps["restarted"]
    assert restarted["process"] == "Restart · PID 4300 → 4301"
    assert restarted["style"] == "Quick risk scan"
    assert restarted["source"] == saved2["source"]
    assert restarted["explanation"].startswith(
        "After restarting, Harbor found your correction v2 in Cognee. It will look for a quick risk scan within 5 credits."
    )
    assert steps["cut"]["test_button"] == "Ask Harbor to buy a review"
    assert "spent 0 credits" in steps["refused"]["explanation"]

    posts = [c["body"] for c in result["calls"] if c["path"] == "/api/feedback"]
    assert posts == [
        {"product": "contract_review", "mode": "full", "cap": 6},
        {"product": "contract_review", "mode": "scan", "cap": 5},
    ]
    asks = [c["body"]["query"] for c in result["calls"] if c["path"] == "/api/ask"]
    assert asks == ["contract review", "contract review"]  # search, then the restarted buyer's recall


@pytest.mark.skipif(NODE is None, reason="Node.js is needed to run the page script")
def test_page_caption_correction_is_unchanged(tmp_path: Path) -> None:
    result = _drive(tmp_path, "teachcap", "caption-teach")
    steps = result["steps"]
    assert steps["search"]["label"] == "Caption style" and steps["search"]["style"] == "Basic captions"
    assert steps["form"] == {"depth_hidden": True, "caption_style_hidden": False}
    assert steps["saved"]["source"] == (
        "Your correction v1 (replaced your workshop brief B1). History in Cognee: B1 · v1 17:02."
    )
    posts = [c["body"] for c in result["calls"] if c["path"] == "/api/feedback"]
    assert posts == [{"mode": "speakers", "cap": 5}]
