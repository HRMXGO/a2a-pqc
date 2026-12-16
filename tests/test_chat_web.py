"""POST /api/chat end to end: real web app, ranking and memory adapter; fake Cognee and directory.

The model (mocked) only reads intent. These tests check that the existing deterministic ranking
scores the offers, that a buyer budget only tightens the cap, and that chat never buys or writes.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import aiohttp
import pytest

from market.buyer import BuyerService
from market.intent import GeminiDecisionReader, IntentReader
from market.memory import MemoryAdapter, resolve_run_paths
from market.web import CSRF_HEADER, CSRF_VALUE, InProcessBuyerBackend, create_web_app
from tests.test_contract_market import CONTRACTS_FILE, _rows_from_registry
from tests.test_intent import FAKE_KEY, FakeDecisions, _answers, _StatusError
from tests.test_memory import FakeCogneeSDK, _write_seed_files
from tests.test_session_memory import make_store
from tests.test_web_t7_fixes import _serve

ORIGIN = "http://chat.test"
HEADERS = {"Origin": ORIGIN, CSRF_HEADER: CSRF_VALUE}
STATIC = Path(__file__).resolve().parent.parent / "market" / "static"


# Correction versions carry the time they were saved; the tests fix it.
SAVED_AT = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
SAVED = "2026-12-15T10:00:00Z"


class Market:
    def __init__(self, tmp_path: Path) -> None:
        self.sdk = FakeCogneeSDK()
        paths = resolve_run_paths(run="chat", env={"APP_STATE_DIR": str(tmp_path / "state")})
        self.paths = paths
        # Chat turns and notes go to Cognee's session APIs (faked cache, real Cognee helpers).
        self.store, self.session_cognee, self.session_cache = make_store()
        self.adapter = MemoryAdapter(paths, sdk=self.sdk, session_store=self.store, clock=lambda: SAVED_AT)
        self.client = AsyncMock()
        self.client.discover.return_value = _rows_from_registry()
        self.client.execute_order.side_effect = lambda tier, required_mode: {
            "order_elapsed_ms": 3.0, "seller_id": tier["seller_id"], "offer_id": tier["record_id"],
            "credits": tier["credits"], "mode": tier["mode"],
        }
        self.service = BuyerService(self.adapter, client=self.client)
        self.seeds = _write_seed_files(tmp_path)
        self.recalls_after_seeding = 0

    def untouched(self) -> bool:
        """No directory lookup and no memory recall since seeding."""
        return self.client.discover.await_count == 0 and len(self.sdk.recall_calls) == self.recalls_after_seeding


async def _session(market: Market, reader: IntentReader | None = None):
    app = create_web_app(
        market.paths, InProcessBuyerBackend(market.service, initial_pid=77),
        env={"MARKET_ORIGIN": ORIGIN}, intent_reader=reader,
    )
    runner, port = await _serve(app)
    session = aiohttp.ClientSession(trust_env=False, headers=HEADERS)
    base = f"http://127.0.0.1:{port}"

    async def post(op: str, body: Any, expected: int = 200) -> dict[str, Any]:
        async with session.post(f"{base}/api/{op}", json=body) as response:
            payload = await response.json()
            assert response.status == expected, payload
            return payload

    async def close() -> None:
        await session.close()
        await runner.cleanup()

    return post, session, base, close


def _run(market: Market, scenario, reader: IntentReader | None = None, *, seed: bool = True) -> None:
    async def main() -> None:
        if seed:
            await market.service.load(*market.seeds)
            # Contract offers and brief B2 live in Cognee too (load-contracts).
            await market.service.load_contracts(CONTRACTS_FILE)
        post, session, base, close = await _session(market, reader)
        # Startup checks the pinned notes against long-term memory; count recalls after it.
        market.recalls_after_seeding = len(market.sdk.recall_calls)
        try:
            await scenario(post, session, base)
        finally:
            await close()

    asyncio.run(main())


def test_chat_is_behind_the_same_origin_csrf_and_body_guards(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        body = json.dumps({"message": "captions"})
        for headers, code in [
            ({"Origin": "https://evil.example", CSRF_HEADER: CSRF_VALUE}, "forbidden_origin"),
            ({"Origin": ORIGIN, CSRF_HEADER: "0"}, "missing_csrf_header"),
        ]:
            async with aiohttp.ClientSession(trust_env=False) as other:
                async with other.post(f"{base}/api/chat", data=body, headers={**headers, "Content-Type": "application/json"}) as r:
                    assert r.status == 403 and (await r.json())["reason_code"] == code
                    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
        async with session.post(f"{base}/api/chat", data=b"x" * 5000, headers={"Content-Type": "application/json"}) as r:
            assert r.status == 400
        for bad in [{}, {"message": ""}, {"message": "hi", "extra": 1}, {"message": "x" * 601},
                    {"message": "hi", "resolved": {"product": "pizza"}}, {"message": "hi", "resolved": {"budget": True}}]:
            assert (await post("chat", bad, 400))["reason_code"] == "bad_request"
        assert market.untouched()

    _run(market, scenario)


def test_chat_runs_the_scored_search_with_the_buyers_budget(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        writes = len(market.sdk.remember_calls)
        data = await post("chat", {"message": "I need captions with speaker names for my workshop, max 5 credits"})
        chat = data["chat"]
        assert chat["status"] == "search" and chat["query"] == "captions with speaker names" and chat["budget"] == 5
        assert chat["intent"]["parser"]["name"] == "keywords" and chat["intent"]["parser"]["latency_ms"] >= 0
        assert chat["session_id"].startswith("chat-") and chat["note"] is None
        assert [c["layer"] for c in chat["confirmations"]] == ["session"]
        assert data["status"] == "selected" and data["query"] == "captions with speaker names"
        decision = data["decision"]
        assert [(o["record_id"], o["eligible"], o["score"]) for o in decision["offers"]] == [
            ("P1", True, 100), ("O1", True, 98),
        ]
        assert decision["selected"]["record_id"] == "P1"
        assert decision["effective_rule"] == {"mode": "basic", "cap": 5}  # the remembered rule is unchanged
        assert decision["budget"] == {"requested": 5, "rule_cap": 5, "applied": 5}
        assert data["job"]["request_budget"] == 5 and data["job"]["budget_cap"] == 5
        first = data["timeline"][0]
        assert first["step"] == "Read your message" and first["elapsed_ms"] == chat["intent"]["parser"]["latency_ms"]
        assert "at most 5 credits" in data["timeline"][2]["detail"]

        # A tighter budget only narrows the cap the existing ranking applies.
        tight = await post("chat", {"message": "captions with speaker names, max 4 credits"})
        assert [(o["record_id"], o["eligible"], o["status_label"]) for o in tight["decision"]["offers"]] == [
            ("P1", True, "Available"), ("O1", False, "Over budget"),
        ]
        none = await post("chat", {"message": "captions with speaker names, under 4 credits"})
        assert none["status"] == "refused" and none["decision"]["selected"] is None
        assert "within 3 credits" in none["decision"]["summary"]

        # A budget above the remembered rule never loosens it.
        loose = await post("chat", {"message": "captions with speaker names, max 9 credits"})
        assert loose["decision"]["budget"] == {"requested": 9, "rule_cap": 5, "applied": 5}
        assert "kept 5" in loose["timeline"][2]["detail"]

        assert market.client.execute_order.await_count == 0
        assert len(market.sdk.remember_calls) == writes

    _run(market, scenario)


def test_buy_rechecks_the_chat_budget_and_only_tightens(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        query = "captions with speaker names"
        refused = await post("buy", {"query": query, "offer_id": "O1", "budget": 4}, 409)
        assert refused["status"] == "refused" and "order" not in refused
        assert market.client.execute_order.await_count == 0
        ok = await post("buy", {"query": query, "offer_id": "P1", "budget": 4})
        assert ok["order"]["offer_id"] == "P1" and ok["decision"]["budget"]["applied"] == 4
        # Without a chat budget the remembered 5-credit rule still governs.
        assert (await post("buy", {"query": query, "offer_id": "O1"}))["order"]["offer_id"] == "O1"
        assert market.client.execute_order.await_count == 2
        searched = await post("ask", {"query": query, "budget": 4})
        assert searched["decision"]["budget"]["applied"] == 4
        for bad in [True, 0, 100, "4", 4.0, None]:
            await post("ask", {"query": query, "budget": bad}, 400)
            await post("buy", {"query": query, "offer_id": "P1", "budget": bad}, 400)
        await post("buy", {"query": query, "offer_id": "P1", "credits": 4}, 400)
        assert market.client.execute_order.await_count == 2

    _run(market, scenario)


def test_chat_clarifies_or_declines_without_contacting_sellers(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        asked = await post("chat", {"message": "boba tea nearby"})
        assert asked["status"] == "clarify" and asked["chat"]["clarify"]["slot"] == "product"
        assert [o["value"] for o in asked["chat"]["clarify"]["options"]] == ["captions", "contract_review", "not_offered"]
        declined = await post("chat", {"message": "boba tea nearby", "resolved": {"product": "not_offered"}})
        assert declined["status"] == "not_offered" and "No seller" in declined["chat"]["reply"]
        style = await post("chat", {"message": "basic captions with speaker names for my workshop"})
        assert style["chat"]["clarify"]["slot"] == "caption_style"
        assert market.untouched()

        answered = await post("chat", {
            "message": "basic captions with speaker names for my workshop",
            "replies": ["max 4 credits"], "resolved": {"caption_style": "speakers"},
        })
        assert answered["chat"]["query"] == "captions with speaker names" and answered["chat"]["budget"] == 4
        assert answered["chat"]["intent"]["slots"]["caption_style"]["source"] == "you"
        assert answered["decision"]["selected"]["record_id"] == "P1"

    _run(market, scenario)


def test_chat_finds_a_quick_contract_scan_within_budget(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        data = await post("chat", {"message": "Quick risk scan of our NDA, up to 4 credits"})
        assert data["chat"]["query"] == "quick risk scan contract review"
        assert [o["record_id"] for o in data["decision"]["offers"]] == ["C1"]
        assert data["decision"]["selected"]["record_id"] == "C1"
        assert data["job"]["request_budget"] == 4 and data["job"]["applied_cap"] == 4
        assert data["job"]["budget_cap"] == 6  # Harbor's contract brief is unchanged
        full = await post("chat", {"message": "full clause review of the contract, max 5 credits"})
        assert [(o["record_id"], o["eligible"]) for o in full["decision"]["offers"]] == [("W1", True), ("C2", False)]
        remember = await post("chat", {"message": "contract review, always remember this"})
        assert remember["chat"]["note"] is None and "Tell Harbor what should last" in remember["chat"]["reply"]

    _run(market, scenario)


def test_a_lasting_request_is_only_a_session_note_until_the_buyer_clicks(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        writes = len(market.sdk.remember_calls)
        data = await post("chat", {"message": "captions with speaker names, remember this as my rule, max 4 credits"})
        assert data["chat"]["intent"]["slots"]["lasting"]["value"] == "lasting"
        assert data["chat"]["note"]["content"] == "Workshop captions must include speaker names, within 4 credits."
        assert len(market.sdk.remember_calls) == writes  # no long-term write from the chat
        assert market.session_cognee.improve_calls == []
        assert [r["record_id"] for r in (await post("ask", {}))["decision"]["rules"]] == ["B1"]

        # The existing correction click still works as before, and the chat's note agrees with it.
        saved = await post("feedback", {"mode": "speakers", "cap": 4})
        assert saved["mutated"] is True and len(market.sdk.remember_calls) > writes
        entry = data["chat"]["session"]["notes"][0]["id"]
        made = await post("chat/note", {"session_id": data["chat"]["session_id"], "entry_id": entry, "action": "permanent"})
        texts = [c["text"] for c in made["chat"]["confirmations"]]
        assert texts[0] == "Already permanent: speaker names required within 4 credits, in Harbor’s long-term memory."

    _run(market, scenario)


def _gemini(*outcomes: Any) -> tuple[IntentReader, FakeDecisions]:
    decisions = FakeDecisions(list(outcomes))
    client = SimpleNamespace(aio=SimpleNamespace(decisions=decisions))
    return IntentReader(GeminiDecisionReader(FAKE_KEY, client_factory=lambda _key: client)), decisions


def test_gemini_reads_intent_and_a_permission_error_falls_back_with_one_line(tmp_path: Path) -> None:
    market = Market(tmp_path)
    reader, decisions = _gemini(
        SimpleNamespace(answers=_answers(product="captions", style="speakers", conf=0.97)),
        _StatusError(403, {"error": {"status": "PERMISSION_DENIED"}}),
    )

    async def scenario(post, session, base) -> None:
        async with session.get(f"{base}/api/state") as r:
            assert (await r.json())["intent"] == {"parser": "gemini-decision-2", "label": "Gemini Decision 2", "reason": None}
        read = await post("chat", {"message": "Our workshop needs subtitles naming who talks, five credits max"})
        assert read["chat"]["intent"]["parser"]["name"] == "gemini-decision-2"
        assert read["chat"]["intent"]["slots"]["product"] == {"value": "captions", "confidence": 0.97, "source": "gemini"}
        assert read["chat"]["budget"] == 5 and read["decision"]["selected"]["record_id"] == "P1"
        assert read["timeline"][0]["detail"].startswith("Gemini Decision 2 read what you asked for")
        assert decisions.calls[0]["model"] == "gemini-decision-2"

        fallback = await post("chat", {"message": "captions with speaker names, max 5 credits"})
        parser = fallback["chat"]["intent"]["parser"]
        assert parser["name"] == "keywords"
        assert parser["notice"] == "Gemini Decision 2 isn’t available for this API key, so Harbor used keyword rules."
        assert fallback["decision"]["selected"]["record_id"] == "P1"
        async with session.get(f"{base}/api/state") as r:
            state = await r.json()
            assert state["intent"]["parser"] == "keywords" and state["intent"]["reason"] == parser["notice"]
        await post("chat", {"message": "basic captions"})
        assert len(decisions.calls) == 2  # no further Gemini calls after the permission error
        for payload in (read, fallback, state):
            assert FAKE_KEY not in json.dumps(payload) and "Traceback" not in json.dumps(payload)

    _run(market, scenario, reader)


def test_chat_respects_a_disconnected_memory(tmp_path: Path) -> None:
    market = Market(tmp_path)

    async def scenario(post, session, base) -> None:
        await post("cognee-access", {"connected": False})
        refused = await post("chat", {"message": "captions with speaker names, max 5 credits"}, 503)
        assert refused["reason_code"] == "memory_disconnected"
        assert refused["chat"]["query"] == "captions with speaker names"
        assert market.untouched() and market.client.execute_order.await_count == 0

    _run(market, scenario)


def test_page_ships_the_chat_without_inline_code() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert re.search(r'<button type="submit" id="btn-chat" class="primary" disabled>Send</button>', html)
    assert '<textarea id="chat-input" rows="2" maxlength="280"' in html
    assert 'id="chat-log" role="log"' in html and 'id="chat-options" role="group"' in html
    assert "It buys or saves a rule only when you click." in html
    assert not re.search(r"<style\b|\s(?:style|on\w+)=|<script(?![^>]*\bsrc=)", html, re.I)
    assert 'apiPost("/api/chat", payload)' in js and "innerHTML" not in js and "localStorage" not in js
    # Notes are rated or made permanent only by the buyer's clicks on the note's own buttons.
    assert 'apiPost("/api/chat/note", { session_id: sessionId, entry_id: note.id, action })' in js
    assert "sessionStorage" in js
    assert "searchedBudget ? { budget: searchedBudget } : {}" in js
    # The chat only fills in the form; saving still goes through the existing click handler.
    assert 'if (canSavePreferences()) run("feedback", feedback)' in js
    assert 'apiPost("/api/feedback"' not in js.split("async function chat(", 1)[1].split("function sendChat()", 1)[0]


def test_chat_bubbles_do_not_reuse_the_lighthouse_class() -> None:
    # ".harbor" is the hero illustration: 20% wide on desktop and hidden on phones. Bubbles
    # that shared it rendered as a narrow column on desktop and vanished on phones.
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "row.className = `msg from-${who}`;" in js
    assert ".msg.from-harbor {" in css and ".msg.from-you {" in css
    assert not re.search(r"\.msg\.(?:harbor|you)\b", css)
