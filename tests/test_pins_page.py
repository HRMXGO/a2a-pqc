"""The page with pinned notes: app.js in Node (tests/page_harness.mjs) against a real local web app.

The web app runs over the chat test market (fake Cognee and session cache, mocked sellers), so
the page's own fetches, rendering and buttons are exercised without any network.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web

from market.web import InProcessBuyerBackend, create_web_app
from tests.test_chat_web import Market
from tests.test_contract_market import CONTRACTS_FILE
from tests.test_peers import _free_port_block

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "market" / "static"
HARNESS = ROOT / "tests" / "page_harness.mjs"
NODE = shutil.which("node")


def _drive(tmp_path: Path, scenario: str) -> dict[str, Any]:
    market = Market(tmp_path)

    async def main() -> dict[str, Any]:
        await market.service.load(*market.seeds)
        await market.service.load_contracts(CONTRACTS_FILE)
        port = _free_port_block(1)
        app = create_web_app(market.paths, InProcessBuyerBackend(market.service, initial_pid=91), port=port, env={})
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", port).start()
        try:
            proc = await asyncio.create_subprocess_exec(
                NODE, str(HARNESS), f"http://127.0.0.1:{port}", str(STATIC / "index.html"), str(STATIC / "app.js"),
                scenario, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env={**os.environ, "TZ": "UTC"},
            )
            out, err = await asyncio.wait_for(proc.communicate(), timeout=60)
            assert proc.returncode == 0, err.decode()[-2000:]
            return json.loads(out.decode().strip().splitlines()[-1])
        finally:
            await runner.cleanup()

    return asyncio.run(main())


@pytest.mark.skipif(NODE is None, reason="Node.js is needed to run the page script")
def test_the_page_pins_a_permanent_note_greets_with_it_and_unpins_it(tmp_path: Path) -> None:
    steps = _drive(tmp_path, "pins")["steps"]
    assert steps["start"] == {"log": [], "notes_hidden": True}

    pinned = steps["pinned"]
    content = "Workshop captions must include speaker names, within 4 credits, never from Oak."
    # The pin quotes the buyer's own words, as Cognee kept them, with the time they were said.
    assert re.fullmatch(
        rf"Pinned rule \| {re.escape(content)} \| “From now on always speaker names, up to 4 credits, never Oak” "
        r"\(your words, \d\d:\d\d\) \| Your latest rule in 💡House’s long-term memory\. New conversations start "
        r"with it\. \| Unpin",
        pinned["notes"][0],
    )
    assert any(f"💡House · Pinned | Pinned: new conversations start with “{content}”." in line for line in pinned["log"])

    fresh = steps["fresh"]
    assert fresh["log"] == ["💡House | I remember: speaker names, max 4 credits, not Oak."]
    assert len(fresh["notes"]) == 1 and fresh["notes"][0].startswith("Pinned rule")

    applied = steps["applied"]
    assert applied["log"][0].startswith("💡House | Starting from your pinned notes.")
    assert applied["query"] == "captions with speaker names"

    unpinned = steps["unpinned"]
    assert unpinned["log"][-1] == (
        f"💡House · Pinned | Unpinned “{content}”. Your caption rule is back to the brief: basic captions within "
        "5 credits (v2); the history stays in Cognee."
    )
    assert not any(note.startswith("Pinned") for note in unpinned["notes"])
