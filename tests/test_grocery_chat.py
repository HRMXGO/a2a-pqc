"""Full approved grocery demo script (A1-A9e) end-to-end through the real web app and sealed TLS 1.3 cluster."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiohttp
import pytest

from market.buyer import BuyerService
from market.groceries import USUAL_LIST
from market.memory import MemoryAdapter, read_grocery_orders, resolve_run_paths
from market.peers import MarketplaceClient, STATS_KEY
from market.voice import LEDGER_FILE, VoiceGuard
from market.web import InProcessBuyerBackend, create_web_app
from market.wire import init_run_crypto
from tests.test_chat_web import HEADERS, ORIGIN
from tests.test_memory import FakeCogneeSDK, _write_seed_files
from tests.test_peers import _free_port_block, _start_inprocess_cluster, _stop_inprocess_cluster
from tests.test_session_memory import make_store
from tests.test_voice import Clock
from tests.test_web_t7_fixes import _serve

REPO_ROOT = Path(__file__).resolve().parent.parent
GROCERIES_FILE = REPO_ROOT / "data" / "groceries.txt"
GROCERY_IDS = ("corner", "greenleaf", "harvest", "valley")


def _no_credit(payload: Any) -> None:
    """AC-6: no grocery response, spoken line, card or receipt may contain 'credit'."""
    assert "credit" not in json.dumps(payload).casefold(), payload


def test_full_demo_script_a1_through_a9_with_real_sealed_grocery_cluster(tmp_path: Path) -> None:
    paths = resolve_run_paths(run="grocdemo", env={"APP_STATE_DIR": str(tmp_path / "st")})
    init_run_crypto(paths, grocery_seed="demo")
    sdk = FakeCogneeSDK()
    store, _sess_cognee, _sess_cache = make_store()
    ticks = [0]

    def _clock() -> datetime:
        ticks[0] += 1
        return datetime(2026, 12, 16, 17, 0, ticks[0], tzinfo=UTC)

    adapter = MemoryAdapter(paths, sdk=sdk, session_store=store, clock=_clock)
    offers_file, brief_file = _write_seed_files(tmp_path)
    base = _free_port_block(5)

    async def _run() -> None:
        await adapter.load_seeds(offers_file, brief_file)
        await adapter.load_groceries(GROCERIES_FILE)
        cluster = await _start_inprocess_cluster(paths, base, sellers=GROCERY_IDS)
        client = MarketplaceClient(paths, broker_port=base)
        service = BuyerService(adapter, client=client)
        clock = Clock()
        guard = VoiceGuard.for_run(paths.run_dir, clock=clock)
        app = create_web_app(
            paths,
            InProcessBuyerBackend(service, initial_pid=101),
            env={"MARKET_ORIGIN": ORIGIN},
            voice_guard=guard,
        )
        runner, port = await _serve(app)
        http = aiohttp.ClientSession(trust_env=False, headers=HEADERS)
        url_base = f"http://127.0.0.1:{port}"

        async def post(op: str, body: Any, expected: int = 200) -> dict[str, Any]:
            async with http.post(f"{url_base}/api/{op}", json=body) as resp:
                data = await resp.json()
                assert resp.status == expected, data
                return data

        try:
            # A2: Week 1 — "Veggies and fruit for the week, under $60"
            a2 = await post("chat", {"message": "Veggies and fruit for the week, under $60"})
            _no_credit(a2)
            sid1 = a2["chat"]["session_id"]
            dec1 = a2["decision"]
            assert dec1["grocery"] == {"week": 1, "items": list(USUAL_LIST), "line": "not_mentioned"}
            assert [(o["record_id"], o["quote"]["total"]) for o in dec1["offers"]] == [
                ("G1", 45), ("G2", 49), ("G3", 55), ("G4", 57), ("G5", 58),
            ]
            assert dec1["selected"]["record_id"] == "G1"
            assert "Corner Fresh fits best: 7 of 7 items, forty five dollars delivered. Should I buy it?" in a2["chat"]["spoken"]

            # SD9: week/total refused on /api/voice/challenge, accepted on /api/buy.
            bad_ch = await post(
                "voice/challenge",
                {"session_id": sid1, "query": "groceries", "offer_id": "G1", "budget": 60, "week": 1, "total": 45},
                expected=400,
            )
            assert bad_ch["reason_code"] == "bad_request"

            # A3: Tap Buy for Corner Fresh (week 1, $45) -> real sealed order, delivery advances to week 2.
            a3 = await post(
                "buy",
                {"query": "groceries", "offer_id": "G1", "budget": 60, "items": list(USUAL_LIST), "week": 1, "total": 45},
            )
            _no_credit(a3)
            assert a3["status"] == "selected"
            assert a3["order"]["seller_id"] == "corner"
            assert a3["order"]["basket"]["week"] == 1
            assert a3["order"]["basket"]["delivery"] == 7
            assert a3["order"]["basket"]["total"] == 45
            assert len(a3["order"]["basket"]["lines"]) == 7
            assert cluster["corner_app"][STATS_KEY]["orders_ok"] == 1
            assert read_grocery_orders(paths) == {"delivered": 1, "last_items": USUAL_LIST}

            # A3b: "Wait, none of this is organic." -> session refinement only, NO note, Week 2 G3 $49 pick.
            a3b = await post("chat", {"session_id": sid1, "message": "Wait, none of this is organic."})
            _no_credit(a3b)
            assert a3b["chat"]["note"] is None
            d3b = a3b["decision"]
            assert d3b["grocery"]["week"] == 2
            assert d3b["selected"]["record_id"] == "G3" and d3b["selected"]["quote"]["total"] == 49
            by3b = {o["record_id"]: o for o in d3b["offers"]}
            assert by3b["G1"]["status_label"] == "Not organic"
            assert by3b["G2"]["status_label"] == "Not organic"
            assert by3b["G4"]["quote"]["total"] == 55 and by3b["G5"]["quote"]["total"] == 58

            # A4: "From now on, my groceries need to be organic." -> note + exact spoken line + G3 $49 pick.
            a4 = await post("chat", {"session_id": sid1, "message": "From now on, my groceries need to be organic."})
            _no_credit(a4)
            assert a4["chat"]["note"]["content"] == "Groceries must be organic."
            assert "I noted: Groceries must be organic. Tap Make this a permanent rule if you want to keep it." in a4["chat"]["spoken"]
            assert a4["decision"]["selected"]["record_id"] == "G3" and a4["decision"]["selected"]["quote"]["total"] == 49
            notes = a4["chat"]["session"]["notes"]
            note_id = notes[-1]["id"]

            # Resume conversation keeps items and line.
            resumed = await post("chat/resume", {"session_id": sid1})
            _no_credit(resumed)
            assert resumed["chat"]["line"] == "organic"
            assert resumed["chat"]["items"] == list(USUAL_LIST)
            assert resumed["decision"]["selected"]["record_id"] == "G3"

            # A5: Tap "Make this a permanent rule" -> F3 v1 with user's words, pinned, exact spoken text.
            a5 = await post("chat/note", {"session_id": sid1, "entry_id": note_id, "action": "permanent"})
            _no_credit(a5)
            assert a5["status"] == "ok"
            assert a5["chat"]["permanent"]["rule"]["ok"] is True
            assert a5["chat"]["permanent"]["rule"]["product"] == "groceries"
            assert a5["chat"]["permanent"]["rule"]["version"] == 1
            assert a5["chat"]["permanent"]["rule"]["reason"]["words"] == "From now on, my groceries need to be organic."
            assert "Saved to LightHouse's long-term memory. Pinned. New conversations will start with it." in a5["chat"]["spoken"]
            pin_id = a5["chat"]["pins"]["pins"][0]["id"]

            # A6: New conversation opens with "I remember: organic produce, $60 budget."
            a6 = await post("chat/pins", {})
            _no_credit(a6)
            assert a6["chat"]["greeting"] == "I remember: organic produce, $60 budget."

            # A7: New conversation — "Same list, plus avocados. Under $60."
            a7 = await post("chat", {"message": "Same list, plus avocados. Under $60."})
            _no_credit(a7)
            sid2 = a7["chat"]["session_id"]
            assert sid2 != sid1
            d7 = a7["decision"]
            eight = list(USUAL_LIST) + ["avocados"]
            assert d7["grocery"] == {"week": 2, "items": eight, "line": "organic"}
            assert d7["selected"]["record_id"] == "G3" and d7["selected"]["quote"]["total"] == 55
            by7 = {o["record_id"]: o for o in d7["offers"]}
            assert by7["G1"]["status_label"] == "Not organic"
            assert by7["G2"]["status_label"] == "Not organic"
            assert by7["G5"]["status_label"] == "Over budget: $63 > $60"
            assert by7["G4"]["eligible"] is True and by7["G4"]["status_label"] == "7/8 items: no avocados"
            assert by7["G4"]["quote"]["total"] == 55
            assert "Greenleaf Market fits best: 8 of 8 items, fifty five dollars delivered. Should I buy it?" in a7["chat"]["spoken"]

            # A9 / A9b (§18): Voice read-back + spoken confirmation buys G3 ($55), ledger untouched (I8).
            ledger_path = paths.run_dir / LEDGER_FILE
            ledger_before = ledger_path.read_bytes() if ledger_path.exists() else None
            ch = await post(
                "voice/challenge",
                {"session_id": sid2, "query": "groceries", "offer_id": "G3", "budget": 60, "items": eight, "line": "organic"},
            )
            _no_credit(ch)
            assert ch["status"] == "challenge"
            assert ch["voice"]["prompt"] == "To confirm, say: buy Greenleaf, organic, fifty five dollars."
            assert ch["voice"]["currency"] == "usd" and ch["voice"]["total"] == 55
            assert "spent" not in ch["voice"] and "cap" not in ch["voice"]

            # A9c: Bare "yes" refused.
            bare = await post(
                "voice/confirm",
                {"session_id": sid2, "challenge_id": ch["voice"]["challenge_id"], "transcript": "yes"},
            )
            assert bare["status"] == "rejected" and bare["voice"]["code"] == "bare_yes"
            assert cluster["greenleaf_app"][STATS_KEY]["orders_ok"] == 0

            # Re-issue and confirm with exact spoken phrase (A9b).
            ch2 = await post(
                "voice/challenge",
                {"session_id": sid2, "query": "groceries", "offer_id": "G3", "budget": 60, "items": eight, "line": "organic"},
            )
            bought = await post(
                "voice/confirm",
                {
                    "session_id": sid2,
                    "challenge_id": ch2["voice"]["challenge_id"],
                    "transcript": "buy Greenleaf, organic, fifty five dollars",
                },
            )
            _no_credit(bought)
            assert bought["status"] == "bought"
            assert bought["voice"]["spoken"] == "Bought Greenleaf, 55 dollars delivered."
            assert bought["order"]["seller_id"] == "greenleaf"
            assert bought["order"]["basket"]["total"] == 55
            assert cluster["greenleaf_app"][STATS_KEY]["orders_ok"] == 1
            assert read_grocery_orders(paths) == {"delivered": 2, "last_items": tuple(eight)}
            ledger_after = ledger_path.read_bytes() if ledger_path.exists() else None
            assert ledger_after == ledger_before  # I8: credit ledger untouched

            # A8: Unpin the organic rule -> F3 v2 returns to brief ("any", $60), history stays.
            a8 = await post("chat/unpin", {"pin_id": pin_id, "session_id": sid2})
            _no_credit(a8)
            assert a8["status"] == "ok"
            recalled = await adapter.recall_grocery_evidence(include_graph=False)
            assert recalled["decision"]["effective_rule"] == {"mode": "any", "cap": 60}
            assert len(recalled["decision"]["rules"]) == 3  # B3, F3 v1, F3 v2
        finally:
            await http.close()
            await runner.cleanup()
            await client.close()
            await _stop_inprocess_cluster(cluster)

    asyncio.run(_run())
